from dataclasses import dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True)
class WorkerDecision:
    timestamp: datetime
    mode: Literal["PAPER"]
    action: Literal["NO_TRADE", "PAPER_PROPOSAL"]
    reason: str
    strategy_id: int | None = None
    symbol: str | None = None
    quantity: int = 0