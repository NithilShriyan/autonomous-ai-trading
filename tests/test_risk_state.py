from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.paper_trading.persistence_models import (
    PaperPositionRecord,
)
from backend.paper_trading.repository import PaperTradingRepository
from backend.risk_management.state_repository import RiskStateRepository


@pytest.fixture
def database_engine():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


def test_empty_account_state(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        state = RiskStateRepository(session).get_state(
            account.id,
            market_prices={},
        )

        assert state.available_cash == Decimal("5000")
        assert state.account_equity == Decimal("5000")
        assert state.open_positions == 0
        assert state.current_exposure == Decimal("0")


def test_position_exposure(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        account.cash = Decimal("4000")

        session.add(
            PaperPositionRecord(
                account_id=account.id,
                symbol="NSE_TEST",
                quantity=5,
                entry_price=Decimal("200"),
            )
        )

        session.commit()

        state = RiskStateRepository(session).get_state(
            account.id,
            market_prices={
                "NSE_TEST": Decimal("210"),
            },
        )

        assert state.current_exposure == Decimal("1050")
        assert state.account_equity == Decimal("5050")
        assert state.open_positions == 1


def test_missing_market_price_rejected(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        session.add(
            PaperPositionRecord(
                account_id=account.id,
                symbol="NSE_TEST",
                quantity=5,
                entry_price=Decimal("200"),
            )
        )

        session.commit()

        with pytest.raises(ValueError):
            RiskStateRepository(session).get_state(
                account.id,
                market_prices={},
            )


def test_invalid_market_price_rejected(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        session.add(
            PaperPositionRecord(
                account_id=account.id,
                symbol="NSE_TEST",
                quantity=5,
                entry_price=Decimal("200"),
            )
        )

        session.commit()

        with pytest.raises(ValueError):
            RiskStateRepository(session).get_state(
                account.id,
                market_prices={
                    "NSE_TEST": Decimal("-10"),
                },
            )