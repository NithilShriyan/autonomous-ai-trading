"""Persistence helpers for historical market bars."""

from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend.market_data.models import MarketBar, Timeframe
from backend.market_data.validator import validate_ohlcv


def _timeframe_value(timeframe: str | Timeframe) -> str:
    value = getattr(timeframe, "value", timeframe)
    if not isinstance(value, str) or not value.strip():
        raise ValueError("TIMEFRAME_REQUIRED")
    return value


def _utc_bound(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("MARKET_BAR_RANGE_MUST_BE_TIMEZONE_AWARE")
    return value.astimezone(timezone.utc)


def upsert_market_bars(
    session: Session,
    symbol: str,
    timeframe: str | Timeframe,
    data: pd.DataFrame,
) -> int:
    """Insert or update validated OHLCV bars without committing the session."""
    if not symbol.strip():
        raise ValueError("SYMBOL_REQUIRED")
    if session.bind is None or session.bind.dialect.name != "sqlite":
        raise ValueError("MARKET_BAR_STORE_REQUIRES_SQLITE")
    bars = validate_ohlcv(data)
    selected_timeframe = _timeframe_value(timeframe)
    records = []
    for row in bars.itertuples(index=False):
        timestamp = pd.Timestamp(row.timestamp).to_pydatetime()
        records.append(
            {
                "symbol": symbol,
                "timeframe": selected_timeframe,
                "timestamp": timestamp,
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
            }
        )
    if not records:
        return 0
    statement = insert(MarketBar).values(records)
    statement = statement.on_conflict_do_update(
        index_elements=[
            MarketBar.symbol,
            MarketBar.timeframe,
            MarketBar.timestamp,
        ],
        set_={
            "open": statement.excluded.open,
            "high": statement.excluded.high,
            "low": statement.excluded.low,
            "close": statement.excluded.close,
            "volume": statement.excluded.volume,
        },
    )
    session.execute(statement)
    return len(records)


def load_market_bars(
    session: Session,
    symbol: str,
    timeframe: str | Timeframe,
    start: datetime | None = None,
    end: datetime | None = None,
) -> pd.DataFrame:
    """Load stored OHLCV bars in timestamp order, optionally within UTC bounds."""
    if not symbol.strip():
        raise ValueError("SYMBOL_REQUIRED")
    selected_timeframe = _timeframe_value(timeframe)
    statement = select(MarketBar).where(
        MarketBar.symbol == symbol,
        MarketBar.timeframe == selected_timeframe,
    )
    start_utc = _utc_bound(start)
    end_utc = _utc_bound(end)
    if start_utc is not None:
        statement = statement.where(MarketBar.timestamp >= start_utc)
    if end_utc is not None:
        statement = statement.where(MarketBar.timestamp <= end_utc)
    rows = session.scalars(statement.order_by(MarketBar.timestamp)).all()
    return pd.DataFrame(
        [
            {
                "timestamp": row.timestamp,
                "open": row.open,
                "high": row.high,
                "low": row.low,
                "close": row.close,
                "volume": row.volume,
            }
            for row in rows
        ],
        columns=["timestamp", "open", "high", "low", "close", "volume"],
    ).assign(
        timestamp=lambda frame: pd.to_datetime(frame["timestamp"], utc=True)
    )
