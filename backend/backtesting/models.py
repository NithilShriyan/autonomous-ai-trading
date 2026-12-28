from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class BacktestTrade:
    """Store information about one completed simulated trade."""

    entry_time: datetime
    exit_time: datetime

    entry_price: float
    exit_price: float

    quantity: int

    gross_pnl: float
    trading_costs: float
    net_pnl: float

    exit_reason: str


@dataclass
class BacktestReport:
    """Store backtesting results and account performance."""

    initial_capital: float
    final_equity: float

    trades: list[BacktestTrade] = field(default_factory=list)

    equity_curve: list[float] = field(default_factory=list)

    metrics: dict = field(default_factory=dict)