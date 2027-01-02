from datetime import datetime, timezone

import numpy as np

from backend.market_data.csv_provider import load_csv_ohlcv
from backend.market_data.synthetic_provider import generate_synthetic_ohlcv
from backend.market_data.models import Timeframe


def test_csv_loader_validates_and_orders_ohlcv(tmp_path):
    path = tmp_path / "market.csv"
    path.write_text(
        "timestamp,open,high,low,close,volume\n"
        "2026-01-02,101,102,100,101.5,1000\n"
        "2026-01-01,100,101,99,100.5,900\n",
        encoding="utf-8",
    )

    bars = load_csv_ohlcv(path)

    assert bars["timestamp"].is_monotonic_increasing
    assert bars["close"].tolist() == [100.5, 101.5]


def test_synthetic_provider_is_explicitly_synthetic_and_valid():
    bars = generate_synthetic_ohlcv(
        start=datetime(2025, 1, 1, tzinfo=timezone.utc),
        end=datetime(2027, 1, 1, tzinfo=timezone.utc),
        timeframe=Timeframe.DAY_1,
        seed=7,
    )

    assert len(bars) >= 500
    assert np.isfinite(
        bars[["open", "high", "low", "close", "volume"]].to_numpy()
    ).all()


def test_synthetic_intraday_bars_follow_nse_sessions_without_overnight_bars():
    bars = generate_synthetic_ohlcv(
        start=datetime(2025, 1, 6, tzinfo=timezone.utc),
        end=datetime(2025, 1, 8, tzinfo=timezone.utc),
        timeframe=Timeframe.MINUTE_5,
    )
    local = bars["timestamp"].dt.tz_convert("Asia/Kolkata")

    assert local.dt.day_of_week.lt(5).all()
    assert local.dt.time.min().hour == 9
    assert local.dt.time.min().minute == 15
    assert local.dt.time.max().hour == 15
    assert local.dt.time.max().minute == 25
    assert bars.groupby(local.dt.date).size().eq(75).all()
