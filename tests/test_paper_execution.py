from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.paper_trading.execution_service import (
    PaperExecutionError,
    PaperExecutionService,
)
from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperOrderRecord,
    PaperPositionRecord,
)
from backend.paper_trading.repository import PaperTradingRepository


@pytest.fixture
def database_engine():
    engine = create_engine("sqlite+pysqlite:///:memory:")

    Base.metadata.create_all(engine)

    yield engine

    engine.dispose()


def create_account(session):
    repo = PaperTradingRepository(session)
    return repo.create_account(Decimal("5000"))


def test_buy_updates_cash_and_position(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)

        service = PaperExecutionService(session)

        order = service.execute_buy(
            account.id,
            "BUY-001",
            "NSE_TEST",
            5,
            Decimal("200"),
        )

        session.refresh(account)

        assert order.status == "FILLED"
        assert account.cash < Decimal("5000")

        position = session.scalar(
            select(PaperPositionRecord).where(
                PaperPositionRecord.account_id == account.id
            )
        )

        assert position is not None
        assert position.quantity == 5


def test_duplicate_order_rejected(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)
        service = PaperExecutionService(session)

        service.execute_buy(
            account.id,
            "BUY-001",
            "NSE_TEST",
            5,
            Decimal("200"),
        )

        with pytest.raises(PaperExecutionError):
            service.execute_buy(
                account.id,
                "BUY-001",
                "NSE_TEST",
                5,
                Decimal("200"),
            )


def test_insufficient_cash_rolls_back(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)
        service = PaperExecutionService(session)

        with pytest.raises(PaperExecutionError):
            service.execute_buy(
                account.id,
                "BUY-002",
                "NSE_TEST",
                100,
                Decimal("200"),
            )

        session.refresh(account)

        assert account.cash == Decimal("5000")

        orders = session.scalars(
            select(PaperOrderRecord)
        ).all()

        assert len(orders) == 0


def test_sell_closes_position(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)
        service = PaperExecutionService(session)

        service.execute_buy(
            account.id,
            "BUY-001",
            "NSE_TEST",
            5,
            Decimal("200"),
        )

        order = service.execute_sell(
            account.id,
            "SELL-001",
            "NSE_TEST",
            Decimal("210"),
        )

        assert order.status == "FILLED"

        positions = session.scalars(
            select(PaperPositionRecord)
        ).all()

        assert len(positions) == 0


def test_emergency_stop_blocks_buy(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)

        repo = PaperTradingRepository(session)
        repo.set_emergency_stop(account.id, True)

        service = PaperExecutionService(session)

        with pytest.raises(PaperExecutionError):
            service.execute_buy(
                account.id,
                "BUY-003",
                "NSE_TEST",
                5,
                Decimal("200"),
            )