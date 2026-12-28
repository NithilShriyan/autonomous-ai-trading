from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from backend.market_data.models import Timeframe
from backend.market_data.simulator import SimulatedMarketDataProvider
from backend.market_data.validator import (
    MarketDataValidationError,
    detect_missing_intervals,
    validate_ohlcv,
)


def sample_data():
    return pd.DataFrame(
        {
            "timestamp": [
                "2026-01-01T09:00:00Z",
                "2026-01-01T09:05:00Z",
            ],
            "open": [100, 102],
            "high": [105, 106],
            "low": [99, 101],
            "close": [102, 104],
            "volume": [1000, 1200],
        }
    )


def test_valid_market_data():
    result = validate_ohlcv(sample_data())

    assert len(result) == 2
    assert result["close"].iloc[0] == 102


def test_duplicate_candles_rejected():
    data = sample_data()
    data.loc[1, "timestamp"] = data.loc[0, "timestamp"]

    with pytest.raises(MarketDataValidationError):
        validate_ohlcv(data)


def test_invalid_high_rejected():
    data = sample_data()
    data.loc[0, "high"] = 90

    with pytest.raises(MarketDataValidationError):
        validate_ohlcv(data)


def test_missing_interval_detection():
    data = sample_data()
    data.loc[1, "timestamp"] = "2026-01-01T09:10:00Z"

    missing = detect_missing_intervals(
        data,
        timedelta(minutes=5),
    )

    assert len(missing) == 1


def test_simulated_provider():
    provider = SimulatedMarketDataProvider(seed=42)

    result = provider.get_historical_data(
        instrument="NSE_TEST",
        timeframe=Timeframe.MINUTE_5,
        start=datetime(2026, 1, 1, tzinfo=timezone.utc),
        end=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )

    assert not result.empty
    assert (result["high"] >= result["low"]).all()


def test_simulation_is_reproducible():
    provider = SimulatedMarketDataProvider(seed=42)

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 1, 2, tzinfo=timezone.utc)

    first = provider.get_historical_data(
        "NSE_TEST",
        Timeframe.MINUTE_15,
        start,
        end,
    )

    second = provider.get_historical_data(
        "NSE_TEST",
        Timeframe.MINUTE_15,
        start,
        end,
    )

    pd.testing.assert_frame_equal(first, second)