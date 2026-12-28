from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.paper_trading.execution_service import PaperExecutionError
from backend.paper_trading.repository import PaperTradingRepository
from backend.paper_trading.risk_execution import RiskAwarePaperExecution


@pytest.fixture
def database_engine():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


def test_buy_uses_database_cash(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        account.cash = Decimal("400")
        session.commit()

        service = RiskAwarePaperExecution(session)

        with pytest.raises(PaperExecutionError) as error:
            service.buy(
                account_id=account.id,
                order_id="STATE-BUY-001",
                symbol="NSE_TEST",
                market_price=Decimal("200"),
                stop_loss=Decimal("195"),
            )

        assert "INSUFFICIENT_RISK_BUDGET_OR_FUNDS" in str(
            error.value
        )

        session.refresh(account)

        assert account.cash == Decimal("400")


def test_second_position_rejected(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        service = RiskAwarePaperExecution(session)

        service.buy(
            account_id=account.id,
            order_id="STATE-BUY-001",
            symbol="NSE_TEST",
            market_price=Decimal("200"),
            stop_loss=Decimal("195"),
        )

        with pytest.raises(PaperExecutionError):
            service.buy(
                account_id=account.id,
                order_id="STATE-BUY-002",
                symbol="NSE_OTHER",
                market_price=Decimal("100"),
                stop_loss=Decimal("95"),
                market_prices={
                    "NSE_TEST": Decimal("200"),
                },
            )


def test_missing_price_blocks_new_buy(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()

        service = RiskAwarePaperExecution(session)

        service.buy(
            account_id=account.id,
            order_id="STATE-BUY-001",
            symbol="NSE_TEST",
            market_price=Decimal("200"),
            stop_loss=Decimal("195"),
        )

        with pytest.raises(ValueError):
            service.buy(
                account_id=account.id,
                order_id="STATE-BUY-002",
                symbol="NSE_OTHER",
                market_price=Decimal("100"),
                stop_loss=Decimal("95"),
                market_prices={},
            )