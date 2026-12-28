from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class Timeframe(str, Enum):
    MINUTE_5 = "5m"
    MINUTE_15 = "15m"
    HOUR_1 = "1h"
    DAY_1 = "1d"


@dataclass(frozen=True)
class Candle:
    instrument: str
    timeframe: Timeframe
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int