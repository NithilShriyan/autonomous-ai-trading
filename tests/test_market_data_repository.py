from datetime import datetime, timezone

import pandas as pd
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.market_data.models import MarketBar
from backend.market_data.repository import (
    load_market_bars,
    upsert_market_bars,
)


def make_bars(close_values):
    return pd.DataFrame(
        {
            "timestamp": pd.date_range(
                "2026-01-01",
                periods=len(close_values),
                freq="1D",
                tz="UTC",
            ),
            "open": close_values,
            "high": [value + 1 for value in close_values],
            "low": [value - 1 for value in close_values],
            "close": close_values,
            "volume": [1000] * len(close_values),
        }
    )


def test_market_bars_upsert_is_idempotent_and_loads_in_time_order():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        assert upsert_market_bars(session, "SBIN-EQ", "1d", make_bars([100, 101])) == 2
        session.commit()

        assert upsert_market_bars(session, "SBIN-EQ", "1d", make_bars([110, 111])) == 2
        session.commit()

        count = session.scalar(
            select(func.count()).select_from(MarketBar)
        )
        bars = load_market_bars(session, "SBIN-EQ", "1d")

    assert count == 2
    assert bars["close"].tolist() == [110.0, 111.0]
    assert bars["timestamp"].is_monotonic_increasing
    engine.dispose()


def test_market_bar_query_bounds_must_be_timezone_aware():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        with pytest.raises(ValueError, match="TIMEZONE_AWARE"):
            load_market_bars(
                session,
                "SBIN-EQ",
                "1d",
                start=datetime(2026, 1, 1),
            )
    engine.dispose()
