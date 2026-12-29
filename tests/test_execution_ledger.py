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
    PaperPositionRecord,
)

from backend.paper_trading.repository import PaperTradingRepository

from backend.paper_trading.safety_lock import PaperTradingSafetyLock

from backend.paper_trading.atomic_execution import (
    AtomicPaperExecution,
    AtomicExecutionError,
)

from backend.paper_trading.atomic_sell_execution import (
    AtomicPaperSellExecution,
    AtomicSellExecutionError,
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


def execute_buy(session, account_id, order_id="LEDGER-BUY-001"):
    return AtomicPaperExecution(session).buy(
        account_id,
        order_id,
        "NSE_TEST",
        Decimal("200"),
        Decimal("195"),
    )


def get_ledger(session, order_id):
    return session.scalar(
        select(PaperExecutionLedgerRecord).where(
            PaperExecutionLedgerRecord.client_order_id == order_id
        )
    )


def test_buy_creates_ledger(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)

        execute_buy(session, account.id)

        ledger = get_ledger(session, "LEDGER-BUY-001")

        assert ledger is not None
        assert ledger.side == "BUY"
        assert ledger.quantity > 0


def test_buy_cash_change_is_negative(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)

        cash_before = account.cash

        execute_buy(session, account.id)

        ledger = get_ledger(session, "LEDGER-BUY-001")

        session.refresh(account)

        assert ledger.cash_change < 0
        assert account.cash - cash_before == ledger.cash_change


def test_sell_creates_ledger(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)

        execute_buy(session, account.id)

        AtomicPaperSellExecution(session).sell(
            account.id,
            "LEDGER-SELL-001",
            "NSE_TEST",
            Decimal("205"),
        )

        ledger = get_ledger(session, "LEDGER-SELL-001")

        assert ledger is not None
        assert ledger.side == "SELL"


def test_sell_cash_change_is_positive(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)

        execute_buy(session, account.id)

        cash_before = account.cash

        AtomicPaperSellExecution(session).sell(
            account.id,
            "LEDGER-SELL-001",
            "NSE_TEST",
            Decimal("205"),
        )

        session.refresh(account)

        ledger = get_ledger(session, "LEDGER-SELL-001")

        assert ledger.cash_change > 0
        assert account.cash - cash_before == ledger.cash_change


def test_duplicate_buy_does_not_duplicate_ledger(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)

        execute_buy(session, account.id)

        with pytest.raises(AtomicExecutionError):
            execute_buy(session, account.id)

        ledgers = session.scalars(
            select(PaperExecutionLedgerRecord).where(
                PaperExecutionLedgerRecord.account_id == account.id
            )
        ).all()

        assert len(ledgers) == 1


def test_duplicate_sell_does_not_duplicate_ledger(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)

        execute_buy(session, account.id)

        service = AtomicPaperSellExecution(session)

        service.sell(
            account.id,
            "LEDGER-SELL-001",
            "NSE_TEST",
            Decimal("205"),
        )

        with pytest.raises(AtomicSellExecutionError):
            service.sell(
                account.id,
                "LEDGER-SELL-001",
                "NSE_TEST",
                Decimal("205"),
            )

        ledgers = session.scalars(
            select(PaperExecutionLedgerRecord).where(
                PaperExecutionLedgerRecord.client_order_id
                == "LEDGER-SELL-001"
            )
        ).all()

        assert len(ledgers) == 1


def test_failed_buy_creates_no_ledger(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)

        cash_before = account.cash

        with pytest.raises(AtomicExecutionError):
            AtomicPaperExecution(session).buy(
                account.id,
                "LEDGER-FAILED-001",
                "NSE_TEST",
                Decimal("200"),
                Decimal("205"),
            )

        session.refresh(account)

        assert account.cash == cash_before
        assert get_ledger(session, "LEDGER-FAILED-001") is None


def test_ledger_survives_new_session(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)
        account_id = account.id

        execute_buy(session, account_id)

    with Session(database_engine) as session:
        ledger = get_ledger(session, "LEDGER-BUY-001")

        assert ledger is not None
        assert ledger.account_id == account_id