from datetime import datetime, timezone
from datetime import timedelta
from types import SimpleNamespace
import sys

import pandas as pd
import pytest

from backend.backtesting.cli import _load_data
from backend.core.trading_settings import TradingSettings
from backend.market_data.models import Timeframe
from backend.market_data.yahoo_provider import load_yahoo_ohlcv


def _bars(close):
    timestamps = pd.date_range(
        "2024-01-01",
        periods=3,
        freq="D",
        tz="UTC",
    )
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": [close] * 3,
            "high": [close + 1] * 3,
            "low": [close - 1] * 3,
            "close": [close] * 3,
            "volume": [1000] * 3,
        }
    )


def test_yahoo_source_loads_each_symbol_and_distinct_proxy(monkeypatch):
    calls = []
    frames = {
        "A-EQ": _bars(100),
        "B-EQ": _bars(200),
        "NIFTY 50": _bars(18000),
        "NIFTYBEES-EQ": _bars(300),
    }

    def fake_yahoo(symbol, **kwargs):
        calls.append(symbol)
        return frames[symbol]

    monkeypatch.setattr(
        "backend.backtesting.cli.load_yahoo_ohlcv",
        fake_yahoo,
    )
    symbols, proxy, volume, verified, quality = _load_data(
        source="yahoo",
        symbols=["A-EQ", "B-EQ"],
        start=datetime(2024, 1, 1, tzinfo=timezone.utc),
        end=datetime(2024, 1, 3, tzinfo=timezone.utc),
        timeframe=Timeframe.DAY_1,
        settings=TradingSettings(),
        csv_path=None,
        proxy_csv=None,
        volume_csv=None,
    )

    assert calls == ["A-EQ", "B-EQ", "NIFTY 50", "NIFTYBEES-EQ"]
    assert symbols["A-EQ"]["close"].iloc[0] == 100
    assert symbols["B-EQ"]["close"].iloc[0] == 200
    assert proxy["close"].iloc[0] == 18000
    assert volume["close"].iloc[0] == 300
    assert verified is False
    assert quality is None


def test_yahoo_provider_normalizes_nse_symbols_and_end_date(monkeypatch):
    columns = pd.MultiIndex.from_product(
        [["Open", "High", "Low", "Close", "Volume"], ["SBIN.NS"]]
    )
    frame = pd.DataFrame(
        [[100, 102, 99, 101, 1000], [101, 103, 100, 102, 1100]],
        index=pd.date_range("2024-01-01", periods=2, freq="D"),
        columns=columns,
    )
    calls = []

    def download(symbol, **kwargs):
        calls.append((symbol, kwargs))
        return frame

    monkeypatch.setitem(
        sys.modules,
        "yfinance",
        SimpleNamespace(download=download),
    )
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    end = datetime(2024, 1, 2, tzinfo=timezone.utc)

    bars = load_yahoo_ohlcv(
        "SBIN-EQ",
        start=start,
        end=end,
        timeframe=Timeframe.DAY_1,
    )

    assert calls[0][0] == "SBIN.NS"
    assert calls[0][1]["end"] == end.date() + timedelta(days=1)
    assert bars["timestamp"].dt.tz is not None
    assert len(bars) == 2


def test_csv_date_range_is_applied_before_timestamp_alignment(tmp_path):
    csv_path = tmp_path / "bars.csv"
    _bars(100).to_csv(csv_path, index=False)
    symbols, proxy, volume, verified, quality = _load_data(
        source="csv",
        symbols=["A-EQ"],
        start=datetime(2024, 1, 2, tzinfo=timezone.utc),
        end=datetime(2024, 1, 2, 23, 59, tzinfo=timezone.utc),
        timeframe=Timeframe.DAY_1,
        settings=TradingSettings(),
        csv_path=str(csv_path),
        proxy_csv=None,
        volume_csv=None,
    )

    assert len(symbols["A-EQ"]) == 1
    assert len(proxy) == 1
    assert volume is None
    assert verified is False
    assert quality is None


def test_csv_data_outside_requested_date_range_is_rejected(tmp_path):
    csv_path = tmp_path / "bars.csv"
    _bars(100).to_csv(csv_path, index=False)

    with pytest.raises(ValueError, match="DATE_RANGE_HAS_NO_MARKET_DATA"):
        _load_data(
            source="csv",
            symbols=["A-EQ"],
            start=datetime(2025, 1, 1, tzinfo=timezone.utc),
            end=datetime(2025, 1, 2, tzinfo=timezone.utc),
            timeframe=Timeframe.DAY_1,
            settings=TradingSettings(),
            csv_path=str(csv_path),
            proxy_csv=None,
            volume_csv=None,
        )
