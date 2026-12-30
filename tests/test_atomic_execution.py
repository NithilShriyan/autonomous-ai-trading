from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base

# Register persistence models before creating database tables.
from backend.paper_trading import persistence_models

from backend.paper_trading.repository import PaperTradingRepository

from backend.paper_trading.atomic_execution import (
    AtomicPaperExecution,
    AtomicExecutionError,
)

from backend.paper_trading.safety_lock import (
    PaperTradingSafetyLock,
)
from backend.risk_management.models import RiskSettings


# ---------------------------------------------------------
# DATABASE FIXTURE
# ---------------------------------------------------------

@pytest.fixture
def database_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    yield engine

    engine.dispose()


# ---------------------------------------------------------
# HELPER: UNLOCK ACCOUNT
# ---------------------------------------------------------

def unlock_account(session, account_id):
    """
    Unlock a paper trading account after reconciliation.
    """

    lock = PaperTradingSafetyLock(session)

    result = lock.reconcile_and_unlock(
        account_id,
        market_prices={},
    )

    assert result is True


# ---------------------------------------------------------
# TEST 1: SUCCESSFUL ATOMIC BUY
# ---------------------------------------------------------

def test_atomic_buy_success(database_engine):

    with Session(database_engine) as session:

        repository = PaperTradingRepository(session)

        account = repository.create_account()

        # NEW: Reconcile and unlock the account.
        unlock_account(session, account.id)

        service = AtomicPaperExecution(session)

        order = service.buy(
            account.id,
            "ATOMIC-BUY-001",
            "NSE_TEST",
            Decimal("200"),
            Decimal("195"),
        )

        assert order is not None

        assert order.status == "FILLED"


# ---------------------------------------------------------
# TEST 2: DUPLICATE ORDER REJECTION
# ---------------------------------------------------------

def test_duplicate_order_rejected(database_engine):

    with Session(database_engine) as session:

        repository = PaperTradingRepository(session)

        account = repository.create_account()

        # Unlock before the first BUY.
        unlock_account(session, account.id)

        service = AtomicPaperExecution(session)

        service.buy(
            account.id,
            "ATOMIC-DUPLICATE-001",
            "NSE_TEST",
            Decimal("200"),
            Decimal("195"),
        )

        # Same order ID must not execute twice.
        with pytest.raises(AtomicExecutionError):

            service.buy(
                account.id,
                "ATOMIC-DUPLICATE-001",
                "NSE_TEST",
                Decimal("200"),
                Decimal("195"),
            )


# ---------------------------------------------------------
# TEST 3: INVALID STOP-LOSS REJECTION
# ---------------------------------------------------------

def test_invalid_stop_rejected(database_engine):

    with Session(database_engine) as session:

        repository = PaperTradingRepository(session)

        account = repository.create_account()

        # Unlock so the stop-loss validation can be tested.
        unlock_account(session, account.id)

        service = AtomicPaperExecution(session)

        with pytest.raises(AtomicExecutionError):

            service.buy(
                account.id,
                "ATOMIC-INVALID-STOP-001",
                "NSE_TEST",
                Decimal("200"),
                Decimal("205"),
            )


# ---------------------------------------------------------
# TEST 4: EMERGENCY STOP BLOCKS BUY
# ---------------------------------------------------------

def test_emergency_stop_blocks_buy(database_engine):

    with Session(database_engine) as session:

        repository = PaperTradingRepository(session)

        account = repository.create_account()

        # Initially unlock the account.
        unlock_account(session, account.id)

        # Activate the persistent safety lock.
        lock = PaperTradingSafetyLock(session)

        lock.lock(
            account.id,
            "MANUAL_EMERGENCY_STOP",
        )

        service = AtomicPaperExecution(session)

        with pytest.raises(AtomicExecutionError):

            service.buy(
                account.id,
                "ATOMIC-EMERGENCY-001",
                "NSE_TEST",
                Decimal("200"),
                Decimal("195"),
            )


# ---------------------------------------------------------
# TEST 5: FAILED ORDER DOES NOT CHANGE CASH
# ---------------------------------------------------------

def test_failed_order_does_not_change_cash(database_engine):

    with Session(database_engine) as session:

        repository = PaperTradingRepository(session)

        account = repository.create_account()

        # Unlock account before testing execution.
        unlock_account(session, account.id)

        # Record initial cash.
        initial_cash = account.cash

        service = AtomicPaperExecution(session)

        # Invalid stop-loss should reject the order.
        with pytest.raises(AtomicExecutionError):

            service.buy(
                account.id,
                "ATOMIC-FAILED-001",
                "NSE_TEST",
                Decimal("200"),
                Decimal("205"),
            )

        # Refresh account from database.
        session.refresh(account)

        # Cash must remain unchanged after rejection.
        assert account.cash == initial_cash


def test_atomic_buy_uses_injected_risk_settings(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()
        unlock_account(session, account.id)
        service = AtomicPaperExecution(
            session,
            risk_settings=RiskSettings(
                risk_per_trade_pct=Decimal("0.01"),
                max_daily_loss_pct=Decimal("2"),
                max_exposure_pct=Decimal("100"),
                max_open_positions=1,
                max_trade_value=Decimal("5000"),
            ),
        )

        with pytest.raises(
            AtomicExecutionError,
            match="INSUFFICIENT_RISK_BUDGET_OR_FUNDS",
        ):
            service.buy(
                account.id,
                "ATOMIC-CONFIGURED-RISK-001",
                "NSE_TEST",
                Decimal("200"),
                Decimal("195"),
            )