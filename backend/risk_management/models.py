from dataclasses import dataclass, field
from datetime import date, datetime
import json
from pathlib import Path
from decimal import Decimal
from typing import Literal, Mapping

from pydantic import BaseModel, Field, field_validator

from backend.core.trading_settings import configured_initial_capital


class RiskSettings(BaseModel):
    """Configurable risk limits for the live execution path."""

    risk_per_trade_pct: Decimal = Field(
        default=Decimal("0.5"), gt=0, le=100
    )
    max_daily_loss_pct: Decimal = Field(
        default=Decimal("2"), gt=0, le=100
    )
    max_exposure_pct: Decimal = Field(
        default=Decimal("100"), gt=0, le=100
    )
    max_open_positions: int = Field(default=1, ge=1)
    max_trade_value: Decimal = Field(
        default_factory=lambda: Decimal(str(configured_initial_capital())),
        gt=0,
    )
    max_sector_exposure_pct: Decimal = Field(default=Decimal("30"), gt=0, le=100)
    max_single_position_pct: Decimal = Field(default=Decimal("15"), gt=0, le=100)
    max_leverage: Decimal = Field(default=Decimal("1.25"), ge=1)
    max_orders_per_day: int = Field(default=20, ge=1)
    min_position_inr: Decimal = Field(default=Decimal("100"), ge=0)
    daily_reduce_pct: Decimal = Field(default=Decimal("2"), gt=0, le=100)
    daily_halt_pct: Decimal = Field(default=Decimal("3"), gt=0, le=100)
    weekly_reduce_pct: Decimal = Field(default=Decimal("5"), gt=0, le=100)
    weekly_halt_pct: Decimal = Field(default=Decimal("7"), gt=0, le=100)
    peak_halt_pct: Decimal = Field(default=Decimal("10"), gt=0, le=100)
    max_bid_ask_spread_pct: Decimal = Field(default=Decimal("0.5"), gt=0, le=100)
    duplicate_order_seconds: int = Field(default=60, ge=0)
    correlation_reduce: Decimal = Field(default=Decimal("0.70"), gt=0, le=1)
    correlation_reject: Decimal = Field(default=Decimal("0.85"), gt=0, le=1)
    correlation_window_days: int = Field(default=60, ge=2)
    sector_map: dict[str, str] = Field(default_factory=dict)
    halt_lock_path: str = "trading_halted.lock"


class TradeRequest(BaseModel):
    """A proposed long-only trade."""

    order_id: str = Field(min_length=1)
    symbol: str = Field(min_length=1)
    side: Literal["BUY"] = "BUY"
    mode: Literal["AUTO"] = "AUTO"

    entry_price: Decimal = Field(gt=0)
    stop_loss: Decimal = Field(gt=0)
    available_cash: Decimal = Field(ge=0)
    account_equity: Decimal = Field(gt=0)
    daily_realized_pnl: Decimal = Decimal("0")
    open_positions: int = Field(ge=0)
    current_exposure: Decimal = Field(default=Decimal("0"), ge=0)
    sector: str | None = None
    bid_price: Decimal | None = None
    ask_price: Decimal | None = None
    tradable: bool = True
    overnight: bool = False
    uncertainty: bool = False
    flickering: bool = False
    correlation: Decimal | None = None
    weekly_realized_pnl: Decimal = Decimal("0")
    peak_equity: Decimal | None = None
    sector_exposure: Decimal = Decimal("0")
    buying_power: Decimal | None = None
    leverage: Decimal = Decimal("1")
    proposed_timestamp: datetime | None = None
    orders_today: int = 0
    current_positions: int = 0

    @field_validator("order_id", "symbol")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank.")
        return value


@dataclass(frozen=True)
class RiskDecision:
    approved: bool
    quantity: int
    reason: str
    estimated_trade_value: Decimal = Decimal("0")
    estimated_stop_risk: Decimal = Decimal("0")
    status: Literal["approved", "modified_signal", "rejected"] = "approved"
    rejection_reason: str | None = None
    modifications: dict[str, object] = field(default_factory=dict)


@dataclass
class PortfolioState:
    equity: Decimal
    cash: Decimal
    buying_power: Decimal
    positions: dict[str, dict[str, object]] = field(default_factory=dict)
    daily_pnl: Decimal = Decimal("0")
    weekly_pnl: Decimal = Decimal("0")
    peak_equity: Decimal | None = None
    drawdown: Decimal = Decimal("0")
    circuit_breaker_status: str = "NORMAL"
    flicker_rate: Decimal = Decimal("0")


class CircuitBreaker:
    """Shared portfolio circuit breakers with an explicit peak-loss lock."""

    def __init__(
        self,
        settings: RiskSettings,
        *,
        initial_equity: Decimal,
        lock_path: str | Path | None = None,
    ) -> None:
        self.settings = settings
        self.daily_start = initial_equity
        self.weekly_start = initial_equity
        self.peak_equity = initial_equity
        self.current_equity = initial_equity
        self.status = "NORMAL"
        self.history: list[dict[str, object]] = []
        self.lock_path = Path(lock_path or settings.halt_lock_path)
        self._active_day: date | None = None
        self._active_week: tuple[int, int] | None = None

    def check(
        self,
        equity: Decimal,
        *,
        timestamp: datetime | None = None,
        positions: Mapping[str, object] | None = None,
        regime: str | None = None,
    ) -> list[str]:
        self.current_equity = equity
        moment = timestamp or datetime.now().astimezone()
        today = moment.date()
        iso_year, iso_week, _ = moment.isocalendar()
        week = (iso_year, iso_week)
        if self._active_day != today:
            self.reset_daily(equity)
            self._active_day = today
        if self._active_week != week:
            self.reset_weekly(equity)
            self._active_week = week

        self.peak_equity = max(self.peak_equity, equity)
        daily_loss = max(
            Decimal("0"),
            (self.daily_start - equity) / max(self.daily_start, Decimal("1")),
        ) * Decimal("100")
        weekly_loss = max(
            Decimal("0"),
            (self.weekly_start - equity) / max(self.weekly_start, Decimal("1")),
        ) * Decimal("100")
        peak_loss = max(
            Decimal("0"),
            (self.peak_equity - equity) / max(self.peak_equity, Decimal("1")),
        ) * Decimal("100")
        triggers: list[str] = []

        if peak_loss > self.settings.peak_halt_pct:
            triggers.append("MAX_DRAWDOWN_FROM_PEAK")
            self.status = "PEAK_HALT"
            self.lock_path.write_text(
                json.dumps(
                    {
                        "reason": "MAX_DRAWDOWN_FROM_PEAK",
                        "drawdown_pct": str(peak_loss),
                        "equity": str(equity),
                        "timestamp": moment.isoformat(),
                        "regime": regime,
                        "positions_closed": [],
                    },
                    sort_keys=True,
                ),
                encoding="utf-8",
            )
        if daily_loss > self.settings.daily_halt_pct:
            triggers.append("DAILY_DRAWDOWN_HALT")
            self.status = "DAILY_HALT"
        elif daily_loss > self.settings.daily_reduce_pct:
            triggers.append("DAILY_DRAWDOWN_REDUCE")
            if self.status == "NORMAL":
                self.status = "DAILY_REDUCE"
        if weekly_loss > self.settings.weekly_halt_pct:
            triggers.append("WEEKLY_DRAWDOWN_HALT")
            self.status = "WEEKLY_HALT"
        elif weekly_loss > self.settings.weekly_reduce_pct:
            triggers.append("WEEKLY_DRAWDOWN_REDUCE")
            if self.status == "NORMAL":
                self.status = "WEEKLY_REDUCE"

        for reason in triggers:
            self.history.append(
                {
                    "timestamp": moment.isoformat(),
                    "breaker_type": reason,
                    "drawdown_pct": str(
                        peak_loss
                        if reason == "MAX_DRAWDOWN_FROM_PEAK"
                        else daily_loss
                        if "DAILY" in reason
                        else weekly_loss
                    ),
                    "equity": str(equity),
                    "positions_closed": (
                        sorted(positions) if positions is not None else []
                    ),
                    "hmm_regime": regime,
                }
            )
        return triggers

    def update(self, pnl: Decimal) -> list[str]:
        """Update the active equity baselines using realized P&L."""
        equity = self.current_equity + pnl
        self.current_equity = equity
        return self.check(equity)

    def reset_daily(self, equity: Decimal | None = None) -> None:
        if equity is not None:
            self.daily_start = equity
        if self.status in {"DAILY_REDUCE", "DAILY_HALT"}:
            self.status = "NORMAL"

    def reset_weekly(self, equity: Decimal | None = None) -> None:
        if equity is not None:
            self.weekly_start = equity
        if self.status in {"WEEKLY_REDUCE", "WEEKLY_HALT"}:
            self.status = "NORMAL"

    def get_history(self) -> list[dict[str, object]]:
        return [dict(event) for event in self.history]

    def clear_peak_lock(
        self,
        owner_confirmation: str,
    ) -> bool:
        """Manually clear a peak-loss lock after explicit owner review."""
        if owner_confirmation != "CONFIRM_CLEAR_PEAK_LOCK":
            raise PermissionError("EXPLICIT_OWNER_CONFIRMATION_REQUIRED")
        if not self.lock_path.exists():
            self.status = "NORMAL"
            return True
        self.lock_path.unlink()
        self.status = "NORMAL"
        return True