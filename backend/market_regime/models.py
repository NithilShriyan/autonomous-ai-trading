from dataclasses import dataclass
from enum import Enum


class TrendRegime(str, Enum):
    STRONG_UPTREND = "STRONG_UPTREND"
    STRONG_DOWNTREND = "STRONG_DOWNTREND"
    SIDEWAYS = "SIDEWAYS"
    UNCERTAIN = "UNCERTAIN"


class VolatilityRegime(str, Enum):
    HIGH_VOLATILITY = "HIGH_VOLATILITY"
    LOW_VOLATILITY = "LOW_VOLATILITY"
    NORMAL_VOLATILITY = "NORMAL_VOLATILITY"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class MarketRegimeResult:
    trend: TrendRegime
    volatility: VolatilityRegime
    breakout: bool
    confidence: float
    explanation: str