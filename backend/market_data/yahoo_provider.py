"""Optional public Yahoo Finance OHLCV provider."""

from datetime import datetime
from datetime import timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from backend.market_data.models import Timeframe
from backend.market_data.validator import validate_ohlcv


def load_yahoo_ohlcv(
    symbol: str,
    *,
    start: datetime,
    end: datetime,
    timeframe: Timeframe = Timeframe.DAY_1,
) -> pd.DataFrame:
    """Download public Yahoo data; callers must label it as public, not broker-verified."""
    try:
        import yfinance as yf
    except ImportError as exc:
        raise ValueError("YAHOO_PROVIDER_DEPENDENCY_MISSING") from exc
    normalized_symbol = symbol.upper()
    if normalized_symbol == "NIFTY 50":
        yahoo_symbol = "^NSEI"
    elif normalized_symbol.endswith("-EQ"):
        yahoo_symbol = f"{normalized_symbol[:-3]}.NS"
    else:
        yahoo_symbol = (
            symbol if "." in symbol or symbol.startswith("^")
            else f"{symbol}.NS"
        )
    interval = "1d" if timeframe == Timeframe.DAY_1 else "5m"
    frame = yf.download(
        yahoo_symbol,
        start=start.date(),
        end=end.date() + timedelta(days=1),
        interval=interval,
        auto_adjust=False,
        progress=False,
    )
    if frame is None or frame.empty:
        raise ValueError("YAHOO_OHLCV_NOT_FOUND")
    if isinstance(frame.columns, pd.MultiIndex):
        frame.columns = frame.columns.get_level_values(0)
    frame = frame.reset_index()
    timestamp_column = next(
        (
            candidate
            for candidate in ("Date", "Datetime", "index")
            if candidate in frame.columns
        ),
        None,
    )
    if timestamp_column is None:
        raise ValueError("YAHOO_TIMESTAMP_COLUMN_MISSING")
    timestamps = pd.to_datetime(frame[timestamp_column], errors="coerce")
    if timestamps.dt.tz is None:
        timestamps = timestamps.dt.tz_localize(ZoneInfo("Asia/Kolkata"))
    normalized = pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": frame["Open"].to_numpy(),
            "high": frame["High"].to_numpy(),
            "low": frame["Low"].to_numpy(),
            "close": frame["Close"].to_numpy(),
            "volume": frame["Volume"].to_numpy(),
        }
    )
    return validate_ohlcv(normalized)
