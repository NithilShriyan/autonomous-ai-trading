from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.db.base import Base

from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperTradeRecord,
    PaperOrderRecord,
)

from backend.paper_trading.repository import PaperTradingRepository

from backend.paper_trading.atomic_execution import (
    AtomicPaperExecution,
    AtomicExecutionError,
)

from backend.paper_trading.safety_lock import (
    PaperTradingSafetyLock,
)


@pytest.fixture
def database_engine():

    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    yield engine

    engine.dispose()


def create_unlocked_account(session):

    repository = PaperTradingRepository(session)

    account = repository.create_account()

    lock = PaperTradingSafetyLock(session)

    assert lock.reconcile_and_unlock(
        account.id,
        market_prices={},
    )

    return account


def add_closed_trade(
    session,
    account_id,
    pnl,
    closed_at=None,
):

    trade = PaperTradeRecord(
        account_id=account_id,
        symbol="NSE_TEST",
        quantity=1,
        entry_price=Decimal("200"),
        exit_price=Decimal("200") + pnl,
        entry_cost=Decimal("0"),
        exit_cost=Decimal("0"),
        gross_pnl=pnl,
        net_pnl=pnl,
        closed_at=closed_at or datetime.now(timezone.utc),
    )

    session.add(trade)
    session.commit()

    return trade


def test_daily_pnl_starts_at_zero(database_engine):

    with Session(database_engine) as session:

        account = create_unlocked_account(session)

        service = AtomicPaperExecution(session)

        assert service.get_daily_realized_pnl(
            account.id
        ) == Decimal("0")


def test_daily_pnl_includes_closed_losses(database_engine):

    with Session(database_engine) as session:

        account = create_unlocked_account(session)

        add_closed_trade(
            session,
            account.id,
            Decimal("-40"),
        )

        add_closed_trade(
            session,
            account.id,
            Decimal("-30"),
        )

        service = AtomicPaperExecution(session)

        assert service.get_daily_realized_pnl(
            account.id
        ) == Decimal("-70")


def test_daily_pnl_includes_profits(database_engine):

    with Session(database_engine) as session:

        account = create_unlocked_account(session)

        add_closed_trade(
            session,
            account.id,
            Decimal("-40"),
        )

        add_closed_trade(
            session,
            account.id,
            Decimal("15"),
        )

        service = AtomicPaperExecution(session)

        assert service.get_daily_realized_pnl(
            account.id
        ) == Decimal("-25")


def test_previous_day_trades_are_excluded(database_engine):

    with Session(database_engine) as session:

        account = create_unlocked_account(session)

        india_tz = ZoneInfo("Asia/Kolkata")

        previous_day = (
            datetime.now(india_tz).date()
            - timedelta(days=1)
        )

        previous_day_ist = datetime.combine(
            previous_day,
            datetime.min.time(),
            tzinfo=india_tz,
        )

        previous_day_utc = previous_day_ist.astimezone(
            timezone.utc
        )

        add_closed_trade(
            session,
            account.id,
            Decimal("-80"),
            previous_day_utc,
        )

        service = AtomicPaperExecution(session)

        assert service.get_daily_realized_pnl(
            account.id
        ) == Decimal("0")


def test_daily_loss_limit_blocks_buy(database_engine):

    with Session(database_engine) as session:

        account = create_unlocked_account(session)

        add_closed_trade(
            session,
            account.id,
            Decimal("-100"),
        )

        service = AtomicPaperExecution(session)

        with pytest.raises(
            AtomicExecutionError,
            match="DAILY_LOSS_LIMIT_REACHED",
        ):
            service.buy(
                account.id,
                "DAILY-LOSS-001",
                "NSE_TEST",
                Decimal("200"),
                Decimal("195"),
            )

        orders = session.scalars(
            select(PaperOrderRecord).where(
                PaperOrderRecord.account_id == account.id
            )
        ).all()

        assert len(orders) == 0


def test_daily_pnl_survives_new_session(database_engine):

    with Session(database_engine) as session:

        account = create_unlocked_account(session)

        account_id = account.id

        add_closed_trade(
            session,
            account_id,
            Decimal("-65"),
        )

    with Session(database_engine) as session:

        service = AtomicPaperExecution(session)

        assert service.get_daily_realized_pnl(
            account_id
        ) == Decimal("-65")