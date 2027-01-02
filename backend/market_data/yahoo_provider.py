"""Optional public Yahoo Finance OHLCV provider."""

from datetime import datetime
from pathlib import Path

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
    yahoo_symbol = symbol if "." in symbol else f"{symbol}.NS"
    interval = "1d" if timeframe == Timeframe.DAY_1 else "5m"
    frame = yf.download(
        yahoo_symbol,
        start=start.date(),
        end=end.date(),
        interval=interval,
        auto_adjust=False,
        progress=False,
    )
    if frame is None or frame.empty:
        raise ValueError("YAHOO_OHLCV_NOT_FOUND")
    frame = frame.reset_index()
    timestamp_column = "Date" if "Date" in frame.columns else "Datetime"
    normalized = pd.DataFrame(
        {
            "timestamp": frame[timestamp_column],
            "open": frame["Open"].to_numpy(),
            "high": frame["High"].to_numpy(),
            "low": frame["Low"].to_numpy(),
            "close": frame["Close"].to_numpy(),
            "volume": frame["Volume"].to_numpy(),
        }
    )
    return validate_ohlcv(normalized)
