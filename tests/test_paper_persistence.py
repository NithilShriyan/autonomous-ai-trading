from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
)
from backend.paper_trading.repository import PaperTradingRepository


@pytest.fixture
def database_engine():
    """Create a temporary in-memory SQLite database."""

    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    yield engine

    engine.dispose()


def test_account_creation(database_engine):
    """Verify that a paper account can be created."""

    with Session(database_engine) as session:
        repo = PaperTradingRepository(session)

        account = repo.create_account(
            Decimal("5000")
        )

        assert account.id is not None
        assert account.initial_capital == Decimal("5000")
        assert account.cash == Decimal("5000")


def test_account_persists_between_sessions(database_engine):
    """Verify account information survives a new DB session."""

    with Session(database_engine) as session:
        repo = PaperTradingRepository(session)

        account = repo.create_account()
        account_id = account.id

    with Session(database_engine) as session:
        repo = PaperTradingRepository(session)

        restored = repo.get_account(account_id)

        assert restored is not None
        assert restored.cash == Decimal("5000")


def test_emergency_stop_persists(database_engine):
    """Verify emergency-stop status is stored in SQLite."""

    with Session(database_engine) as session:
        repo = PaperTradingRepository(session)

        account = repo.create_account()
        account_id = account.id

        repo.set_emergency_stop(
            account_id,
            True,
        )

    with Session(database_engine) as session:
        repo = PaperTradingRepository(session)

        restored = repo.get_account(account_id)

        assert restored is not None
        assert restored.emergency_stopped is True


def test_order_creation(database_engine):
    """Verify that a paper order can be saved."""

    with Session(database_engine) as session:
        repo = PaperTradingRepository(session)

        account = repo.create_account()

        order = repo.create_order(
            account_id=account.id,
            client_order_id="ORDER-001",
            symbol="NSE_TEST",
            side="BUY",
            quantity=5,
        )

        assert order.id is not None
        assert order.status == "PENDING"
        assert order.quantity == 5


def test_duplicate_order_rejected(database_engine):
    """Verify that duplicate order IDs are rejected."""

    with Session(database_engine) as session:
        repo = PaperTradingRepository(session)

        account = repo.create_account()

        repo.create_order(
            account_id=account.id,
            client_order_id="ORDER-001",
            symbol="NSE_TEST",
            side="BUY",
            quantity=5,
        )

        with pytest.raises(ValueError):
            repo.create_order(
                account_id=account.id,
                client_order_id="ORDER-001",
                symbol="NSE_TEST",
                side="BUY",
                quantity=5,
            )


def test_emergency_stop_blocks_order(database_engine):
    """Verify that emergency stop blocks new orders."""

    with Session(database_engine) as session:
        repo = PaperTradingRepository(session)

        account = repo.create_account()

        repo.set_emergency_stop(
            account.id,
            True,
        )

        with pytest.raises(ValueError):
            repo.create_order(
                account_id=account.id,
                client_order_id="ORDER-002",
                symbol="NSE_TEST",
                side="BUY",
                quantity=5,
            )