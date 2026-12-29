from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base

from backend.paper_trading import persistence_models
from backend.paper_trading import execution_ledger_models

from backend.paper_trading.repository import PaperTradingRepository
from backend.paper_trading.safety_lock import PaperTradingSafetyLock

from backend.paper_trading.autonomous_execution import (
    AutonomousPaperExecution,
    AutonomousTradeSignal,
    TradingAction,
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


def signal(
    account_id,
    order_id,
    action,
    price=Decimal("200"),
    stop_loss=Decimal("195"),
    age_seconds=0,
):

    return AutonomousTradeSignal(
        account_id=account_id,
        order_id=order_id,
        symbol="NSE_TEST",
        action=action,
        price=price,
        timestamp=(
            datetime.now(timezone.utc)
            - timedelta(seconds=age_seconds)
        ),
        stop_loss=stop_loss,
    )


def test_hold_does_not_execute(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)

        result = AutonomousPaperExecution(session).execute(
            signal(
                account.id,
                "AUTO-HOLD-001",
                TradingAction.HOLD,
            )
        )

        assert not result.executed
        assert result.reason == "HOLD_SIGNAL"


def test_autonomous_buy_success(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)
        account_id = account.id

    with Session(database_engine) as session:

        result = AutonomousPaperExecution(session).execute(
            signal(
                account_id,
                "AUTO-BUY-001",
                TradingAction.BUY,
            )
        )

        assert result.executed


def test_autonomous_sell_success(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)
        account_id = account.id

    with Session(database_engine) as session:

        service = AutonomousPaperExecution(session)

        buy_result = service.execute(
            signal(
                account_id,
                "AUTO-BUY-FOR-SELL",
                TradingAction.BUY,
            )
        )

        assert buy_result.executed

    with Session(database_engine) as session:

        sell_result = AutonomousPaperExecution(session).execute(
            signal(
                account_id,
                "AUTO-SELL-001",
                TradingAction.SELL,
                price=Decimal("205"),
            )
        )

        assert sell_result.executed


def test_stale_signal_rejected(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)
        account_id = account.id

    with Session(database_engine) as session:

        result = AutonomousPaperExecution(session).execute(
            signal(
                account_id,
                "AUTO-STALE-001",
                TradingAction.BUY,
                age_seconds=120,
            )
        )

        assert not result.executed
        assert "MARKET_DATA_STALE" in result.reason


def test_missing_stop_loss_rejected(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)
        account_id = account.id

    with Session(database_engine) as session:

        result = AutonomousPaperExecution(session).execute(
            signal(
                account_id,
                "AUTO-NO-STOP",
                TradingAction.BUY,
                stop_loss=None,
            )
        )

        assert not result.executed
        assert result.reason == "STOP_LOSS_REQUIRED"