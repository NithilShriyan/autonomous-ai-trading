from datetime import datetime, timezone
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


# ---------------------------------------------------------
# DATABASE FIXTURE
# ---------------------------------------------------------

@pytest.fixture
def database_engine():

    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    yield engine

    engine.dispose()


# ---------------------------------------------------------
# HELPER: CREATE ACCOUNT
# ---------------------------------------------------------

def create_account(session):

    repository = PaperTradingRepository(session)

    account = repository.create_account()

    lock = PaperTradingSafetyLock(session)

    assert lock.reconcile_and_unlock(
        account.id,
        market_prices={},
    )

    return account


# ---------------------------------------------------------
# HELPER: FRESH MARKET SNAPSHOT
# ---------------------------------------------------------

def fresh_snapshot(
    symbol="NSE_TEST",
    price=Decimal("200"),
):

    return MarketPriceSnapshot(
        symbol=symbol,
        price=price,
        timestamp=datetime.now(timezone.utc),
    )


# ---------------------------------------------------------
# TEST 1: SUCCESSFUL SAFE BUY
# ---------------------------------------------------------

def test_safe_buy_success(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)

        account_id = account.id

    with Session(database_engine) as session:

        service = SafePaperExecution(session)

        order = service.buy(
            account_id=account_id,
            order_id="SAFE-BUY-001",
            symbol="NSE_TEST",
            market_snapshot=fresh_snapshot(),
            stop_loss=Decimal("195"),
        )

        assert order is not None

        assert order.status == "FILLED"


# ---------------------------------------------------------
# TEST 2: DUPLICATE SAFE BUY REJECTED
# ---------------------------------------------------------

def test_duplicate_safe_buy_rejected(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)

        account_id = account.id

    with Session(database_engine) as session:

        service = SafePaperExecution(session)

        service.buy(
            account_id=account_id,
            order_id="SAFE-DUPLICATE-001",
            symbol="NSE_TEST",
            market_snapshot=fresh_snapshot(),
            stop_loss=Decimal("195"),
        )

    with Session(database_engine) as session:

        service = SafePaperExecution(session)

        with pytest.raises(Exception):

            service.buy(
                account_id=account_id,
                order_id="SAFE-DUPLICATE-001",
                symbol="NSE_TEST",
                market_snapshot=fresh_snapshot(),
                stop_loss=Decimal("195"),
                market_prices={
                    "NSE_TEST": Decimal("200"),
                },
            )

        orders = session.scalars(
            select(PaperOrderRecord).where(
                PaperOrderRecord.client_order_id
                == "SAFE-DUPLICATE-001"
            )
        ).all()

        assert len(orders) == 1


# ---------------------------------------------------------
# TEST 3: SUCCESSFUL SAFE SELL
# ---------------------------------------------------------

def test_safe_sell_success(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)

        account_id = account.id

    with Session(database_engine) as session:

        service = SafePaperExecution(session)

        service.buy(
            account_id=account_id,
            order_id="SAFE-BUY-FOR-SELL",
            symbol="NSE_TEST",
            market_snapshot=fresh_snapshot(),
            stop_loss=Decimal("195"),
        )

    with Session(database_engine) as session:

        service = SafePaperExecution(session)

        trade = service.sell(
            account_id=account_id,
            order_id="SAFE-SELL-001",
            symbol="NSE_TEST",
            market_snapshot=fresh_snapshot(
                price=Decimal("205"),
            ),
        )

        assert trade is not None

        assert trade.quantity > 0


# ---------------------------------------------------------
# TEST 4: RECONCILIATION FAILURE BLOCKS BUY
# ---------------------------------------------------------

def test_reconciliation_failure_blocks_buy(database_engine):

    with Session(database_engine) as session:

        account = create_account(session)

        # Deliberately corrupt cash balance.
        account.cash += Decimal("100")

        session.commit()

        account_id = account.id

    with Session(database_engine) as session:

        service = SafePaperExecution(session)

        with pytest.raises(
            SafeExecutionError,
            match="LEDGER_RECONCILIATION_FAILED",
        ):

            service.buy(
                account_id=account_id,
                order_id="SAFE-RECON-001",
                symbol="NSE_TEST",
                market_snapshot=fresh_snapshot(),
                stop_loss=Decimal("195"),
            )