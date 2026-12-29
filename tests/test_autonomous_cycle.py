from datetime import datetime, timezone
from decimal import Decimal

import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base

from backend.paper_trading import persistence_models
from backend.paper_trading import execution_ledger_models

from backend.paper_trading.repository import PaperTradingRepository
from backend.paper_trading.safety_lock import PaperTradingSafetyLock

from backend.paper_trading.decision_pipeline import MarketObservation

from backend.paper_trading.autonomous_cycle import (
    AutonomousPaperTradingCycle,
)


@pytest.fixture
def database_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


def create_account(session):
    account = PaperTradingRepository(session).create_account()

    assert PaperTradingSafetyLock(session).reconcile_and_unlock(
        account.id,
        market_prices={},
    )

    return account


def observation(prices):
    return MarketObservation(
        symbol="NSE_TEST",
        prices=[Decimal(str(p)) for p in prices],
        timestamp=datetime.now(timezone.utc),
    )


def test_hold_cycle(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)

        result = AutonomousPaperTradingCycle(session).run(
            account.id,
            observation([200] * 21),
        )

        assert result.action == "HOLD"
        assert not result.executed


def test_buy_cycle(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)
        account_id = account.id

    # Previous short MA is below long MA.
    # Final price moves short MA above long MA.
    prices = [200] * 16 + [190] * 4 + [250]

    with Session(database_engine) as session:
        result = AutonomousPaperTradingCycle(session).run(
            account_id,
            observation(prices),
        )

        assert result.action == "BUY"
        assert result.executed


def test_sell_without_position_rejected(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)
        account_id = account.id

    # Previous short MA is above long MA.
    # Final price moves short MA below long MA.
    prices = [200] * 16 + [210] * 4 + [150]

    with Session(database_engine) as session:
        result = AutonomousPaperTradingCycle(session).run(
            account_id,
            observation(prices),
        )

        assert result.action == "SELL"
        assert not result.executed