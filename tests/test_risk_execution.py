from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.paper_trading.repository import PaperTradingRepository
from backend.paper_trading.risk_execution import RiskAwarePaperExecution
from backend.paper_trading.execution_service import PaperExecutionError


@pytest.fixture
def database_engine():
    engine = create_engine("sqlite+pysqlite:///:memory:")

    Base.metadata.create_all(engine)

    yield engine

    engine.dispose()


def test_risk_approved_buy(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        service = RiskAwarePaperExecution(session)

        order = service.buy(
            account_id=account.id,
            order_id="RISK-BUY-001",
            symbol="NSE_TEST",
            market_price=Decimal("200"),
            stop_loss=Decimal("195"),
        )

        assert order.status == "FILLED"
        assert order.quantity == 5


def test_invalid_stop_rejected(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        service = RiskAwarePaperExecution(session)

        with pytest.raises(PaperExecutionError):
            service.buy(
                account_id=account.id,
                order_id="RISK-BUY-002",
                symbol="NSE_TEST",
                market_price=Decimal("200"),
                stop_loss=Decimal("205"),
            )


def test_emergency_stop_rejected(database_engine):
    with Session(database_engine) as session:
        repo = PaperTradingRepository(session)
        account = repo.create_account()

        repo.set_emergency_stop(account.id, True)

        service = RiskAwarePaperExecution(session)

        with pytest.raises(PaperExecutionError):
            service.buy(
                account_id=account.id,
                order_id="RISK-BUY-003",
                symbol="NSE_TEST",
                market_price=Decimal("200"),
                stop_loss=Decimal("195"),
            )