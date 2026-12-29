from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.db.base import Base

from backend.paper_trading import persistence_models
from backend.paper_trading import execution_ledger_models

from backend.paper_trading.repository import (
    PaperTradingRepository,
)

from backend.paper_trading.safety_lock import (
    PaperTradingSafetyLock,
)

from backend.paper_trading.safe_execution import (
    SafePaperExecution,
    SafeExecutionError,
)

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
)

from backend.paper_trading.persistence_models import (
    PaperOrderRecord,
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


def snapshot(
    symbol="NSE_TEST",
    price=Decimal("200"),
    age_seconds=0,
):

    return MarketPriceSnapshot(
        symbol=symbol,
        price=price,
        timestamp=(
            datetime.now(timezone.utc)
            - timedelta(seconds=age_seconds)
        ),
    )


def test_fresh_snapshot_allows_buy(database_engine):

    with Session(database_engine) as session:
        account = create_account(session)
        account_id = account.id

    with Session(database_engine) as session:

        order = SafePaperExecution(session).buy(
            account_id=account_id,
            order_id="FRESH-BUY-001",
            symbol="NSE_TEST",
            market_snapshot=snapshot(),
            stop_loss=Decimal("195"),
        )

        assert order.status == "FILLED"


def test_stale_snapshot_blocks_buy(database_engine):

    with Session(database_engine) as session:
        account = create_account(session)
        account_id = account.id

    with Session(database_engine) as session:

        with pytest.raises(
            SafeExecutionError,
            match="MARKET_DATA_STALE",
        ):
            SafePaperExecution(session).buy(
                account_id=account_id,
                order_id="STALE-BUY-001",
                symbol="NSE_TEST",
                market_snapshot=snapshot(
                    age_seconds=120
                ),
                stop_loss=Decimal("195"),
            )

        orders = session.scalars(
            select(PaperOrderRecord).where(
                PaperOrderRecord.account_id == account_id
            )
        ).all()

        assert len(orders) == 0


def test_symbol_mismatch_blocks_buy(database_engine):

    with Session(database_engine) as session:
        account = create_account(session)
        account_id = account.id

    with Session(database_engine) as session:

        with pytest.raises(
            SafeExecutionError,
            match="MARKET_SYMBOL_MISMATCH",
        ):
            SafePaperExecution(session).buy(
                account_id=account_id,
                order_id="MISMATCH-BUY-001",
                symbol="NSE_TEST",
                market_snapshot=snapshot(
                    symbol="OTHER_SYMBOL"
                ),
                stop_loss=Decimal("195"),
            )


def test_fresh_snapshot_allows_sell(database_engine):

    with Session(database_engine) as session:
        account = create_account(session)
        account_id = account.id

    with Session(database_engine) as session:

        SafePaperExecution(session).buy(
            account_id=account_id,
            order_id="BUY-FOR-SELL",
            symbol="NSE_TEST",
            market_snapshot=snapshot(),
            stop_loss=Decimal("195"),
        )

    with Session(database_engine) as session:

        trade = SafePaperExecution(session).sell(
            account_id=account_id,
            order_id="FRESH-SELL-001",
            symbol="NSE_TEST",
            market_snapshot=snapshot(
                price=Decimal("205")
            ),
        )

        assert trade.quantity > 0


def test_stale_snapshot_blocks_sell(database_engine):

    with Session(database_engine) as session:
        account = create_account(session)
        account_id = account.id

    with Session(database_engine) as session:

        SafePaperExecution(session).buy(
            account_id=account_id,
            order_id="BUY-BEFORE-STALE-SELL",
            symbol="NSE_TEST",
            market_snapshot=snapshot(),
            stop_loss=Decimal("195"),
        )

    with Session(database_engine) as session:

        with pytest.raises(
            SafeExecutionError,
            match="MARKET_DATA_STALE",
        ):
            SafePaperExecution(session).sell(
                account_id=account_id,
                order_id="STALE-SELL-001",
                symbol="NSE_TEST",
                market_snapshot=snapshot(
                    price=Decimal("205"),
                    age_seconds=120,
                ),
            )