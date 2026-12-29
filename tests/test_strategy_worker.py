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

from backend.paper_trading.strategy_worker import (
    StrategyDecision,
    StrategyWorker,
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


def decision(
    account_id,
    order_id,
    action,
    strategy_id="STRATEGY-001",
    price=Decimal("200"),
    stop_loss=Decimal("195"),
    age_seconds=0,
):
    return StrategyDecision(
        strategy_id=strategy_id,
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


def test_strategy_hold(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)

        result = StrategyWorker(session).process(
            decision(
                account.id,
                "STRATEGY-HOLD-001",
                "HOLD",
            )
        )

        assert not result.executed
        assert result.reason == "HOLD_SIGNAL"


def test_strategy_buy(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)
        account_id = account.id

    with Session(database_engine) as session:
        result = StrategyWorker(session).process(
            decision(
                account_id,
                "STRATEGY-BUY-001",
                "BUY",
            )
        )

        assert result.executed


def test_invalid_strategy_action(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)

        result = StrategyWorker(session).process(
            decision(
                account.id,
                "STRATEGY-INVALID-001",
                "SHORT",
            )
        )

        assert not result.executed
        assert result.reason == "INVALID_STRATEGY_ACTION"


def test_missing_strategy_id(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)

        result = StrategyWorker(session).process(
            decision(
                account.id,
                "STRATEGY-NO-ID",
                "BUY",
                strategy_id="",
            )
        )

        assert not result.executed
        assert result.reason == "STRATEGY_ID_REQUIRED"


def test_stale_strategy_signal(database_engine):
    with Session(database_engine) as session:
        account = create_account(session)
        account_id = account.id

    with Session(database_engine) as session:
        result = StrategyWorker(session).process(
            decision(
                account_id,
                "STRATEGY-STALE-001",
                "BUY",
                age_seconds=120,
            )
        )

        assert not result.executed
        assert "MARKET_DATA_STALE" in result.reason