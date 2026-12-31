from decimal import Decimal, ROUND_FLOOR

from backend.risk_management.models import (
    RiskDecision,
    RiskSettings,
    TradeRequest,
)


class RiskManagementEngine:
    """Independent risk validator for proposed paper trades."""

    def __init__(self, settings: RiskSettings | None = None):
        self.settings = settings or RiskSettings()
        self.emergency_stopped = False
        self._reserved_order_ids: set[str] = set()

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

    def evaluate(self, request: TradeRequest) -> RiskDecision:
        """Approve or reject a proposed paper trade."""

        def reject(reason: str) -> RiskDecision:
            return RiskDecision(
                approved=False,
                quantity=0,
                reason=reason,
            )

        if self.emergency_stopped:
            return reject("EMERGENCY_STOP_ACTIVE")

        if request.order_id in self._reserved_order_ids:
            return reject("DUPLICATE_ORDER")

        if request.open_positions >= self.settings.max_open_positions:
            return reject("MAX_OPEN_POSITIONS_REACHED")

        if request.stop_loss >= request.entry_price:
            return reject("INVALID_LONG_STOP_LOSS")

        # A negative realized P&L represents a daily loss.
        daily_loss = max(
            Decimal("0"),
            -request.daily_realized_pnl,
        )

        daily_loss_limit = (
            request.account_equity
            * self.settings.max_daily_loss_pct
            / Decimal("100")
        )

        if daily_loss >= daily_loss_limit:
            return reject("DAILY_LOSS_LIMIT_REACHED")

        risk_budget = (
            request.account_equity
            * self.settings.risk_per_trade_pct
            / Decimal("100")
        )

        remaining_daily_budget = daily_loss_limit - daily_loss
        risk_budget = min(risk_budget, remaining_daily_budget)

        risk_per_share = request.entry_price - request.stop_loss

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

        purchasing_power = min(
            request.available_cash,
            remaining_exposure,
            self.settings.max_trade_value,
        )

        affordable_quantity = int(
            (purchasing_power / request.entry_price).to_integral_value(
                rounding=ROUND_FLOOR
            )
        )

        quantity = min(risk_quantity, affordable_quantity)

        if quantity <= 0:
            return reject("INSUFFICIENT_RISK_BUDGET_OR_FUNDS")

        trade_value = request.entry_price * quantity
        estimated_stop_risk = risk_per_share * quantity

        # Reserve the ID to prevent duplicate approvals in this
        # single-process research implementation.
        self._reserved_order_ids.add(request.order_id)

        return RiskDecision(
            approved=True,
            quantity=quantity,
            reason=f"APPROVED_FOR_{request.mode}",
            estimated_trade_value=trade_value,
            estimated_stop_risk=estimated_stop_risk,
        )