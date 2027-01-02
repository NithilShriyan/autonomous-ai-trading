"""Synthetic OHLCV provider for development and test-only backtests."""

from datetime import datetime
from datetime import time, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from backend.market_data.models import Timeframe
from backend.market_data.validator import validate_ohlcv


def generate_synthetic_ohlcv(
    *,
    start: datetime,
    end: datetime,
    seed: int = 42,
    timeframe: Timeframe = Timeframe.DAY_1,
    initial_close: float = 1000.0,
) -> pd.DataFrame:
    """Generate clearly synthetic OHLCV candles with timezone-aware dates."""
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("Synthetic market dates must be timezone-aware")
    if end <= start:
        raise ValueError("Synthetic end date must follow start date")
    if timeframe == Timeframe.DAY_1:
        timestamps = pd.date_range(start=start, end=end, freq="D")
        timestamps = timestamps[timestamps.day_of_week < 5]
    elif timeframe == Timeframe.MINUTE_5:
        local_start = start.astimezone(ZoneInfo("Asia/Kolkata")).date()
        local_end = end.astimezone(ZoneInfo("Asia/Kolkata")).date()
        days = pd.date_range(local_start, local_end, freq="D")
        session_times = []
        for day in days:
            if day.day_of_week >= 5:
                continue
            session_start = datetime.combine(
                day.date(),
                time(9, 15),
                tzinfo=ZoneInfo("Asia/Kolkata"),
            )
            session_times.extend(
                pd.date_range(
                    session_start,
                    session_start + timedelta(minutes=375),
                    freq="5min",
                    inclusive="left",
                )
            )
        timestamps = pd.DatetimeIndex(session_times).tz_convert("UTC")
        timestamps = timestamps[(timestamps >= start) & (timestamps <= end)]
    else:
        raise ValueError("SYNTHETIC_TIMEFRAME_UNSUPPORTED")
    if len(timestamps) < 2:
        raise ValueError("Synthetic market range is too short")
    rng = np.random.default_rng(seed)
    returns = rng.normal(0.0002, 0.012, len(timestamps))
    close = initial_close * np.exp(np.cumsum(returns))
    open_values = np.r_[close[0], close[:-1]] * rng.uniform(
        0.995,
        1.005,
        len(close),
    )
    high = np.maximum(open_values, close) * rng.uniform(
        1.001,
        1.025,
        len(close),
    )
    low = np.minimum(open_values, close) * rng.uniform(
        0.975,
        0.999,
        len(close),
    )
    volume = rng.integers(100000, 900000, len(close))
    frame = pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": open_values,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        }
    )
    return validate_ohlcv(frame)
