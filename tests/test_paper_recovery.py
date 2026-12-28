from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.paper_trading.persistence_models import (
    PaperPositionRecord,
)
from backend.paper_trading.repository import PaperTradingRepository
from backend.paper_trading.recovery import PaperAccountRecovery


@pytest.fixture
def database_engine():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


def test_empty_account_recovery(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        report = PaperAccountRecovery(session).recover(
            account.id,
            market_prices={},
        )

        assert report.valid
        assert report.cash == Decimal("5000")
        assert report.equity == Decimal("5000")


def test_position_recovery(database_engine):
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

        report = PaperAccountRecovery(session).recover(
            account.id,
            market_prices={
                "NSE_TEST": Decimal("210"),
            },
        )

        assert report.valid
        assert report.open_positions == 1
        assert report.equity == Decimal("5050")


def test_missing_price_detected(database_engine):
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

        report = PaperAccountRecovery(session).recover(
            account.id,
            market_prices={},
        )

        assert not report.valid
        assert any(
            "MISSING_OR_INVALID_PRICE" in issue
            for issue in report.issues
        )


def test_negative_cash_detected(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        account.cash = Decimal("-100")
        session.commit()

        report = PaperAccountRecovery(session).recover(
            account.id,
            market_prices={},
        )

        assert not report.valid
        assert "NEGATIVE_CASH_BALANCE" in report.issues


def test_missing_account_rejected(database_engine):
    with Session(database_engine) as session:
        with pytest.raises(ValueError):
            PaperAccountRecovery(session).recover(
                account_id=999,
                market_prices={},
            )