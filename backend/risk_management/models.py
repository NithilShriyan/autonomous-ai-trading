from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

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