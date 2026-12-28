from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from backend.indicators.engine import IndicatorEngine
from backend.indicators.momentum import rsi
from backend.indicators.trend import adx, ema, macd, supertrend
from backend.indicators.volatility import atr, bollinger_bands
from backend.indicators.volume import vwap


@pytest.fixture
def sample_market_data():
    count = 250

    timestamps = [
        datetime(2026, 1, 1, tzinfo=timezone.utc)
        + timedelta(minutes=5 * i)
        for i in range(count)
    ]

    close = np.linspace(100, 150, count)

    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": close - 0.25,
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": np.full(count, 1000),
        }
    )


def test_ema(sample_market_data):
    result = ema(sample_market_data["close"], 9)

    assert result.iloc[-1] > 0
    assert result.iloc[:8].isna().all()


def test_rsi(sample_market_data):
    result = rsi(sample_market_data["close"])

    assert 0 <= result.iloc[-1] <= 100


def test_macd(sample_market_data):
    result = macd(sample_market_data["close"])

    assert "macd" in result.columns
    assert "macd_signal" in result.columns


def test_bollinger_bands(sample_market_data):
    result = bollinger_bands(sample_market_data["close"])

    assert result["bb_upper"].iloc[-1] > result["bb_lower"].iloc[-1]


def test_atr(sample_market_data):
    result = atr(sample_market_data)

    assert result.iloc[-1] > 0


def test_supertrend(sample_market_data):
    result = supertrend(sample_market_data)

    assert result["supertrend_direction"].iloc[-1] in [-1, 1]


def test_adx(sample_market_data):
    result = adx(sample_market_data)

    assert "adx" in result.columns
    assert "plus_di" in result.columns
    assert "minus_di" in result.columns


def test_vwap(sample_market_data):
    result = vwap(sample_market_data)

    assert result.notna().all()


def test_complete_engine(sample_market_data):
    engine = IndicatorEngine()

    result = engine.calculate_all(sample_market_data)

    required = [
        "ema_9",
        "ema_21",
        "ema_50",
        "ema_200",
        "rsi_14",
        "macd",
        "macd_signal",
        "macd_histogram",
        "bb_upper",
        "bb_middle",
        "bb_lower",
        "atr_14",
        "supertrend",
        "supertrend_direction",
        "adx",
        "plus_di",
        "minus_di",
        "vwap",
    ]

    for column in required:
        assert column in result.columns

    assert len(result) == len(sample_market_data)


def test_invalid_ema_period(sample_market_data):
    with pytest.raises(ValueError):
        ema(sample_market_data["close"], 0)