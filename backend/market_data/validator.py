from datetime import date, timedelta
from zoneinfo import ZoneInfo

import pandas as pd


REQUIRED_COLUMNS = [
    "timestamp",
    "open",
    "high",
    "low",
    "close",
    "volume",
]


class MarketDataValidationError(ValueError):
    """Raised when market data is invalid."""


def validate_nse_intraday_sessions(
    data: pd.DataFrame,
    holidays: set[date] | frozenset[date] = frozenset(),
) -> dict:
    """Reject out-of-session 5-minute bars and report observed session gaps."""
    validated = validate_ohlcv(data)
    local = validated["timestamp"].dt.tz_convert(ZoneInfo("Asia/Kolkata"))
    minute_of_day = local.dt.hour * 60 + local.dt.minute
    session_open = 9 * 60 + 15
    session_close = 15 * 60 + 25
    if (
        local.dt.dayofweek.ge(5).any()
        or local.dt.date.isin(holidays).any()
        or minute_of_day.lt(session_open).any()
        or minute_of_day.gt(session_close).any()
        or ((minute_of_day - session_open) % 5 != 0).any()
        or local.dt.second.ne(0).any()
    ):
        raise MarketDataValidationError("NSE_INTRADAY_BAR_OUTSIDE_SESSION")
    sessions = int(local.dt.date.nunique())
    expected = sessions * 75
    observed = len(validated)
    return {
        "timezone": "Asia/Kolkata",
        "session_count": sessions,
        "bars_per_session": 75,
        "observed_bars": observed,
        "expected_bars": expected,
        "missing_bars": max(0, expected - observed),
    }


def validate_ohlcv(data: pd.DataFrame) -> pd.DataFrame:
    """Validate and sort OHLCV candles."""

    missing = [
        column
        for column in REQUIRED_COLUMNS
        if column not in data.columns
    ]

    if missing:
        raise MarketDataValidationError(
            f"Missing columns: {missing}"
        )

    if data.empty:
        raise MarketDataValidationError(
            "Market data cannot be empty."
        )

    result = data.copy()

    result["timestamp"] = pd.to_datetime(
        result["timestamp"],
        utc=True,
        errors="coerce",
    )

    if result["timestamp"].isna().any():
        raise MarketDataValidationError(
            "Invalid timestamps detected."
        )

    if result["timestamp"].duplicated().any():
        raise MarketDataValidationError(
            "Duplicate candle timestamps detected."
        )

    numeric_columns = [
        "open",
        "high",
        "low",
        "close",
        "volume",
    ]

    for column in numeric_columns:
        result[column] = pd.to_numeric(
            result[column],
            errors="coerce",
        )

    if result[numeric_columns].isna().any().any():
        raise MarketDataValidationError(
            "Missing or invalid numeric values."
        )

    prices = result[["open", "high", "low", "close"]]

    if (prices <= 0).any().any():
        raise MarketDataValidationError(
            "OHLC prices must be positive."
        )

    if (result["volume"] < 0).any():
        raise MarketDataValidationError(
            "Volume cannot be negative."
        )

    if (
        result["high"]
        < result[["open", "close", "low"]].max(axis=1)
    ).any():
        raise MarketDataValidationError(
            "Invalid high prices."
        )

    if (
        result["low"]
        > result[["open", "close", "high"]].min(axis=1)
    ).any():
        raise MarketDataValidationError(
            "Invalid low prices."
        )

    return result.sort_values(
        "timestamp"
    ).reset_index(drop=True)


def detect_missing_intervals(
    data: pd.DataFrame,
    timeframe: timedelta,
) -> list[pd.Timestamp]:
    """
    Detect gaps in a continuous time series.

    Do not use this directly to identify missing NSE candles
    across weekends, holidays, or market closures.
    """

    if timeframe <= timedelta(0):
        raise ValueError("Timeframe must be positive.")

    validated = validate_ohlcv(data)

    timestamps = pd.DatetimeIndex(validated["timestamp"])

    expected = pd.date_range(
        start=timestamps.min(),
        end=timestamps.max(),
        freq=pd.Timedelta(timeframe),
    )

    return list(expected.difference(timestamps))