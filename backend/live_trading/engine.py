import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from backend.auto.core import record_trade
from backend.brokers.angelone import AngelOneError
from backend.core.config import Settings
from backend.live_trading.broker import (
    ACTIVE_ORDER_STATUSES,
    AngelOneLiveBroker,
    NSEEquityInstrument,
)
from backend.live_trading.authorization import authorization_is_active
from backend.live_trading.config import LiveRunnerConfig
from backend.live_trading.market_feed import AngelOneMarketFeed
from backend.risk_management.configuration import configured_risk_settings
from backend.risk_management.engine import RiskManagementEngine
from backend.risk_management.models import CircuitBreaker, TradeRequest
from backend.trading_worker.live_strategy import (
    LiveStrategyConfig,
    StrategySignal,
    evaluate_signal,
)


log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
TERMINAL_ORDER_STATUSES = {"complete", "rejected", "cancelled"}
NORMAL_ORDER = "NORMAL"
STOP_ORDER = "STOPLOSS"
DAILY_RESET_HALT_REASONS = {
    "DAILY_LOSS_LIMIT",
    "BROKER_ORDER_NOT_FILLED",
    "LIVE_CYCLE_FAILED",
}


def _decimal(value: object, error: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (ArithmeticError, TypeError, ValueError):
        raise AngelOneError(error) from None
    if not result.is_finite():
        raise AngelOneError(error)
    return result


def _tick_price(
    value: Decimal,
    tick_size: Decimal,
    rounding=ROUND_FLOOR,
) -> Decimal:
    return (
        (value / tick_size).to_integral_value(rounding=rounding)
        * tick_size
    )


def _quote_spread(rest: object) -> tuple[Decimal | None, Decimal | None]:
    if not isinstance(rest, dict):
        return None, None
    bid_keys = ("bid", "best_bid", "buyprice", "buy_price")
    ask_keys = ("ask", "best_ask", "sellprice", "sell_price")
    bid = next((rest.get(key) for key in bid_keys if rest.get(key) is not None), None)
    ask = next((rest.get(key) for key in ask_keys if rest.get(key) is not None), None)
    try:
        bid_value = Decimal(str(bid)) if bid is not None else None
        ask_value = Decimal(str(ask)) if ask is not None else None
    except (ArithmeticError, TypeError, ValueError):
        return None, None
    if bid_value is not None and (
        not bid_value.is_finite() or bid_value <= 0
    ):
        bid_value = None
    if ask_value is not None and (
        not ask_value.is_finite() or ask_value <= 0
    ):
        ask_value = None
    return bid_value, ask_value


def validate_live_configuration(
    settings: Settings,
    runner: LiveRunnerConfig,
    strategy: LiveStrategyConfig,
    *,
    authorization_check: Callable[[], bool] | None = None,
) -> None:
    if not (
        settings.trading_mode == "AUTO"
        and settings.live_trading_enabled
        and settings.angelone_live_enabled
        and settings.broker == "angelone"
    ):
        raise AngelOneError("ANGELONE_LIVE_MODE_NOT_EXPLICITLY_ENABLED")
    authorization_path = (
        Path(runner.state_dir) / "auto_authorization.json"
    )
    authorized = (
        authorization_check()
        if authorization_check is not None
        else authorization_is_active(authorization_path)
    )
    if not authorized:
        raise AngelOneError("ANGELONE_AUTO_AUTHORIZATION_REQUIRED")
    if not settings.angelone_stop_order_schema_confirmed:
        raise AngelOneError("ANGELONE_STOP_ORDER_SCHEMA_NOT_CONFIRMED")
    if not settings.angelone_order_tag_schema_confirmed:
        raise AngelOneError("ANGELONE_ORDER_TAG_SCHEMA_NOT_CONFIRMED")
    if (
        settings.max_open_positions < 1
        or settings.max_open_positions > 5
        or settings.leverage_enabled
        or settings.short_selling_enabled
        or settings.max_exposure_percent > 80
    ):
        raise AngelOneError("ANGELONE_RISK_CONFIGURATION_UNSAFE")
    if runner.estimated_round_trip_cost <= 0:
        raise AngelOneError("ANGELONE_ROUND_TRIP_COST_REQUIRED")
    if not strategy.enabled or strategy.dry_run or not strategy.symbols:
        raise AngelOneError("ANGELONE_LIVE_STRATEGY_NOT_ARMED")


class AngelOneLiveEngine:
    """One-position, long-only Angel One execution with persistent intent."""

    def __init__(
        self,
        broker: AngelOneLiveBroker,
        feed: AngelOneMarketFeed,
        settings: Settings,
        runner: LiveRunnerConfig,
        strategy: LiveStrategyConfig,
        *,
        sleep,
        now,
    ):
        self.broker = broker
        self.feed = feed
        self.settings = settings
        self.runner = runner
        self.strategy = strategy
        self.sleep = sleep
        self.now = now
        self.directory = Path(runner.state_dir)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.state_path = self.directory / "state.json"
        self.state = self._load_state()
        self.instruments: dict[str, NSEEquityInstrument] = {}
        self.circuit_breaker = CircuitBreaker(
            configured_risk_settings(settings),
            initial_equity=Decimal(str(settings.initial_capital)),
            lock_path=(
                Path(runner.state_dir)
                / configured_risk_settings(settings).halt_lock_path
            ),
        )
        self.circuit_breaker.daily_start = Decimal(
            self.state["daily_start"]
        )
        self.circuit_breaker.weekly_start = Decimal(
            self.state["weekly_start"]
        )
        self.circuit_breaker.peak_equity = Decimal(
            self.state["peak_equity"]
        )
        self.circuit_breaker.current_equity = Decimal(
            self.state["current_equity"]
        )

    def _load_state(self) -> dict:
        default = {
            "date": "",
            "trades": 0,
            "gross_pnl": "0",
            "estimated_costs": "0",
            "weekly_pnl": "0",
            "halted": None,
            "position": None,
            "pending": None,
            "last_candle": {},
            "daily_start": str(self.settings.initial_capital),
            "weekly_start": str(self.settings.initial_capital),
            "peak_equity": str(self.settings.initial_capital),
            "current_equity": str(self.settings.initial_capital),
            "breaker_status": "NORMAL",
            "breaker_history": [],
        }
        if not self.state_path.exists():
            return default
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise AngelOneError("ANGELONE_STATE_FILE_INVALID") from None
        for key, value in {
            "daily_start": str(self.settings.initial_capital),
            "weekly_start": str(self.settings.initial_capital),
            "peak_equity": str(self.settings.initial_capital),
            "current_equity": str(self.settings.initial_capital),
            "weekly_pnl": "0",
            "breaker_status": "NORMAL",
            "breaker_history": [],
        }.items():
            if key not in state:
                state[key] = value
        required = set(default)
        if (
            not isinstance(state, dict)
            or not required.issubset(state)
            or not isinstance(state["last_candle"], dict)
            or not isinstance(state["trades"], int)
            or state["trades"] < 0
            or (state["position"] is not None and not isinstance(state["position"], dict))
            or (state["pending"] is not None and not isinstance(state["pending"], dict))
        ):
            raise AngelOneError("ANGELONE_STATE_FILE_INVALID")
        return state

    def save(self) -> None:
        temporary = self.state_path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(self.state, stream, separators=(",", ":"), sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.state_path)

    def reload_state(self) -> None:
        self.state = self._load_state()

    def _portfolio_equity(self) -> Decimal:
        """Calculate live portfolio equity from cash plus broker position marks."""
        available_cash = getattr(self.broker, "available_cash", None)
        if callable(available_cash):
            cash = available_cash()
            broker_cash_available = True
        else:
            cash = Decimal(self.state["current_equity"])
            broker_cash_available = False
        equity = cash
        if not broker_cash_available:
            return equity
        get_positions = getattr(self.broker, "get_positions", None)
        if not callable(get_positions):
            return equity
        rows = get_positions()
        if not isinstance(rows, list):
            raise AngelOneError("ANGELONE_POSITIONS_RESPONSE_INVALID")
        for row in rows:
            if not isinstance(row, dict):
                raise AngelOneError("ANGELONE_POSITIONS_RESPONSE_INVALID")
            if row.get("producttype") != "INTRADAY":
                continue
            try:
                quantity = abs(int(row["netqty"]))
                price = Decimal(str(row.get("ltp") or row.get("averageprice") or "0"))
            except (KeyError, TypeError, ValueError, ArithmeticError):
                raise AngelOneError("ANGELONE_PORTFOLIO_MARK_INVALID") from None
            if quantity == 0:
                continue
            if price <= 0:
                position = self.state.get("position")
                if (
                    isinstance(position, dict)
                    and str(row.get("tradingsymbol")) == str(position.get("symbol"))
                ):
                    price = Decimal(str(position["entry_price"]))
                else:
                    raise AngelOneError("ANGELONE_PORTFOLIO_MARK_INVALID")
            equity += Decimal(quantity) * price
        return equity

    def halt(self, reason: str) -> None:
        if self.state["halted"] != reason:
            log.critical("Live trading halted: %s", reason)
        self.state["halted"] = reason
        self.save()

    def _append_audit(self, event: dict) -> None:
        path = self.directory / "audit.jsonl"
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, separators=(",", ":"), sort_keys=True))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())

    def resume_after_reconciliation(self) -> bool:
        previous_halt = self.state["halted"]
        if previous_halt is None:
            return True
        if previous_halt == "MAX_DRAWDOWN_FROM_PEAK":
            lock_path = self.circuit_breaker.lock_path
            if lock_path.exists():
                self.halt("PEAK_DRAWDOWN_LOCK_REQUIRES_OWNER_CONFIRMATION")
                return False
        requested_at = datetime.now(timezone.utc).isoformat()
        try:
            self._append_audit(
                {
                    "action": "reconcile_and_resume_started",
                    "previous_halt": previous_halt,
                    "requested_at": requested_at,
                }
            )
        except OSError:
            self.halt("AUDIT_WRITE_FAILED")
            return False
        self.state["halted"] = None
        self.save()
        reconciled = self.reconcile()
        try:
            self._append_audit(
                {
                    "action": "reconcile_and_resume_completed",
                    "previous_halt": previous_halt,
                    "completed_at": datetime.now(timezone.utc).isoformat(),
                    "reconciled": reconciled,
                    "halted": self.state["halted"],
                }
            )
        except OSError:
            self.halt("AUDIT_WRITE_FAILED")
            return False
        return reconciled

    def process_resume_request(self) -> bool:
        path = self.directory / "RESUME"
        if not path.exists():
            return True
        try:
            request = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(request, dict) or not request.get("requested_at"):
                raise ValueError("RESUME_REQUEST_INVALID")
        except (OSError, TypeError, ValueError):
            self.halt("RESUME_REQUEST_INVALID")
            raise AngelOneError("RESUME_REQUEST_INVALID") from None
        path.unlink()
        return self.resume_after_reconciliation()

    def start_new_day(self, today: str) -> None:
        if self.state["date"] == today:
            return
        if self.state["position"] or self.state["pending"]:
            self.halt("OVERNIGHT_STATE_REQUIRES_BROKER_RECONCILIATION")
            return
        previous_halt = self.state["halted"]
        if previous_halt in DAILY_RESET_HALT_REASONS:
            previous_halt = None
        equity = self._portfolio_equity()
        equity_text = str(equity)
        self.state.update(
            date=today,
            trades=0,
            gross_pnl="0",
            estimated_costs="0",
            halted=previous_halt,
            last_candle={},
            daily_start=equity_text,
            current_equity=equity_text,
            breaker_status="NORMAL",
        )
        week = datetime.fromisoformat(today).isocalendar()
        week_key = (week.year, week.week)
        prior_week = self.state.get("active_week")
        if prior_week != list(week_key):
            self.state["weekly_start"] = equity_text
            self.state["active_week"] = list(week_key)
            self.state["weekly_pnl"] = "0"
        if "peak_equity" not in self.state:
            self.state["peak_equity"] = equity_text
        else:
            peak = Decimal(self.state["peak_equity"])
            self.state["peak_equity"] = str(max(peak, equity))
        self.circuit_breaker.daily_start = equity
        self.circuit_breaker.weekly_start = (
            equity
            if prior_week != list(week_key)
            else Decimal(self.state["weekly_start"])
        )
        self.circuit_breaker.peak_equity = Decimal(self.state["peak_equity"])
        self.circuit_breaker.current_equity = equity
        self.circuit_breaker.status = "NORMAL"
        self.save()

    def _check_portfolio_breakers(self, now: datetime) -> list[str]:
        """Evaluate and persist shared portfolio circuit breakers on every tick."""
        try:
            equity = self._portfolio_equity()
        except AngelOneError:
            self.halt("PORTFOLIO_EQUITY_UNAVAILABLE")
            return []
        positions = self._open_intraday_positions(
            self.broker.get_positions()
        )
        self.circuit_breaker.daily_start = Decimal(
            self.state["daily_start"]
        )
        self.circuit_breaker.weekly_start = Decimal(
            self.state["weekly_start"]
        )
        self.circuit_breaker.peak_equity = Decimal(
            self.state["peak_equity"]
        )
        triggers = self.circuit_breaker.check(
            equity,
            timestamp=now,
            positions={row["tradingsymbol"]: {} for row in positions},
            regime=self.state.get("regime"),
        )
        self.state["current_equity"] = str(equity)
        self.state["daily_start"] = str(self.circuit_breaker.daily_start)
        self.state["weekly_start"] = str(self.circuit_breaker.weekly_start)
        self.state["peak_equity"] = str(self.circuit_breaker.peak_equity)
        self.state["breaker_status"] = self.circuit_breaker.status
        history = self.circuit_breaker.get_history()
        self.state["breaker_history"] = history[-100:]
        self.save()
        for trigger in triggers:
            self._append_audit(
                {
                    "action": "circuit_breaker_trigger",
                    "reason": trigger,
                    "timestamp": now.isoformat(),
                    "equity": str(equity),
                    "daily_start": self.state["daily_start"],
                    "weekly_start": self.state["weekly_start"],
                    "peak_equity": self.state["peak_equity"],
                }
            )
        halt_triggers = {
            "DAILY_DRAWDOWN_HALT",
            "WEEKLY_DRAWDOWN_HALT",
            "MAX_DRAWDOWN_FROM_PEAK",
        }
        if halt_triggers.intersection(triggers):
            reason = sorted(halt_triggers.intersection(triggers))[0]
            self.halt(reason)
            self.close_all_positions(reason)
        return triggers

    def close_all_positions(self, reason: str) -> None:
        """Cancel active orders and close every broker intraday position."""
        if self.state["halted"] is None:
            self.halt(reason)
        try:
            rows = self.broker.get_order_book()
        except AngelOneError:
            self.halt("BROKER_ORDER_STATUS_UNAVAILABLE_DURING_CLOSE_ALL")
            return
        for row in rows:
            if not isinstance(row, dict):
                self.halt("BROKER_ORDER_BOOK_INVALID_DURING_CLOSE_ALL")
                return
            if self._status(row) not in ACTIVE_ORDER_STATUSES:
                continue
            order_id = str(row.get("orderid") or "")
            variety = str(row.get("variety") or NORMAL_ORDER).upper()
            if not order_id:
                self.halt("BROKER_ORDER_ID_MISSING_DURING_CLOSE_ALL")
                return
            try:
                self.broker.cancel_order(
                    order_id,
                    STOP_ORDER if "STOP" in variety else NORMAL_ORDER,
                )
            except AngelOneError:
                self.halt("BROKER_CLOSE_ALL_CANCEL_UNKNOWN")
                return

        position = self.state["position"]
        if position:
            instrument = self.instruments.get(position["symbol"])
            if instrument is None:
                try:
                    resolved = self.broker.resolve_instruments(
                        [position["symbol"]],
                        self.directory,
                        self.now().date().isoformat(),
                    )
                    instrument = resolved.get(position["symbol"])
                except AngelOneError:
                    instrument = None
            if instrument is None:
                self.halt("BROKER_CLOSE_ALL_INSTRUMENT_UNAVAILABLE")
                return
            self.close_position(instrument, reason)

        try:
            raw_positions = self.broker.get_positions()
            opened = self._open_intraday_positions(raw_positions)
        except AngelOneError:
            self.halt("BROKER_CLOSE_ALL_POSITION_STATUS_UNAVAILABLE")
            return
        for row in opened:
            symbol = row["tradingsymbol"]
            instrument = self.instruments.get(symbol)
            if instrument is None:
                try:
                    resolved = self.broker.resolve_instruments(
                        [symbol],
                        self.directory,
                        self.now().date().isoformat(),
                    )
                    instrument = resolved.get(symbol)
                except AngelOneError:
                    instrument = None
            if instrument is None:
                self.halt("BROKER_CLOSE_ALL_INSTRUMENT_UNAVAILABLE")
                return
            try:
                tick = self.feed.quote(
                    instrument.token,
                    self.runner.quote_max_age_seconds,
                )
            except AngelOneError:
                self.halt("BROKER_CLOSE_ALL_PRICE_UNAVAILABLE")
                return
            price = _tick_price(
                tick.price * Decimal("0.997"),
                instrument.tick_size,
            )
            self._submit(
                kind="SELL",
                instrument=instrument,
                quantity=abs(int(row["quantity"])),
                price=price,
                variety=NORMAL_ORDER,
                trigger=None,
            )
        self._append_audit(
            {
                "action": "close_all_requested",
                "reason": reason,
                "timestamp": self.now().isoformat(),
                "positions": len(opened),
            }
        )

    def clear_peak_lock(
        self,
        owner_confirmation: str,
    ) -> bool:
        """Clear peak breaker state only with explicit owner confirmation."""
        if owner_confirmation != "CONFIRM_CLEAR_PEAK_LOCK":
            raise PermissionError("EXPLICIT_OWNER_CONFIRMATION_REQUIRED")
        phase4_settings = configured_risk_settings(self.settings)
        breaker = CircuitBreaker(
            phase4_settings,
            initial_equity=Decimal(self.state["peak_equity"]),
            lock_path=self.circuit_breaker.lock_path,
        )
        cleared = breaker.clear_peak_lock(owner_confirmation)
        if cleared:
            self.state["breaker_status"] = "NORMAL"
            self.state["halted"] = None
            self.save()
            self._append_audit(
                {
                    "action": "peak_breaker_lock_cleared",
                    "timestamp": self.now().isoformat(),
                }
            )
        return cleared

    def reconcile(self) -> bool:
        """Require saved orders and positions to agree with Angel One."""
        try:
            rows = self.broker.get_order_book()
            positions = self._open_intraday_positions(
                self.broker.get_positions()
            )
        except (AngelOneError, KeyError, TypeError, ValueError):
            self.halt("BROKER_RECONCILIATION_FAILED")
            return False

        if self.state["pending"]:
            if not self._recover_pending(rows):
                return False
            try:
                rows = self.broker.get_order_book()
                positions = self._open_intraday_positions(
                    self.broker.get_positions()
                )
            except (AngelOneError, KeyError, TypeError, ValueError):
                self.halt("BROKER_RECONCILIATION_FAILED")
                return False

        try:
            position = self.state["position"]
            if position:
                stop_order_id = position.get("stop_order_id")
                stop_row = (
                    self._find_order(rows, stop_order_id)
                    if stop_order_id
                    else None
                )
                if stop_order_id and stop_row is None:
                    self.halt("BROKER_PROTECTIVE_STOP_MISSING")
                    return False
                if stop_row:
                    stop_status = self._status(stop_row)
                    if (
                        stop_status not in ACTIVE_ORDER_STATUSES
                        and stop_status not in TERMINAL_ORDER_STATUSES
                    ):
                        self.halt("BROKER_PROTECTIVE_STOP_STATUS_INVALID")
                        return False
                    if stop_status in TERMINAL_ORDER_STATUSES:
                        try:
                            filled = int(stop_row.get("filledshares") or 0)
                        except (TypeError, ValueError):
                            self.halt("BROKER_FILL_RESPONSE_INVALID")
                            return False
                        if filled and not self._apply_fill(
                            {
                                "kind": "SELL",
                                "symbol": position["symbol"],
                                "price": position["stop_price"],
                                "quantity": int(position["quantity"]),
                            },
                            stop_row,
                        ):
                            return False
                        if (
                            self.state["position"]
                            and filled == 0
                            and stop_status in {"rejected", "cancelled"}
                        ):
                            self.state["halted"] = (
                                "BROKER_PROTECTIVE_STOP_NOT_ACTIVE"
                            )
                        if self.state["position"]:
                            self.state["position"]["stop_order_id"] = None
                        self.save()
                        rows = self.broker.get_order_book()
                        positions = self._open_intraday_positions(
                            self.broker.get_positions()
                        )
                        position = self.state["position"]

                if position and not self._broker_position_matches(
                    position,
                    positions,
                ):
                    self.halt("BROKER_POSITION_MISMATCH")
                    return False

                if position and not position.get("stop_order_id"):
                    if (
                        self.state["halted"]
                        and self.state["halted"].startswith(
                            "BROKER_PROTECTIVE_STOP_"
                        )
                    ):
                        return False
                    if any(
                        self._status(row) in ACTIVE_ORDER_STATUSES
                        for row in rows
                    ):
                        self.halt("UNTRACKED_ACTIVE_BROKER_ORDER")
                        return False
                    instrument = self.instruments.get(position["symbol"])
                    if instrument is None:
                        self.halt("OPEN_POSITION_INSTRUMENT_NOT_LOADED")
                        return False
                    self._protect(instrument)
                    position = self.state["position"]
                    rows = self.broker.get_order_book()
                    positions = self._open_intraday_positions(
                        self.broker.get_positions()
                    )
                    if position is None:
                        if positions or any(
                            self._status(row) in ACTIVE_ORDER_STATUSES
                            for row in rows
                        ):
                            self.halt("UNTRACKED_BROKER_ACTIVITY")
                            return False
                        return self.state["halted"] is None
                    if not position.get("stop_order_id"):
                        return False
                    if not self._broker_position_matches(position, positions):
                        self.halt("BROKER_PROTECTIVE_STOP_UNCONFIRMED")
                        return False
                    stop_row = self._find_order(
                        rows,
                        position["stop_order_id"],
                    )
                    if (
                        stop_row is None
                        or self._status(stop_row) not in ACTIVE_ORDER_STATUSES
                    ):
                        self.halt("BROKER_PROTECTIVE_STOP_UNCONFIRMED")
                        return False

                stop_order_id = (
                    position.get("stop_order_id") if position else None
                )
                unexpected = [
                    row
                    for row in rows
                    if self._status(row) in ACTIVE_ORDER_STATUSES
                    and str(row.get("orderid")) != str(stop_order_id)
                ]
                if unexpected:
                    self.halt("UNTRACKED_ACTIVE_BROKER_ORDER")
                    return False
            if self.state["position"] is None and (
                positions
                or any(
                    self._status(row) in ACTIVE_ORDER_STATUSES
                    for row in rows
                )
            ):
                self.halt("UNTRACKED_BROKER_ACTIVITY")
                return False
        except (AngelOneError, KeyError, TypeError, ValueError):
            self.halt("BROKER_RECONCILIATION_FAILED")
            return False
        return self.state["halted"] is None or bool(self.state["position"])

    @staticmethod
    def _broker_position_matches(position: dict, positions: list[dict]) -> bool:
        matches = [
            row
            for row in positions
            if row["symboltoken"] == position["token"]
        ]
        return (
            len(positions) == 1
            and len(matches) == 1
            and matches[0]["quantity"] == int(position["quantity"])
            and matches[0]["tradingsymbol"] == position["symbol"]
        )

    def _recover_pending(self, rows: list[dict]) -> bool:
        pending = self.state["pending"]
        row = self._find_order(
            rows,
            pending.get("order_id"),
            pending.get("tag"),
        )
        if row is None:
            self.halt("SUBMISSION_OUTCOME_UNKNOWN")
            return False
        order_id = row.get("orderid")
        if not isinstance(order_id, str) or not order_id.strip():
            self.halt("BROKER_ORDER_RESPONSE_INVALID")
            return False
        pending["order_id"] = order_id
        self.save()
        status = self._status(row)
        if pending["kind"] == "STOP":
            if status in ACTIVE_ORDER_STATUSES and self.state["position"]:
                self.state["position"]["stop_order_id"] = order_id
                self.state["pending"] = None
                self.save()
                return True
            if status not in TERMINAL_ORDER_STATUSES or not self.state["position"]:
                self.halt("BROKER_PROTECTIVE_STOP_NOT_ACTIVE")
                return False
            try:
                filled = int(row.get("filledshares") or 0)
            except (TypeError, ValueError):
                self.halt("BROKER_FILL_RESPONSE_INVALID")
                return False
            if filled and not self._apply_fill(
                {**pending, "kind": "SELL"},
                row,
            ):
                return False
            self.state["pending"] = None
            if self.state["position"]:
                self.state["position"]["stop_order_id"] = None
                if filled == 0 and status in {"rejected", "cancelled"}:
                    self.state["halted"] = (
                        "BROKER_PROTECTIVE_STOP_NOT_ACTIVE"
                    )
            self.save()
            return True
        if status not in TERMINAL_ORDER_STATUSES:
            try:
                self.broker.cancel_order(order_id, NORMAL_ORDER)
            except AngelOneError:
                self.halt("PENDING_ORDER_CANCEL_UNKNOWN")
                return False
            row = self._wait_for_terminal(order_id, NORMAL_ORDER)
            if row is None:
                self.halt("PENDING_ORDER_STATE_UNKNOWN")
                return False
        if not self._apply_fill(pending, row):
            return False
        self.state["pending"] = None
        if self._status(row) in {"rejected", "cancelled"}:
            self.state["halted"] = "BROKER_ORDER_NOT_FILLED"
        self.save()
        return True

    def enter_market_session(self) -> None:
        self.start_new_day(self.now().astimezone(IST).date().isoformat())
        profile = self.broker.client.get_profile()
        if profile.get("clientcode") != self.settings.angelone_client_code:
            raise AngelOneError("ANGELONE_ACCOUNT_ID_MISMATCH")
        self.broker.available_cash()
        self.instruments = self.broker.resolve_instruments(
            self.strategy.symbols,
            self.directory,
            self.now().date().isoformat(),
        )
        rest_ltp = self.broker.client.get_ltp
        self.feed.start()
        deadline = self.now().timestamp() + 10
        for symbol, instrument in self.instruments.items():
            while True:
                try:
                    tick = self.feed.quote(
                        instrument.token,
                        self.runner.quote_max_age_seconds,
                    )
                    break
                except AngelOneError as exc:
                    if (
                        str(exc) != "ANGELONE_FEED_QUOTE_UNAVAILABLE"
                        or self.now().timestamp() >= deadline
                    ):
                        raise
                    self.sleep(0.2)
            response = rest_ltp(
                exchange="NSE",
                symbol=symbol,
                symbol_token=instrument.token,
            )
            rest_price = _decimal(
                response.get("ltp") if isinstance(response, dict) else None,
                "ANGELONE_QUOTE_RESPONSE_INVALID",
            )
            if abs(tick.price - rest_price) / rest_price > Decimal("0.01"):
                raise AngelOneError("ANGELONE_MARKET_FEED_PRICE_MISMATCH")
        if not self.reconcile():
            raise AngelOneError("ANGELONE_STARTUP_RECONCILIATION_FAILED")

    def tick(self, now: datetime) -> None:
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("LIVE_CLOCK_MUST_BE_TIMEZONE_AWARE")
        local_now = now.astimezone(IST)
        self.start_new_day(local_now.date().isoformat())
        stop_requested = (self.directory / "STOP").exists()
        if not self.process_resume_request():
            return
        if self.state["pending"]:
            try:
                if not self._recover_pending(self.broker.get_order_book()):
                    return
            except AngelOneError:
                self.halt("PENDING_ORDER_REQUIRES_RECONCILIATION")
                return
        if self.state["position"]:
            self.manage_position(local_now, stop_requested)
            breaker_triggers = self._check_portfolio_breakers(local_now)
            if (
                self.state["halted"]
                or {"DAILY_DRAWDOWN_HALT", "WEEKLY_DRAWDOWN_HALT",
                    "MAX_DRAWDOWN_FROM_PEAK"}.intersection(breaker_triggers)
            ):
                return
            return
        breaker_triggers = self._check_portfolio_breakers(local_now)
        if (
            self.state["halted"]
            or {"DAILY_DRAWDOWN_HALT", "WEEKLY_DRAWDOWN_HALT",
                "MAX_DRAWDOWN_FROM_PEAK"}.intersection(breaker_triggers)
        ):
            return
        if (
            self.state["halted"]
            or stop_requested
            or local_now.weekday() >= 5
            or local_now.date() in self.runner.holiday_dates
            or not self.runner.entry_start <= local_now.time() < self.runner.entry_end
            or self.state["trades"] >= self.runner.max_trades_per_day
        ):
            return
        self.consider_entries(local_now)

    def consider_entries(self, now: datetime) -> None:
        if self.state["halted"]:
            return
        for symbol in self.strategy.symbols:
            instrument = self.instruments[symbol]
            minutes = 5 if self.strategy.timeframe == "FIVE_MINUTE" else 15
            closed = now.replace(second=0, microsecond=0) - timedelta(minutes=now.minute % minutes + minutes)
            if self.state["last_candle"].get(symbol) == closed.isoformat():
                continue  # already evaluated this candle
            self.sleep(0.4)  # candle API rate limit
            candles = self.broker.client.get_candles(
                exchange="NSE",
                symbol_token=instrument.token,
                interval=self.strategy.timeframe,
                from_date=(
                    now
                    - timedelta(
                        days=12
                        if self.strategy.timeframe == "FIVE_MINUTE"
                        else 30
                    )
                ).strftime("%Y-%m-%d %H:%M"),
                to_date=now.strftime("%Y-%m-%d %H:%M"),
            )
            if not candles:
                continue
            latest = self._latest_candle_time(candles, now)
            if latest is None:
                continue
            candle_key = latest.isoformat()
            if self.state["last_candle"].get(symbol) == candle_key:
                continue
            interval = timedelta(
                minutes=5 if self.strategy.timeframe == "FIVE_MINUTE" else 15
            )
            if (
                latest.date() != now.date()
                or now - latest > interval + timedelta(seconds=90)
            ):
                continue
            signal = evaluate_signal(
                candles,
                self.strategy,
                now=now,
                has_open_position=False,
            )
            self.state["last_candle"][symbol] = candle_key
            self.save()
            if signal.action != "BUY":
                continue
            self.enter(symbol, instrument, signal)
            return

    def _candle_closes(
        self,
        instrument: NSEEquityInstrument,
        now: datetime,
    ) -> list[float]:
        try:
            candles = self.broker.client.get_candles(
                exchange="NSE",
                symbol_token=instrument.token,
                interval="ONE_DAY",
                from_date=(now - timedelta(days=75)).strftime("%Y-%m-%d"),
                to_date=now.strftime("%Y-%m-%d"),
            )
        except AngelOneError:
            return []
        closes: list[float] = []
        if not isinstance(candles, list):
            return []
        for row in candles:
            if not isinstance(row, list) or len(row) < 5:
                continue
            try:
                closes.append(float(row[4]))
            except (TypeError, ValueError):
                continue
        return closes

    def _max_position_correlation(
        self,
        symbol: str,
        instrument: NSEEquityInstrument,
        now: datetime,
        broker_positions: list[dict],
    ) -> Decimal | None:
        target_closes = self._candle_closes(instrument, now)
        if len(target_closes) < 61:
            return None
        target_returns = [
            target_closes[index] / target_closes[index - 1] - 1
            for index in range(1, len(target_closes))
        ]
        correlations: list[Decimal] = []
        for row in broker_positions:
            if not isinstance(row, dict) or not row.get("netqty"):
                continue
            held_symbol = str(row.get("tradingsymbol") or "")
            if not held_symbol or held_symbol == symbol:
                continue
            held_instrument = self.instruments.get(held_symbol)
            if held_instrument is None:
                continue
            held_closes = self._candle_closes(held_instrument, now)
            if len(held_closes) < 61:
                continue
            held_returns = [
                held_closes[index] / held_closes[index - 1] - 1
                for index in range(1, len(held_closes))
            ]
            correlation = RiskManagementEngine.correlation(
                target_returns,
                held_returns,
                window_days=60,
            )
            if correlation is not None:
                correlations.append(correlation)
        return max(correlations) if correlations else None

    def enter(
        self,
        symbol: str,
        instrument: NSEEquityInstrument,
        signal: StrategySignal,
    ) -> None:
        tick = self.feed.quote(
            instrument.token,
            self.runner.quote_max_age_seconds,
        )
        rest = self.broker.client.get_ltp(
            exchange="NSE",
            symbol=symbol,
            symbol_token=instrument.token,
        )
        rest_price = _decimal(
            rest.get("ltp") if isinstance(rest, dict) else None,
            "ANGELONE_QUOTE_RESPONSE_INVALID",
        )
        bid_price, ask_price = _quote_spread(rest)
        if abs(tick.price - rest_price) / rest_price > Decimal("0.01"):
            self.halt("ANGELONE_MARKET_FEED_PRICE_MISMATCH")
            return
        if signal.reference_price is None or signal.stop_loss is None:
            self.halt("LIVE_STRATEGY_SIGNAL_INVALID")
            return
        deviation = Decimal(str(self.runner.max_entry_deviation_percent)) / 100
        if abs(tick.price - signal.reference_price) / signal.reference_price > deviation:
            return

        limit_price = _tick_price(
            tick.price * Decimal("1.001"),
            instrument.tick_size,
            ROUND_CEILING,
        )
        stop_price = _tick_price(
            limit_price
            * (Decimal("1") - self.strategy.stop_loss_percent / 100),
            instrument.tick_size,
        )
        cash = self.broker.available_cash()
        capital = Decimal(str(self.settings.initial_capital))
        account_equity = min(capital, cash)
        broker_positions = self.broker.get_positions()
        if not isinstance(broker_positions, list):
            self.halt("ANGELONE_POSITIONS_RESPONSE_INVALID")
            return
        open_positions = 0
        current_exposure = Decimal("0")
        sector_exposure = Decimal("0")
        sector_map = configured_risk_settings(self.settings).sector_map
        target_sector = sector_map.get(symbol)
        for row in broker_positions:
            if not isinstance(row, dict):
                self.halt("ANGELONE_POSITIONS_RESPONSE_INVALID")
                return
            try:
                quantity = int(str(row.get("netqty", "0")))
                price = Decimal(str(row.get("ltp") or row.get("averageprice") or "0"))
            except (TypeError, ValueError, ArithmeticError):
                self.halt("ANGELONE_POSITIONS_RESPONSE_INVALID")
                return
            if quantity:
                open_positions += 1
                current_exposure += abs(Decimal(quantity) * price)
                held_symbol = str(row.get("tradingsymbol") or "")
                if (
                    target_sector is not None
                    and sector_map.get(held_symbol) == target_sector
                ):
                    sector_exposure += abs(Decimal(quantity) * price)
        correlation = self._max_position_correlation(
            symbol,
            instrument,
            self.now(),
            broker_positions,
        )
        risk_settings = configured_risk_settings(self.settings).model_copy(
            update={
                "max_trade_value": min(
                    capital,
                    Decimal(str(self.settings.max_live_order_value)),
                ),
            }
        )
        risk_engine = RiskManagementEngine(risk_settings)
        sector = risk_settings.sector_map.get(symbol)
        risk = risk_engine.evaluate(
            TradeRequest(
                order_id=uuid.uuid4().hex,
                symbol=symbol,
                mode="AUTO",
                entry_price=limit_price,
                stop_loss=stop_price,
                available_cash=cash,
                buying_power=cash,
                account_equity=account_equity,
                bid_price=bid_price,
                ask_price=ask_price,
                correlation=correlation,
                daily_realized_pnl=(
                    Decimal(self.state["gross_pnl"])
                    - Decimal(self.state["estimated_costs"])
                ),
                weekly_realized_pnl=(
                    Decimal(self.state.get("weekly_pnl", "0"))
                    - Decimal(self.state["estimated_costs"])
                ),
                peak_equity=Decimal(self.state["peak_equity"]),
                open_positions=0,
                current_positions=open_positions,
                current_exposure=current_exposure,
                sector_exposure=sector_exposure,
                sector=sector,
            )
        )
        quantity = risk.quantity
        max_trade_risk = (
            account_equity
            * Decimal(str(self.settings.risk_per_trade_percent))
            / 100
        )
        while quantity > 0 and (
            (limit_price - stop_price) * quantity
            + self.runner.estimated_round_trip_cost
            > max_trade_risk
        ):
            quantity -= 1
        if not risk.approved or quantity < 1:
            log.info("Entry rejected by independent risk controls: %s", risk.reason)
            return
        gain = (limit_price - stop_price) * self.strategy.target_r_multiple * quantity
        if gain <= 2 * self.runner.estimated_round_trip_cost:
            log.info("Entry skipped: target gain does not cover twice the charges")
            return
        positions = self._open_intraday_positions(
            self.broker.get_positions()
        )
        active_orders = [
            row for row in self.broker.get_order_book()
            if self._status(row) in ACTIVE_ORDER_STATUSES
        ]
        if positions or active_orders:
            self.halt("ACCOUNT_NOT_FLAT_BEFORE_ENTRY")
            return
        self._submit(
            kind="BUY",
            instrument=instrument,
            quantity=quantity,
            price=limit_price,
            variety=NORMAL_ORDER,
            trigger=None,
        )
        position = self.state["position"]
        if position:
            self._protect(instrument)

    def _protect(self, instrument: NSEEquityInstrument) -> None:
        position = self.state["position"]
        stop = Decimal(position["stop_price"])
        limit = _tick_price(
            stop * Decimal("0.995"),
            instrument.tick_size,
        )
        position["stop_limit_price"] = str(limit)
        self.save()
        self._submit(
            kind="STOP",
            instrument=instrument,
            quantity=int(position["quantity"]),
            price=limit,
            variety=STOP_ORDER,
            trigger=stop,
        )
        if self.state["pending"]:
            return
        if not position.get("stop_order_id"):
            self.halt("BROKER_PROTECTIVE_STOP_MISSING")

    def _current_price(self, instrument: NSEEquityInstrument) -> Decimal:
        try:
            return self.feed.quote(
                instrument.token,
                self.runner.quote_max_age_seconds,
            ).price
        except AngelOneError:
            log.warning(
                "WebSocket quote unavailable for %s; using REST LTP",
                instrument.symbol,
            )
        try:
            response = self.broker.client.get_ltp(
                exchange="NSE",
                symbol=instrument.symbol,
                symbol_token=instrument.token,
            )
        except AngelOneError:
            raise AngelOneError("LIVE_EXIT_PRICE_UNAVAILABLE") from None
        return _decimal(
            response.get("ltp") if isinstance(response, dict) else None,
            "LIVE_EXIT_PRICE_UNAVAILABLE",
        )

    def manage_position(self, now: datetime, stop_requested: bool) -> None:
        position = self.state["position"]
        if position["symbol"] not in self.instruments:
            self.halt("OPEN_POSITION_INSTRUMENT_NOT_LOADED")
            return
        instrument = self.instruments[position["symbol"]]
        if not position.get("stop_order_id"):
            self.halt("BROKER_PROTECTIVE_STOP_MISSING")
            self.close_position(instrument, "PROTECTIVE_STOP_MISSING")
            return
        try:
            order = self._find_order(
                self.broker.get_order_book(),
                position["stop_order_id"],
            )
        except AngelOneError:
            self.halt("BROKER_ORDER_STATUS_UNAVAILABLE")
            return
        if order is None:
            self.halt("BROKER_PROTECTIVE_STOP_MISSING")
            return
        status = self._status(order)
        if status in TERMINAL_ORDER_STATUSES:
            filled = int(order.get("filledshares") or 0)
            if filled:
                if not self._apply_fill(
                    {
                        "kind": "SELL",
                        "symbol": position["symbol"],
                        "price": position["stop_price"],
                        "quantity": int(position["quantity"]),
                    },
                    order,
                ):
                    return
                if self.state["position"] is None:
                    self.save()
                    return
            self.state["position"]["stop_order_id"] = None
            self.save()
            self.close_position(instrument, "PROTECTIVE_STOP_INACTIVE")
            return
        if status not in ACTIVE_ORDER_STATUSES:
            self.halt("BROKER_PROTECTIVE_STOP_STATUS_INVALID")
            return
        position = self.state["position"]
        reason = None
        if stop_requested:
            reason = "EMERGENCY_STOP_FILE"
        elif now.time() >= self.runner.square_off:
            reason = "INTRADAY_SQUARE_OFF"
        else:
            try:
                price = self._current_price(instrument)
            except AngelOneError:
                self.halt("LIVE_POSITION_PRICE_UNAVAILABLE")
                return
            net_day = (
                Decimal(self.state["gross_pnl"])
                - Decimal(self.state["estimated_costs"])
                - self.runner.estimated_round_trip_cost
            )
            daily_limit = (
                Decimal(str(self.settings.initial_capital))
                * Decimal(str(self.settings.max_daily_loss_percent))
                / 100
            )
            if net_day + (
                price - Decimal(position["entry_price"])
            ) * int(position["quantity"]) <= -daily_limit:
                reason = "DAILY_LOSS_LIMIT"
                self.halt(reason)
            elif price >= Decimal(position["target_price"]):
                reason = "TARGET_REACHED"
            elif price <= Decimal(position.get("stop_limit_price", position["stop_price"])):
                reason = "STOP_LIMIT_NOT_FILLED"
            else:
                candles = self.broker.client.get_candles(
                    exchange="NSE",
                    symbol_token=instrument.token,
                    interval=self.strategy.timeframe,
                    from_date=(
                        now
                        - timedelta(
                            days=12
                            if self.strategy.timeframe == "FIVE_MINUTE"
                            else 30
                        )
                    ).strftime("%Y-%m-%d %H:%M"),
                    to_date=now.strftime("%Y-%m-%d %H:%M"),
                )
                signal = evaluate_signal(
                    candles,
                    self.strategy,
                    now=now,
                    has_open_position=True,
                    position_stop_loss=Decimal(position["stop_price"]),
                    position_target=Decimal(position["target_price"]),
                )
                if signal.action == "SELL":
                    reason = signal.reason
        if reason:
            self.close_position(instrument, reason)

    def close_position(
        self,
        instrument: NSEEquityInstrument,
        reason: str,
    ) -> None:
        position = self.state["position"]
        try:
            price = self._current_price(instrument)
        except AngelOneError:
            self.halt("LIVE_EXIT_PRICE_UNAVAILABLE")
            return
        stop_order_id = position.get("stop_order_id")
        if stop_order_id:
            try:
                row = self._find_order(
                    self.broker.get_order_book(),
                    stop_order_id,
                )
            except AngelOneError:
                self.halt("BROKER_ORDER_STATUS_UNAVAILABLE")
                return
            if row is None:
                self.halt("BROKER_PROTECTIVE_STOP_MISSING")
                return
            if self._status(row) not in TERMINAL_ORDER_STATUSES:
                try:
                    self.broker.cancel_order(stop_order_id, STOP_ORDER)
                except AngelOneError:
                    self.halt("BROKER_STOP_CANCEL_UNKNOWN")
                    return
                row = self._wait_for_terminal(stop_order_id, STOP_ORDER)
                if row is None:
                    self.halt("BROKER_STOP_CANCEL_UNCONFIRMED")
                    return
            if int(row.get("filledshares") or 0) > 0:
                if not self._apply_fill(
                    {
                        "kind": "SELL",
                        "symbol": position["symbol"],
                        "price": position["stop_price"],
                        "quantity": int(position["quantity"]),
                    },
                    row,
                ):
                    return
                if self.state["position"] is None:
                    self.save()
                    return
            self.state["position"]["stop_order_id"] = None
            self.save()
        try:
            positions = self._open_intraday_positions(
                self.broker.get_positions()
            )
        except AngelOneError:
            self.halt("BROKER_POSITION_STATUS_UNAVAILABLE")
            self._protect(instrument)
            return
        holding = next(
            (
                row for row in positions
                if row["symboltoken"] == instrument.token
            ),
            None,
        )
        if holding is None or holding["quantity"] != int(position["quantity"]):
            self.halt("BROKER_POSITION_MISMATCH_BEFORE_EXIT")
            return
        price = _tick_price(
            price * Decimal("0.997"),
            instrument.tick_size,
        )
        log.warning("Submitting live exit: %s (%s)", position["symbol"], reason)
        self._submit(
            kind="SELL",
            instrument=instrument,
            quantity=int(position["quantity"]),
            price=price,
            variety=NORMAL_ORDER,
            trigger=None,
        )
        position = self.state["position"]
        if position and not position.get("stop_order_id") and not self.state["pending"]:
            self._protect(instrument)

    def _submit(
        self,
        *,
        kind: str,
        instrument: NSEEquityInstrument,
        quantity: int,
        price: Decimal,
        variety: str,
        trigger: Decimal | None,
    ) -> None:
        tag = f"AT{uuid.uuid4().hex[:16]}"
        pending = {
            "kind": kind,
            "symbol": instrument.symbol,
            "token": instrument.token,
            "quantity": quantity,
            "price": str(price),
            "tag": tag,
            "order_id": None,
            "variety": variety,
            "trigger": str(trigger) if trigger else None,
        }
        self.state["pending"] = pending
        self.save()
        try:
            if kind == "STOP":
                order_id = self.broker.place_stop_limit(
                    instrument=instrument,
                    quantity=quantity,
                    trigger_price=trigger,
                    limit_price=price,
                    order_tag=tag,
                )
            else:
                order_id = self.broker.place_limit(
                    instrument=instrument,
                    side=kind,
                    quantity=quantity,
                    price=price,
                    order_tag=tag,
                )
        except AngelOneError as exc:
            if str(exc) == "ANGELONE_ORDER_REJECTED":
                self.state["pending"] = None
                self.save()
                if kind == "STOP":
                    self.halt("BROKER_PROTECTIVE_STOP_REJECTED")
                return
            self.halt("ORDER_SUBMISSION_OUTCOME_UNKNOWN")
            return
        pending["order_id"] = order_id
        self.save()
        if kind == "STOP":
            self._confirm_stop(pending)
            return
        row = self._wait_for_terminal(order_id, NORMAL_ORDER)
        if row is None:
            self.halt("ORDER_FINAL_STATUS_UNKNOWN")
            return
        if not self._apply_fill(pending, row):
            return
        self.state["pending"] = None
        if self._status(row) in {"rejected", "cancelled"}:
            self.state["halted"] = "BROKER_ORDER_NOT_FILLED"
        self.save()

    def _confirm_stop(self, pending: dict) -> None:
        order_id = pending["order_id"]
        for _ in range(3):
            row = self._find_order(self.broker.get_order_book(), order_id)
            if row is not None:
                status = self._status(row)
                if status in ACTIVE_ORDER_STATUSES:
                    self.state["position"]["stop_order_id"] = order_id
                    self.state["pending"] = None
                    self.save()
                    return
                if status == "complete":
                    if not self._apply_fill(
                        {**pending, "kind": "SELL"},
                        row,
                    ):
                        return
                    self.state["pending"] = None
                    self.save()
                    return
                if status in TERMINAL_ORDER_STATUSES:
                    self.state["pending"] = None
                    self.halt("BROKER_PROTECTIVE_STOP_REJECTED")
                    return
            self.sleep(1)
        self.halt("BROKER_PROTECTIVE_STOP_UNCONFIRMED")

    def _wait_for_terminal(
        self,
        order_id: str,
        variety: str,
    ) -> dict | None:
        for attempt in range(8):
            row = self._find_order(self.broker.get_order_book(), order_id)
            if row is not None and self._status(row) in TERMINAL_ORDER_STATUSES:
                return row
            if attempt == 3:
                try:
                    self.broker.cancel_order(order_id, variety)
                except AngelOneError:
                    return None
            self.sleep(1)
        return None

    def _apply_fill(self, order: dict, row: dict) -> bool:
        try:
            filled = int(row["filledshares"])
        except (KeyError, TypeError, ValueError):
            self.halt("BROKER_FILL_RESPONSE_INVALID")
            return False
        if filled < 0 or filled > int(order["quantity"]):
            self.halt("BROKER_FILL_RESPONSE_INVALID")
            return False
        if filled == 0:
            return True
        price = _decimal(
            row.get("averageprice") or order["price"],
            "BROKER_FILL_RESPONSE_INVALID",
        )
        if price <= 0:
            self.halt("BROKER_FILL_RESPONSE_INVALID")
            return False
        if order["kind"] == "BUY":
            if self.state["position"] is not None:
                self.halt("UNEXPECTED_BROKER_BUY_FILL")
                return False
            stop = _tick_price(
                price
                * (Decimal("1") - self.strategy.stop_loss_percent / 100),
                self.instruments[order["symbol"]].tick_size,
            )
            target = _tick_price(
                price
                * (
                    Decimal("1")
                    + self.strategy.stop_loss_percent
                    * self.strategy.target_r_multiple
                    / 100
                ),
                self.instruments[order["symbol"]].tick_size,
                ROUND_CEILING,
            )
            self.state["position"] = {
                "symbol": order["symbol"],
                "token": order["token"],
                "quantity": filled,
                "entry_price": str(price),
                "stop_price": str(stop),
                "target_price": str(target),
                "stop_order_id": None,
                "opened_at": self.now().isoformat(),
            }
            self.state["trades"] += 1
            log.warning("BOUGHT %s x%s at %s", order["symbol"], filled, price)
        elif order["kind"] == "SELL":
            position = self.state["position"]
            if position is None or filled > int(position["quantity"]):
                self.halt("UNEXPECTED_BROKER_SELL_FILL")
                return False
            realized = (
                price - Decimal(position["entry_price"])
            ) * filled
            self.state["gross_pnl"] = str(
                Decimal(self.state["gross_pnl"]) + realized
            )
            self.state["weekly_pnl"] = str(
                Decimal(self.state.get("weekly_pnl", "0")) + realized
            )
            position["quantity"] -= filled
            log.warning("SOLD %s x%s at %s", position["symbol"], filled, price)
            cost = self.runner.estimated_round_trip_cost if position["quantity"] == 0 else Decimal("0")
            try:  # history must never interrupt order handling
                record_trade({
                    "symbol": position["symbol"], "quantity": filled,
                    "entry": float(position["entry_price"]), "exit": float(price),
                    "pnl": float((price - Decimal(position["entry_price"])) * filled - cost),
                    "strategy": self.strategy.name,
                    "opened_at": position.get("opened_at"), "closed_at": self.now().isoformat(),
                })
            except Exception:
                log.error("Trade history write failed", exc_info=True)
            if position["quantity"] == 0:
                self.state["estimated_costs"] = str(
                    Decimal(self.state["estimated_costs"])
                    + self.runner.estimated_round_trip_cost
                )
                self.state["position"] = None
        else:
            self.halt("BROKER_ORDER_KIND_INVALID")
            return False
        return True

    @staticmethod
    def _find_order(
        rows: list[dict],
        order_id: str | None = None,
        tag: str | None = None,
    ) -> dict | None:
        if not isinstance(rows, list):
            raise AngelOneError("ANGELONE_ORDER_BOOK_RESPONSE_INVALID")
        for row in rows:
            if not isinstance(row, dict):
                raise AngelOneError("ANGELONE_ORDER_BOOK_RESPONSE_INVALID")
            if order_id and str(row.get("orderid")) == str(order_id):
                return row
            if tag and row.get("ordertag") == tag:
                return row
        return None

    @staticmethod
    def _status(row: dict) -> str:
        status = row.get("status")
        if not isinstance(status, str) or not status.strip():
            raise AngelOneError("ANGELONE_ORDER_STATUS_INVALID")
        return status.strip().lower()

    @staticmethod
    def _open_intraday_positions(rows: list[dict]) -> list[dict]:
        if not isinstance(rows, list):
            raise AngelOneError("ANGELONE_POSITIONS_RESPONSE_INVALID")
        opened = []
        for row in rows:
            if not isinstance(row, dict):
                raise AngelOneError("ANGELONE_POSITIONS_RESPONSE_INVALID")
            if row.get("producttype") != "INTRADAY":
                continue
            try:
                quantity = int(row["netqty"])
                token = row["symboltoken"]
                symbol = row["tradingsymbol"]
            except (KeyError, TypeError, ValueError):
                raise AngelOneError("ANGELONE_POSITIONS_RESPONSE_INVALID") from None
            if not isinstance(token, str) or not token.isdigit():
                raise AngelOneError("ANGELONE_POSITIONS_RESPONSE_INVALID")
            if not isinstance(symbol, str) or not symbol:
                raise AngelOneError("ANGELONE_POSITIONS_RESPONSE_INVALID")
            if quantity:
                opened.append(
                    {
                        "quantity": quantity,
                        "symboltoken": token,
                        "tradingsymbol": symbol,
                    }
                )
        return opened

    def _latest_candle_time(
        self,
        candles: list[list[object]],
        now: datetime,
    ) -> datetime | None:
        if not isinstance(candles, list):
            raise AngelOneError("ANGELONE_CANDLE_RESPONSE_INVALID")
        try:
            timestamps = []
            for row in candles:
                if not isinstance(row, list) or len(row) != 6:
                    raise ValueError
                timestamp = datetime.fromisoformat(str(row[0]))
                if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                    timestamp = timestamp.replace(tzinfo=IST)
                timestamps.append(timestamp.astimezone(IST))
        except (TypeError, ValueError, IndexError):
            raise AngelOneError("ANGELONE_CANDLE_RESPONSE_INVALID") from None
        if len(timestamps) != len(candles) or timestamps != sorted(set(timestamps)):
            raise AngelOneError("ANGELONE_CANDLE_RESPONSE_INVALID")
        interval = timedelta(
            minutes=5 if self.strategy.timeframe == "FIVE_MINUTE" else 15
        )
        completed = [
            timestamp for timestamp in timestamps
            if timestamp + interval <= now
        ]
        return completed[-1] if completed else None
