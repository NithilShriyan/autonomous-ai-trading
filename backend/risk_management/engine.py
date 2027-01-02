from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_FLOOR
import math
from typing import Mapping

from backend.risk_management.models import (
    RiskDecision,
    RiskSettings,
    TradeRequest,
    CircuitBreaker,
    PortfolioState,
)


class RiskManagementEngine:
    """Independent risk validator for proposed trades."""

    def __init__(self, settings: RiskSettings | None = None):
        self.settings = settings or RiskSettings()
        self.emergency_stopped = False
        self._reserved_order_ids: set[str] = set()
        self._recent_orders: dict[str, datetime] = {}
        self._approved_stops: dict[str, Decimal] = {}
        self._circuit_breaker: CircuitBreaker | None = None
        self._history: list[dict[str, object]] = []

    def emergency_stop(self) -> None:
        """Block all new trade approvals."""
        self.emergency_stopped = True

    def reset_emergency_stop(self) -> None:
        """Development-only reset. Requires authorization later."""
        self.emergency_stopped = False

    def release_order_id(self, order_id: str) -> None:
        """
        Development-only reservation release.

        Production order IDs must be reconciled with the
        execution ledger before they can be reused.
        """
        self._reserved_order_ids.discard(order_id)

    def modify_stop(
        self,
        symbol: str,
        current_stop: Decimal,
        requested_stop: Decimal,
    ) -> tuple[bool, Decimal, str]:
        """Allow only stop-loss tightening for a long position."""
        prior = self._approved_stops.get(symbol, current_stop)
        tighter = requested_stop >= prior
        if not tighter:
            return False, prior, "STOP_LOOSENING_REJECTED"
        if requested_stop <= 0:
            return False, prior, "INVALID_STOP_LOSS"
        self._approved_stops[symbol] = requested_stop
        return True, requested_stop, "STOP_TIGHTENED"

    def get_history(self) -> list[dict[str, object]]:
        return [dict(event) for event in self._history]

    @staticmethod
    def correlation(
        left: list[float],
        right: list[float],
        *,
        window_days: int = 60,
    ) -> Decimal | None:
        """Calculate a trailing correlation over the configured 60-day window."""
        left_tail = left[-window_days:]
        right_tail = right[-window_days:]
        if len(left_tail) < 2 or len(left_tail) != len(right_tail):
            return None
        left_mean = sum(left_tail) / len(left_tail)
        right_mean = sum(right_tail) / len(right_tail)
        covariance = sum(
            (left_value - left_mean) * (right_value - right_mean)
            for left_value, right_value in zip(left_tail, right_tail)
        )
        left_ss = sum((value - left_mean) ** 2 for value in left_tail)
        right_ss = sum((value - right_mean) ** 2 for value in right_tail)
        denominator = math.sqrt(left_ss * right_ss)
        if denominator <= 0:
            return None
        return Decimal(str(covariance / denominator))

    def evaluate(self, request: TradeRequest) -> RiskDecision:
        """Approve or reject a proposed trade."""

        def reject(reason: str) -> RiskDecision:
            self._history.append({
                "reason": reason,
                "symbol": request.symbol,
                "order_id": request.order_id,
                "status": "rejected",
            })
            return RiskDecision(
                approved=False,
                quantity=0,
                reason=reason,
                status="rejected",
                rejection_reason=reason,
            )

        def modify(reason: str, quantity: int, modifications: dict[str, object]):
            trade_value = request.entry_price * quantity
            risk_per_share = request.entry_price - request.stop_loss
            decision = RiskDecision(
                approved=True,
                quantity=quantity,
                reason=reason,
                estimated_trade_value=trade_value,
                estimated_stop_risk=risk_per_share * quantity,
                status="modified_signal",
                modifications=modifications,
            )
            self._reserved_order_ids.add(request.order_id)
            return decision

        if not request.tradable:
            return reject("NOT_TRADABLE")

        sector = request.sector or self.settings.sector_map.get(request.symbol)
        if self.settings.sector_map and sector is None:
            return reject("SECTOR_MAPPING_MISSING")

        if self.emergency_stopped:
            return reject("EMERGENCY_STOP_ACTIVE")

        if self.settings.halt_lock_path:
            from pathlib import Path
            if Path(self.settings.halt_lock_path).exists():
                return reject("PEAK_DRAWDOWN_LOCK_ACTIVE")

        if request.order_id in self._reserved_order_ids:
            return reject("DUPLICATE_ORDER")

        if request.open_positions >= self.settings.max_open_positions:
            return reject("MAX_OPEN_POSITIONS_REACHED")

        positions_count = max(request.open_positions, request.current_positions)
        if positions_count >= self.settings.max_open_positions:
            return reject("MAX_OPEN_POSITIONS_REACHED")
        if request.orders_today >= self.settings.max_orders_per_day:
            return reject("MAX_ORDERS_PER_DAY_REACHED")

        if request.bid_price is not None and request.ask_price is not None:
            mid = (request.bid_price + request.ask_price) / Decimal("2")
            if mid > 0:
                spread_pct = (
                    (request.ask_price - request.bid_price) / mid
                ) * Decimal("100")
                if spread_pct >= self.settings.max_bid_ask_spread_pct:
                    return reject("BID_ASK_SPREAD_TOO_HIGH")

        now = request.proposed_timestamp or datetime.now(timezone.utc)
        previous = self._recent_orders.get(request.symbol)
        if previous is not None:
            elapsed = now - previous
            if elapsed <= timedelta(seconds=self.settings.duplicate_order_seconds):
                return reject("DUPLICATE_SYMBOL_DIRECTION_WITHIN_WINDOW")

        if request.stop_loss >= request.entry_price:
            return reject("INVALID_LONG_STOP_LOSS")
        if request.leverage > self.settings.max_leverage:
            return reject("MAX_LEVERAGE_EXCEEDED")

        daily_loss = max(Decimal("0"), -request.daily_realized_pnl)
        weekly_loss = max(Decimal("0"), -request.weekly_realized_pnl)
        daily_loss_pct = (
            daily_loss / max(request.account_equity, Decimal("1"))
        ) * Decimal("100")
        weekly_loss_pct = (
            weekly_loss / max(request.account_equity, Decimal("1"))
        ) * Decimal("100")
        peak_equity = request.peak_equity or request.account_equity
        peak_loss_pct = max(
            Decimal("0"),
            (peak_equity - request.account_equity)
            / max(peak_equity, Decimal("1")),
        ) * Decimal("100")

        if daily_loss_pct >= self.settings.max_daily_loss_pct:
            return reject("DAILY_LOSS_LIMIT_REACHED")
        if daily_loss_pct > self.settings.daily_halt_pct:
            return reject("DAILY_LOSS_LIMIT_REACHED")
        if weekly_loss_pct > self.settings.weekly_halt_pct:
            return reject("WEEKLY_LOSS_LIMIT_REACHED")
        if peak_loss_pct > self.settings.peak_halt_pct:
            lock_path = self.settings.halt_lock_path
            if lock_path:
                from pathlib import Path
                Path(lock_path).write_text(
                    f"PEAK_DRAWDOWN_HALT equity={request.account_equity}",
                    encoding="utf-8",
                )
            return reject("PEAK_DRAWDOWN_LOCK_REQUIRED")

        modifications: dict[str, object] = {}
        size_multiplier = Decimal("1")
        if daily_loss_pct > self.settings.daily_reduce_pct:
            size_multiplier *= Decimal("0.5")
            modifications["daily_loss_size_multiplier"] = "0.5"
        if weekly_loss_pct > self.settings.weekly_reduce_pct:
            size_multiplier *= Decimal("0.5")
            modifications["weekly_loss_size_multiplier"] = "0.5"
        if request.uncertainty or request.flickering:
            size_multiplier *= Decimal("0.5")
            modifications["uncertainty_or_flicker_size_multiplier"] = "0.5"
        if positions_count >= 3:
            modifications["open_position_leverage"] = "1.0x"

        if request.correlation is not None:
            if request.correlation > self.settings.correlation_reject:
                return reject("CORRELATION_REJECTED")
            if request.correlation > self.settings.correlation_reduce:
                size_multiplier *= Decimal("0.5")
                modifications["correlation_size_multiplier"] = "0.5"

        risk_per_share = request.entry_price - request.stop_loss
        risk_budget = (
            request.account_equity
            * self.settings.risk_per_trade_pct
            / Decimal("100")
        ) * size_multiplier

        legacy_daily_limit = (
            request.account_equity
            * self.settings.max_daily_loss_pct
            / Decimal("100")
        )
        remaining_daily_budget = max(
            Decimal("0"),
            legacy_daily_limit - daily_loss,
        )
        risk_budget = min(risk_budget, remaining_daily_budget)

        risk_quantity = int(
            (risk_budget / risk_per_share).to_integral_value(
                rounding=ROUND_FLOOR
            )
        )

        exposure_limit = (
            request.account_equity
            * self.settings.max_exposure_pct
            / Decimal("100")
        )
        remaining_exposure = max(
            Decimal("0"),
            exposure_limit - request.current_exposure,
        )
        single_limit = (
            request.account_equity
            * self.settings.max_single_position_pct
            / Decimal("100")
        )
        sector_limit = (
            request.account_equity
            * self.settings.max_sector_exposure_pct
            / Decimal("100")
        )
        remaining_sector = max(
            Decimal("0"),
            sector_limit - request.sector_exposure,
        )
        purchasing_power = min(
            request.available_cash
            if request.buying_power is None
            else min(request.available_cash, request.buying_power),
            remaining_exposure,
            remaining_sector,
            single_limit,
            self.settings.max_trade_value,
        )
        affordable_quantity = int(
            (purchasing_power / request.entry_price).to_integral_value(
                rounding=ROUND_FLOOR
            )
        )
        quantity = min(risk_quantity, affordable_quantity)

        if request.overnight:
            gap_risk_per_share = Decimal("3") * risk_per_share
            overnight_risk_limit = (
                request.account_equity * Decimal("0.02")
            )
            overnight_quantity = int(
                (
                    overnight_risk_limit / gap_risk_per_share
                ).to_integral_value(rounding=ROUND_FLOOR)
                if gap_risk_per_share > 0
                else 0
            )
            quantity = min(quantity, overnight_quantity)

        if quantity <= 0:
            return reject("INSUFFICIENT_RISK_BUDGET_OR_FUNDS")

        trade_value = request.entry_price * quantity
        if trade_value < self.settings.min_position_inr:
            return reject("BELOW_MIN_POSITION_INR")
        estimated_stop_risk = risk_per_share * quantity

        self._reserved_order_ids.add(request.order_id)
        self._recent_orders[request.symbol] = now

        if modifications:
            return modify(
                "APPROVED_WITH_RISK_MODIFICATIONS",
                quantity,
                modifications,
            )
        return RiskDecision(
            approved=True,
            quantity=quantity,
            reason=f"APPROVED_FOR_{request.mode}",
            estimated_trade_value=trade_value,
            estimated_stop_risk=estimated_stop_risk,
            status="approved",
        )