from datetime import datetime, timezone
from decimal import Decimal

import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base

from backend.paper_trading import persistence_models
from backend.paper_trading import execution_ledger_models

from backend.paper_trading.repository import PaperTradingRepository
from backend.paper_trading.safety_lock import PaperTradingSafetyLock

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
)

from backend.trading_worker.validated_strategy_execution import (
    ValidatedStrategyExecution,
)


@pytest.fixture
def database_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


def create_account(engine):
    with Session(engine) as session:
        account = PaperTradingRepository(session).create_account()

        assert PaperTradingSafetyLock(session).reconcile_and_unlock(
            account.id,
            market_prices={},
        )

        return account.id


def snapshot():
    return MarketPriceSnapshot(
        symbol="NSE_TEST",
        price=Decimal("200"),
        timestamp=datetime.now(timezone.utc),
    )


def test_no_candidates_no_trade(database_engine):
    account_id = create_account(database_engine)

    service = ValidatedStrategyExecution(
        session_factory=lambda: Session(database_engine)
    )

    result = service.execute(
        account_id=account_id,
        candidates=[],
        current_regime="TRENDING",
        symbol="NSE_TEST",
        market_snapshot=snapshot(),
        stop_loss=Decimal("195"),
    )

    assert not result.executed


def test_missing_account_rejected(database_engine):
    service = ValidatedStrategyExecution(
        session_factory=lambda: Session(database_engine)
    )

    result = service.execute(
        account_id=9999,
        candidates=[],
        current_regime="TRENDING",
        symbol="NSE_TEST",
        market_snapshot=snapshot(),
        stop_loss=Decimal("195"),
    )

    assert not result.executed
    assert result.reason == "ACCOUNT_NOT_FOUND"


def test_symbol_mismatch_rejected(database_engine):
    account_id = create_account(database_engine)

    service = ValidatedStrategyExecution(
        session_factory=lambda: Session(database_engine)
    )

    wrong_snapshot = MarketPriceSnapshot(
        symbol="OTHER_SYMBOL",
        price=Decimal("200"),
        timestamp=datetime.now(timezone.utc),
    )

    result = service.execute(
        account_id=account_id,
        candidates=[],
        current_regime="TRENDING",
        symbol="NSE_TEST",
        market_snapshot=wrong_snapshot,
        stop_loss=Decimal("195"),
    )

    assert not result.executed
    assert result.reason == "MARKET_SYMBOL_MISMATCH"