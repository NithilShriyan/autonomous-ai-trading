from datetime import datetime, timezone

import pytest

from backend.market_data.models import Timeframe
from backend.paper_trading.upstox_candle_provider import (
    UpstoxCandleProvider,
    UpstoxCandleProviderError,
)


def test_hourly_candles_use_native_upstox_v3_interval(monkeypatch):
    observed = {}

    class FakeResponse:
        @staticmethod
        def raise_for_status():
            return None

        @staticmethod
        def json():
            return {
                "status": "success",
                "data": {
                    "candles": [
                        ["2026-01-05T10:15:00+05:30", 103, 106, 102, 105, 40],
                        ["2026-01-05T09:15:00+05:30", 100, 103, 99, 102, 30],
                    ]
                },
            }

    class FakeClient:
        def __init__(self, timeout):
            observed["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def get(self, url, **kwargs):
            observed["url"] = url
            observed["headers"] = kwargs["headers"]
            return FakeResponse()

    monkeypatch.setattr(
        "backend.paper_trading.upstox_candle_provider.httpx.Client",
        FakeClient,
    )
    provider = UpstoxCandleProvider("test-access-token")
    result = provider.get_historical_data(
        instrument="NSE_EQ|INE002A01018",
        timeframe=Timeframe.HOUR_1,
        start=datetime(2026, 1, 5, tzinfo=timezone.utc),
        end=datetime(2026, 1, 5, 23, 59, tzinfo=timezone.utc),
    )

    assert (
        "/v3/historical-candle/NSE_EQ%7CINE002A01018/hours/1/"
        in observed["url"]
    )
    assert observed["headers"]["Authorization"] == "Bearer test-access-token"
    assert len(result) == 2
    assert result.iloc[0]["open"] == 100
    assert result.iloc[0]["high"] == 103
    assert result.iloc[0]["low"] == 99
    assert result.iloc[0]["close"] == 102
    assert result.iloc[0]["volume"] == 30


def test_five_minute_history_rejects_ranges_beyond_upstox_limit():
    provider = UpstoxCandleProvider("test-access-token")

    with pytest.raises(
        UpstoxCandleProviderError,
        match="UPSTOX_HISTORY_RANGE_EXCEEDED:31_DAYS",
    ):
        provider.get_historical_data(
            instrument="NSE_EQ|INE002A01018",
            timeframe=Timeframe.MINUTE_5,
            start=datetime(2026, 1, 1, tzinfo=timezone.utc),
            end=datetime(2026, 2, 2, 23, 59, tzinfo=timezone.utc),
        )


def test_provider_requires_timezone_aware_dates():
    provider = UpstoxCandleProvider("test-access-token")

    with pytest.raises(
        UpstoxCandleProviderError,
        match="HISTORICAL_DATES_MUST_INCLUDE_TIMEZONE",
    ):
        provider.get_historical_data(
            instrument="NSE_EQ|INE002A01018",
            timeframe=Timeframe.HOUR_1,
            start=datetime(2026, 1, 1),
            end=datetime(2026, 1, 2),
        )
