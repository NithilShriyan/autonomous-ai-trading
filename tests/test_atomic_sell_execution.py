from decimal import Decimal

import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.db.base import Base

from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperOrderRecord,
    PaperPositionRecord,
    PaperTradeRecord,
)

from backend.paper_trading.repository import PaperTradingRepository

from backend.paper_trading.safety_lock import PaperTradingSafetyLock

from backend.paper_trading.atomic_execution import AtomicPaperExecution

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


def create_account_with_position(session):

    repository = PaperTradingRepository(session)

    account = repository.create_account()

    lock = PaperTradingSafetyLock(session)

    assert lock.reconcile_and_unlock(
        account.id,
        market_prices={},
    )

    buy_service = AtomicPaperExecution(session)

    buy_service.buy(
        account.id,
        "BUY-FOR-SELL-001",
        "NSE_TEST",
        Decimal("200"),
        Decimal("195"),
    )

    return account


def test_atomic_sell_success(database_engine):

    with Session(database_engine) as session:

        account = create_account_with_position(session)

        sell_service = AtomicPaperSellExecution(session)

        trade = sell_service.sell(
            account.id,
            "SELL-001",
            "NSE_TEST",
            Decimal("205"),
        )

        assert trade is not None

        assert trade.quantity > 0

        assert trade.exit_price > 0

        assert trade.net_pnl is not None


def test_sell_removes_position(database_engine):

    with Session(database_engine) as session:

        account = create_account_with_position(session)

        sell_service = AtomicPaperSellExecution(session)

        sell_service.sell(
            account.id,
            "SELL-002",
            "NSE_TEST",
            Decimal("205"),
        )

        positions = session.scalars(
            select(PaperPositionRecord).where(
                PaperPositionRecord.account_id == account.id
            )
        ).all()

        assert len(positions) == 0


def test_sell_creates_trade_record(database_engine):

    with Session(database_engine) as session:

        account = create_account_with_position(session)

        sell_service = AtomicPaperSellExecution(session)

        sell_service.sell(
            account.id,
            "SELL-003",
            "NSE_TEST",
            Decimal("205"),
        )

        trades = session.scalars(
            select(PaperTradeRecord).where(
                PaperTradeRecord.account_id == account.id
            )
        ).all()

        assert len(trades) == 1


def test_duplicate_sell_rejected(database_engine):

    with Session(database_engine) as session:

        account = create_account_with_position(session)

        sell_service = AtomicPaperSellExecution(session)

        sell_service.sell(
            account.id,
            "SELL-DUPLICATE",
            "NSE_TEST",
            Decimal("205"),
        )

        with pytest.raises(AtomicSellExecutionError):

            sell_service.sell(
                account.id,
                "SELL-DUPLICATE",
                "NSE_TEST",
                Decimal("205"),
            )


def test_sell_without_position_rejected(database_engine):

    with Session(database_engine) as session:

        repository = PaperTradingRepository(session)

        account = repository.create_account()

        sell_service = AtomicPaperSellExecution(session)

        with pytest.raises(AtomicSellExecutionError):

            sell_service.sell(
                account.id,
                "SELL-NO-POSITION",
                "NSE_TEST",
                Decimal("205"),
            )


def test_sell_updates_cash(database_engine):

    with Session(database_engine) as session:

        account = create_account_with_position(session)

        cash_before = account.cash

        sell_service = AtomicPaperSellExecution(session)

        sell_service.sell(
            account.id,
            "SELL-CASH-001",
            "NSE_TEST",
            Decimal("205"),
        )

        session.refresh(account)

        assert account.cash > cash_before


def test_sell_when_locked_allowed(database_engine):

    with Session(database_engine) as session:

        account = create_account_with_position(session)

        lock = PaperTradingSafetyLock(session)

        lock.lock(
            account.id,
            "EMERGENCY_RISK_REDUCTION",
        )

        sell_service = AtomicPaperSellExecution(session)

        trade = sell_service.sell(
            account.id,
            "SELL-LOCKED-001",
            "NSE_TEST",
            Decimal("205"),
        )

        assert trade is not None


def test_failed_sell_preserves_position(database_engine):

    with Session(database_engine) as session:

        account = create_account_with_position(session)

        cash_before = account.cash

        sell_service = AtomicPaperSellExecution(session)

        with pytest.raises(AtomicSellExecutionError):

            sell_service.sell(
                account.id,
                "SELL-INVALID-001",
                "NSE_TEST",
                Decimal("-10"),
            )

        session.refresh(account)

        assert account.cash == cash_before

        position = session.scalar(
            select(PaperPositionRecord).where(
                PaperPositionRecord.account_id == account.id,
                PaperPositionRecord.symbol == "NSE_TEST",
            )
        )

        assert position is not None