from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db import models

from backend.paper_trading import persistence_models
from backend.paper_trading import execution_ledger_models

from backend.paper_trading.repository import PaperTradingRepository
from backend.paper_trading.safety_lock import PaperTradingSafetyLock
from backend.paper_trading.safe_execution import SafePaperExecution

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
)

from backend.paper_trading.persistence_models import (
    PaperOrderRecord,
    PaperPositionRecord,
)


@pytest.fixture
def database_engine():
    with TemporaryDirectory() as directory:
        database_path = Path(directory) / "concurrency.db"

        engine = create_engine(
            f"sqlite+pysqlite:///{database_path.as_posix()}",
            connect_args={
                "check_same_thread": False,
                "timeout": 10,
            },
        )

        Base.metadata.create_all(engine)

        yield engine

        engine.dispose()


def snapshot():
    return MarketPriceSnapshot(
        symbol="NSE_TEST",
        price=Decimal("200"),
        timestamp=datetime.now(timezone.utc),
    )


def test_simultaneous_buy_only_one_succeeds(database_engine):
    with Session(database_engine) as session:
        account = PaperTradingRepository(session).create_account()
        account_id = account.id

        assert PaperTradingSafetyLock(
            session
        ).reconcile_and_unlock(
            account_id,
            market_prices={},
        )

    barrier = Barrier(2)

    def attempt_buy(order_id):
        barrier.wait()

        try:
            with Session(database_engine) as session:
                SafePaperExecution(session).buy(
                    account_id=account_id,
                    order_id=order_id,
                    symbol="NSE_TEST",
                    market_snapshot=snapshot(),
                    stop_loss=Decimal("195"),
                )

            return True

        except Exception:
            return False

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                attempt_buy,
                ["CONCURRENT-001", "CONCURRENT-002"],
            )
        )

    assert sum(results) == 1

    with Session(database_engine) as session:
        orders = session.scalars(
            select(PaperOrderRecord).where(
                PaperOrderRecord.account_id == account_id
            )
        ).all()

        positions = session.scalars(
            select(PaperPositionRecord).where(
                PaperPositionRecord.account_id == account_id
            )
        ).all()

        assert len(orders) == 1
        assert len(positions) == 1