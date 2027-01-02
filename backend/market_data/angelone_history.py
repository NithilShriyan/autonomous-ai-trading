"""Read-only, chunked Angel One historical candles for backtesting."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from backend.brokers.angelone import AngelOneClient, AngelOneError
from backend.market_data.models import Timeframe
from backend.market_data.validator import validate_ohlcv


INTERVALS = {
    Timeframe.MINUTE_5: ("FIVE_MINUTE", 30),
    Timeframe.MINUTE_15: ("FIFTEEN_MINUTE", 30),
    Timeframe.HOUR_1: ("ONE_HOUR", 30),
    Timeframe.DAY_1: ("ONE_DAY", 365),
}


def _instrument_token(
    client: AngelOneClient,
    symbol: str,
) -> str:
    matches = client.search_scrip(exchange="NSE", search_text=symbol)
    exact = [
        item
        for item in matches
        if str(item.get("tradingsymbol", "")).upper() == symbol.upper()
        or (
            symbol.upper() == "NIFTY 50"
            and str(item.get("symbolname", "")).upper() == "NIFTY 50"
        )
    ]
    tokens = {
        str(item.get("symboltoken", ""))
        for item in exact
        if str(item.get("symboltoken", "")).isdigit()
    }
    if len(tokens) != 1:
        raise AngelOneError("ANGELONE_HISTORICAL_INSTRUMENT_NOT_UNIQUE")
    return tokens.pop()


def load_angelone_history(
    client: AngelOneClient,
    *,
    symbol: str,
    start: datetime,
    end: datetime,
    timeframe: Timeframe,
) -> pd.DataFrame:
    """Fetch and validate historical candles without accessing order endpoints."""
    if not client.connected:
        raise AngelOneError("ANGELONE_NOT_CONNECTED")
    if start.tzinfo is None or end.tzinfo is None or end <= start:
        raise ValueError("ANGELONE_HISTORY_DATE_RANGE_INVALID")
    interval, chunk_days = INTERVALS[timeframe]
    token = _instrument_token(client, symbol)
    local_zone = ZoneInfo("Asia/Kolkata")
    cursor = start.astimezone(local_zone).replace(tzinfo=None)
    end_local = end.astimezone(local_zone).replace(tzinfo=None)
    frames: list[pd.DataFrame] = []
    while cursor < end_local:
        chunk_end = min(cursor + timedelta(days=chunk_days), end_local)
        candles = client.get_candles(
            exchange="NSE",
            symbol_token=token,
            interval=interval,
            from_date=cursor.strftime("%Y-%m-%d %H:%M"),
            to_date=chunk_end.strftime("%Y-%m-%d %H:%M"),
        )
        if candles:
            if any(len(row) != 6 for row in candles):
                raise AngelOneError("ANGELONE_CANDLE_ROW_INVALID")
            frames.append(
                pd.DataFrame(
                    candles,
                    columns=[
                        "timestamp",
                        "open",
                        "high",
                        "low",
                        "close",
                        "volume",
                    ],
                )
            )
        cursor = chunk_end
    if not frames:
        raise AngelOneError("ANGELONE_HISTORICAL_DATA_EMPTY")
    combined = pd.concat(frames, ignore_index=True)
    combined["timestamp"] = pd.to_datetime(
        combined["timestamp"],
        errors="coerce",
    )
    if combined["timestamp"].dt.tz is None:
        combined["timestamp"] = combined["timestamp"].dt.tz_localize(
            local_zone,
            ambiguous="raise",
            nonexistent="raise",
        )
    combined["timestamp"] = combined["timestamp"].dt.tz_convert("UTC")
    duplicates = combined[combined["timestamp"].duplicated(keep=False)]
    if not duplicates.empty:
        values = ["open", "high", "low", "close", "volume"]
        if duplicates.groupby("timestamp")[values].nunique().gt(1).any().any():
            raise AngelOneError("ANGELONE_CANDLE_CHUNK_CONFLICT")
        combined = combined.drop_duplicates(
            subset=["timestamp"],
            keep="first",
        )
    validated = validate_ohlcv(combined)
    start_utc = pd.Timestamp(start).tz_convert("UTC")
    end_utc = pd.Timestamp(end).tz_convert("UTC")
    result = validated.loc[
        (validated["timestamp"] >= start_utc)
        & (validated["timestamp"] <= end_utc)
    ].reset_index(drop=True)
    if result.empty:
        raise AngelOneError("ANGELONE_HISTORICAL_DATA_EMPTY")
    return result
