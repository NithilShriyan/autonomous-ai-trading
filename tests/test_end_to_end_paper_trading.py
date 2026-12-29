from datetime import datetime, timezone
from decimal import Decimal

import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.db.base import Base

from backend.paper_trading import persistence_models
from backend.paper_trading import execution_ledger_models

from backend.paper_trading.repository import PaperTradingRepository
from backend.paper_trading.safety_lock import PaperTradingSafetyLock

from backend.paper_trading.safe_execution import SafePaperExecution

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
)

from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperPositionRecord,
    PaperTradeRecord,
)

from backend.paper_trading.execution_ledger_models import (
    PaperExecutionLedgerRecord,
)


@pytest.fixture
def database_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


def snapshot(price):
    return MarketPriceSnapshot(
        symbol="NSE_TEST",
        price=Decimal(str(price)),
        timestamp=datetime.now(timezone.utc),
    )


def create_account(engine):
    with Session(engine) as session:
        account = PaperTradingRepository(session).create_account()

        assert PaperTradingSafetyLock(session).reconcile_and_unlock(
            account.id,
            market_prices={},
        )

        return account.id


def test_complete_buy_sell_cycle(database_engine):

    account_id = create_account(database_engine)

    # BUY
    with Session(database_engine) as session:
        order = SafePaperExecution(session).buy(
            account_id=account_id,
            order_id="E2E-BUY-001",
            symbol="NSE_TEST",
            market_snapshot=snapshot("200"),
            stop_loss=Decimal("195"),
        )

        assert order.status == "FILLED"

    # SELL
    with Session(database_engine) as session:
        trade = SafePaperExecution(session).sell(
            account_id=account_id,
            order_id="E2E-SELL-001",
            symbol="NSE_TEST",
            market_snapshot=snapshot("205"),
        )

        assert trade.quantity > 0

    # VERIFY DATABASE
    with Session(database_engine) as session:

        account = session.get(
            PaperAccountRecord,
            account_id,
        )

        positions = session.scalars(
            select(PaperPositionRecord).where(
                PaperPositionRecord.account_id == account_id
            )
        ).all()

        trades = session.scalars(
            select(PaperTradeRecord).where(
                PaperTradeRecord.account_id == account_id
            )
        ).all()

        ledger = session.scalars(
            select(PaperExecutionLedgerRecord).where(
                PaperExecutionLedgerRecord.account_id == account_id
            )
        ).all()

        assert account is not None
        assert len(positions) == 0
        assert len(trades) == 1
        assert len(ledger) == 2

        expected_cash = (
            account.initial_capital
            + sum(
                (entry.cash_change for entry in ledger),
                Decimal("0"),
            )
        )

        assert abs(
            account.cash - expected_cash
        ) <= Decimal("0.0001")