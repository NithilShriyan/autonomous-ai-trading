import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.paper_trading.repository import PaperTradingRepository
from backend.paper_trading.safety_lock import (
    PaperTradingSafetyLock,
    TradingLockedError,
)


@pytest.fixture
def database_engine():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


def test_new_account_is_locked(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        lock = PaperTradingSafetyLock(session)

        with pytest.raises(TradingLockedError):
            lock.assert_unlocked(account.id)


def test_reconciliation_unlocks_valid_account(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        lock = PaperTradingSafetyLock(session)

        result = lock.reconcile_and_unlock(
            account.id,
            market_prices={},
        )

        assert result is True

        lock.assert_unlocked(account.id)


def test_failed_reconciliation_keeps_lock(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        account.cash = -100
        session.commit()

        lock = PaperTradingSafetyLock(session)

        result = lock.reconcile_and_unlock(
            account.id,
            market_prices={},
        )

        assert result is False

        with pytest.raises(TradingLockedError):
            lock.assert_unlocked(account.id)


def test_manual_lock_blocks_trading(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        lock = PaperTradingSafetyLock(session)

        lock.reconcile_and_unlock(
            account.id,
            market_prices={},
        )

        lock.lock(
            account.id,
            "MANUAL_EMERGENCY_STOP",
        )

        with pytest.raises(TradingLockedError):
            lock.assert_unlocked(account.id)