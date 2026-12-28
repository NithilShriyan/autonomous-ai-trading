from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db.models import (
    GeneratedStrategy,
    StrategyVersion,
)
from backend.trade_memory.engine import TradeMemoryEngine


def test_trade_memory_storage():
    engine = create_engine("sqlite+pysqlite:///:memory:")

    Base.metadata.create_all(engine)

    with Session(engine) as session:
        strategy = GeneratedStrategy(
            name="Memory Test Strategy",
            status="CANDIDATE",
        )

        version = StrategyVersion(
            version=1,
            rules={},
            parameters={},
        )

        strategy.versions.append(version)

        session.add(strategy)
        session.commit()

        memory = TradeMemoryEngine(session)

        trade = memory.remember_trade(
            trade_data={
                "strategy_version_id": version.id,
                "symbol": "NSE_TEST",
                "entry_time": datetime(
                    2026, 1, 1, tzinfo=timezone.utc
                ),
                "exit_time": datetime(
                    2026, 1, 2, tzinfo=timezone.utc
                ),
                "entry_price": 100.0,
                "exit_price": 105.0,
                "quantity": 10,
                "gross_pnl": 50.0,
                "trading_costs": 5.0,
                "net_pnl": 45.0,
                "outcome": "WIN",
            },
            indicator_values={
                "rsi_14": 55.0,
                "adx": 30.0,
            },
            market_regime="STRONG_UPTREND",
        )

        assert trade.id is not None
        assert trade.net_pnl == 45.0

    engine.dispose()


def test_learning_report_empty_database():
    engine = create_engine("sqlite+pysqlite:///:memory:")

    Base.metadata.create_all(engine)

    with Session(engine) as session:
        memory = TradeMemoryEngine(session)

        report = memory.generate_learning_report()

        assert report["analysis"]["total_trades"] == 0
        assert report["analysis"]["loss_rate"] == 0.0

    engine.dispose()