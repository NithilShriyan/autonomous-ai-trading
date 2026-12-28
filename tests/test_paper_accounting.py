from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.paper_trading.execution_service import PaperExecutionService
from backend.paper_trading.persistence_models import PaperTradeRecord
from backend.paper_trading.repository import PaperTradingRepository


def test_round_trip_accounting():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        repo = PaperTradingRepository(session)
        account = repo.create_account(Decimal("5000"))

        service = PaperExecutionService(session)

        service.execute_buy(
            account.id,
            "BUY-ACCOUNTING-001",
            "NSE_TEST",
            5,
            Decimal("200"),
        )

        service.execute_sell(
            account.id,
            "SELL-ACCOUNTING-001",
            "NSE_TEST",
            Decimal("210"),
        )

        trade = session.scalar(select(PaperTradeRecord))

        assert trade is not None

        assert trade.net_pnl == pytest.approx(
            trade.gross_pnl
            - trade.entry_cost
            - trade.exit_cost
        )

        session.refresh(account)

        assert account.cash == pytest.approx(
            Decimal("5000") + trade.net_pnl
        )

    engine.dispose()