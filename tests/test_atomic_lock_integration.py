from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.paper_trading.atomic_execution import (
    AtomicExecutionError,
    AtomicPaperExecution,
)
from backend.paper_trading.repository import PaperTradingRepository
from backend.paper_trading.safety_lock import PaperTradingSafetyLock


@pytest.fixture
def database_engine():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


def test_missing_lock_blocks_buy(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        service = AtomicPaperExecution(session)

        with pytest.raises(AtomicExecutionError):
            service.buy(
                account.id,
                "LOCK-BUY-001",
                "NSE_TEST",
                Decimal("200"),
                Decimal("195"),
            )


def test_locked_account_blocks_buy(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        PaperTradingSafetyLock(session).get_or_create(account.id)

        service = AtomicPaperExecution(session)

        with pytest.raises(AtomicExecutionError):
            service.buy(
                account.id,
                "LOCK-BUY-002",
                "NSE_TEST",
                Decimal("200"),
                Decimal("195"),
            )


def test_reconciled_account_allows_buy(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        lock = PaperTradingSafetyLock(session)

        assert lock.reconcile_and_unlock(
            account.id,
            market_prices={},
        )

        service = AtomicPaperExecution(session)

        order = service.buy(
            account.id,
            "LOCK-BUY-003",
            "NSE_TEST",
            Decimal("200"),
            Decimal("195"),
        )

        assert order.status == "FILLED"


def test_emergency_stop_blocks_after_unlock(database_engine):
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

        service = AtomicPaperExecution(session)

        with pytest.raises(AtomicExecutionError):
            service.buy(
                account.id,
                "LOCK-BUY-004",
                "NSE_TEST",
                Decimal("200"),
                Decimal("195"),
            )