import pandas as pd
import pytest

from backend.market_regime.detector import MarketRegimeDetector
from backend.market_regime.models import (
    TrendRegime,
    VolatilityRegime,
)


@pytest.fixture
def regime_data():
    return pd.DataFrame(
        {
            "close": [100, 102, 105, 108, 110],
            "high": [101, 103, 106, 109, 111],
            "low": [99, 101, 104, 107, 109],
            "ema_21": [99, 100, 102, 104, 106],
            "ema_50": [98, 99, 100, 101, 102],
            "adx": [30, 31, 32, 33, 35],
            "atr_14": [2.0, 2.0, 2.0, 2.0, 2.0],
        }
    )


def test_strong_uptrend(regime_data):
    detector = MarketRegimeDetector()

    result = detector.detect(regime_data, 4)

    assert result.trend == TrendRegime.STRONG_UPTREND


def test_high_volatility(regime_data):
    data = regime_data.copy()
    data.loc[4, "atr_14"] = 5.0

    result = MarketRegimeDetector().detect(data, 4)

    assert result.volatility == VolatilityRegime.HIGH_VOLATILITY


def test_low_volatility(regime_data):
    data = regime_data.copy()
    data.loc[4, "atr_14"] = 0.5

    result = MarketRegimeDetector().detect(data, 4)

    assert result.volatility == VolatilityRegime.LOW_VOLATILITY


def test_sideways_market(regime_data):
    data = regime_data.copy()
    data.loc[4, "adx"] = 15.0

    result = MarketRegimeDetector().detect(data, 4)

    assert result.trend == TrendRegime.SIDEWAYS


def test_invalid_index(regime_data):
    with pytest.raises(IndexError):
        MarketRegimeDetector().detect(regime_data, 100)


def test_missing_columns(regime_data):
    data = regime_data.drop(columns=["adx"])

    with pytest.raises(ValueError):
        MarketRegimeDetector().detect(data, 4)


def test_insufficient_indicator_history(regime_data):
    data = regime_data.copy()
    data.loc[4, "adx"] = float("nan")

    result = MarketRegimeDetector().detect(data, 4)

    assert result.trend == TrendRegime.UNCERTAIN
    assert result.confidence == 0.0