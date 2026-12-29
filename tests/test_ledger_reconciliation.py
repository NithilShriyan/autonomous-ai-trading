from decimal import Decimal

import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.db.base import Base

from backend.paper_trading import persistence_models

from backend.paper_trading.execution_ledger_models import (
    PaperExecutionLedgerRecord,
)

from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperOrderRecord,
    PaperTradingLockRecord,
)

from backend.paper_trading.repository import PaperTradingRepository

from backend.paper_trading.safety_lock import PaperTradingSafetyLock

from backend.paper_trading.atomic_execution import AtomicPaperExecution

from backend.paper_trading.ledger_reconciliation import (
    PaperLedgerReconciliation,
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


def test_empty_account_reconciles(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)

        result = PaperLedgerReconciliation(session).reconcile(
            account.id
        )

        assert result.passed
        assert result.errors == []


def test_buy_account_reconciles(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)

        AtomicPaperExecution(session).buy(
            account.id,
            "RECON-BUY-001",
            "NSE_TEST",
            Decimal("200"),
            Decimal("195"),
        )

        result = PaperLedgerReconciliation(session).reconcile(
            account.id
        )

        assert result.passed


def test_cash_mismatch_locks_account(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)

        account.cash += Decimal("100")
        session.commit()

        result = PaperLedgerReconciliation(session).reconcile(
            account.id
        )

        assert not result.passed
        assert "CASH_BALANCE_MISMATCH" in result.errors

        lock = session.scalar(
            select(PaperTradingLockRecord).where(
                PaperTradingLockRecord.account_id == account.id
            )
        )

        assert lock.locked


def test_missing_ledger_locks_account(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)

        order = PaperOrderRecord(
            account_id=account.id,
            client_order_id="MISSING-LEDGER-001",
            symbol="NSE_TEST",
            side="BUY",
            quantity=1,
            status="FILLED",
        )

        session.add(order)
        session.commit()

        result = PaperLedgerReconciliation(session).reconcile(
            account.id
        )

        assert not result.passed
        assert "MISSING_LEDGER:MISSING-LEDGER-001" in result.errors


def test_invalid_ledger_cash_change_detected(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)

        order = PaperOrderRecord(
            account_id=account.id,
            client_order_id="INVALID-CASH-001",
            symbol="NSE_TEST",
            side="BUY",
            quantity=1,
            status="FILLED",
        )

        ledger = PaperExecutionLedgerRecord(
            account_id=account.id,
            client_order_id="INVALID-CASH-001",
            symbol="NSE_TEST",
            side="BUY",
            quantity=1,
            fill_price=Decimal("200"),
            trade_value=Decimal("200"),
            trading_cost=Decimal("1"),
            cash_change=Decimal("-100"),
        )

        session.add_all([order, ledger])
        session.commit()

        result = PaperLedgerReconciliation(session).reconcile(
            account.id
        )

        assert not result.passed
        assert any(
            error.startswith("CASH_MOVEMENT_MISMATCH")
            for error in result.errors
        )


def test_reconciliation_does_not_unlock_account(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)

        lock = PaperTradingSafetyLock(session)

        lock.lock(
            account.id,
            "MANUAL_LOCK",
        )

        result = PaperLedgerReconciliation(session).reconcile(
            account.id
        )

        assert result.passed

        lock_record = session.scalar(
            select(PaperTradingLockRecord).where(
                PaperTradingLockRecord.account_id == account.id
            )
        )

        assert lock_record.locked