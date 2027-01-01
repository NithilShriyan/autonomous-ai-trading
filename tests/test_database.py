from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db.models import (
    GeneratedStrategy,
    StrategyVersion,
)
from backend.market_data.models import MarketBar


def test_database_tables():
    engine = create_engine("sqlite+pysqlite:///:memory:")

    Base.metadata.create_all(engine)

    tables = inspect(engine).get_table_names()

    assert "generated_strategies" in tables
    assert "strategy_versions" in tables
    assert "trades" in tables
    assert "backtest_results" in tables
    assert "market_bars" in tables

    engine.dispose()


def test_strategy_creation():
    engine = create_engine("sqlite+pysqlite:///:memory:")

    Base.metadata.create_all(engine)

    with Session(engine) as session:
        strategy = GeneratedStrategy(
            name="Auto Generated Strategy 001",
            status="CANDIDATE",
        )

        strategy.versions.append(
            StrategyVersion(
                version=1,
                rules={
                    "entry": "EMA_9 > EMA_21",
                    "exit": "EMA_9 < EMA_21",
                },
                parameters={
                    "ema_fast": 9,
                    "ema_slow": 21,
                },
            )
        )

        session.add(strategy)
        session.commit()

        assert strategy.id is not None
        assert strategy.versions[0].strategy_id == strategy.id

    engine.dispose()