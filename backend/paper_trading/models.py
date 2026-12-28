from dataclasses import dataclass, field
from decimal import Decimal
from datetime import datetime


@dataclass
class PaperPosition:
    symbol: str
    quantity: int
    entry_price: Decimal
    entry_time: datetime
    entry_cost: Decimal = Decimal("0")


@dataclass
class PaperTrade:
    symbol: str
    quantity: int
    entry_price: Decimal
    exit_price: Decimal
    entry_time: datetime
    exit_time: datetime
    gross_pnl: Decimal
    trading_costs: Decimal
    net_pnl: Decimal
    exit_reason: str


@dataclass
class PaperAccount:
    initial_capital: Decimal = Decimal("5000")
    cash: Decimal = Decimal("5000")

    positions: dict[str, PaperPosition] = field(
        default_factory=dict
    )

    closed_trades: list[PaperTrade] = field(
        default_factory=list
    )

    processed_order_ids: set[str] = field(
        default_factory=set
    )