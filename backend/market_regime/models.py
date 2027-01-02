from dataclasses import dataclass
from datetime import datetime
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


@dataclass(frozen=True)
class RegimeInfo:
    """Training statistics and constrained strategy hints for one HMM state."""

    regime_id: int
    regime_name: str
    expected_return: float
    expected_volatility: float
    recommended_strategy_type: str
    max_leverage_allowed: float
    max_position_size_pct: float
    min_confidence_to_act: float


@dataclass(frozen=True)
class RegimeState:
    """Causally filtered state and stability for the latest completed bar."""

    label: str
    state_id: int
    probability: float
    state_probabilities: dict[str, float]
    timestamp: datetime
    is_confirmed: bool
    consecutive_bars: int


@dataclass(frozen=True)
class Signal:
    """A strategy-produced, HMM-aware allocation signal."""

    symbol: str
    direction: str
    confidence: float
    entry_price: float
    stop_loss: float
    take_profit: float | None
    position_size_pct: float
    leverage: float
    regime_id: int
    regime_name: str
    regime_probability: float
    timestamp: datetime
    reasoning: str
    strategy_name: str
    metadata: dict