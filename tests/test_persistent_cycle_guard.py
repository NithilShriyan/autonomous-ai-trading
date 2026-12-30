from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
)
from backend.trading_worker.cycle_state_models import (
    TradingCycleStateRecord,
)
from backend.trading_worker.persistent_cycle_guard import (
    CycleAlreadyRunning,
    PersistentCycleGuard,
)


@pytest.fixture
def database_engine():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "cycle.db"
        engine = create_engine(
            f"sqlite+pysqlite:///{path.as_posix()}",
            connect_args={
                "check_same_thread": False,
                "timeout": 1,
            },
        )
        Base.metadata.create_all(bind=engine)
        try:
            yield engine
        finally:
            engine.dispose()


def test_guard_runs_cycle_without_holding_write_transaction(database_engine):
    guard = PersistentCycleGuard(
        session_factory=lambda: Session(database_engine)
    )

    def cycle():
        with Session(database_engine) as session:
            account = PaperAccountRecord(
                initial_capital=5000,
                cash=5000,
                emergency_stopped=False,
            )
            session.add(account)
            session.commit()
        return "COMPLETED"

    assert guard.run_once(cycle) == "COMPLETED"
    assert guard.status().running is False
    assert guard.status().status == "COMPLETED"


def test_guard_rejects_overlapping_cycle(database_engine):
    guard = PersistentCycleGuard(
        session_factory=lambda: Session(database_engine)
    )

    def overlapping_cycle():
        with pytest.raises(CycleAlreadyRunning):
            guard.run_once(lambda: "SHOULD_NOT_RUN")
        return "OUTER_COMPLETED"

    assert guard.run_once(overlapping_cycle) == "OUTER_COMPLETED"
    assert guard.status().status == "COMPLETED"


def test_guard_reclaims_expired_lease(database_engine):
    now = datetime.now(timezone.utc)
    with Session(database_engine) as session:
        session.add(
            TradingCycleStateRecord(
                id=1,
                owner_token="stale-owner",
                lease_until=now - timedelta(seconds=1),
                status="RUNNING",
                started_at=now - timedelta(minutes=5),
            )
        )
        session.commit()

    guard = PersistentCycleGuard(
        session_factory=lambda: Session(database_engine),
        clock=lambda: now,
    )

    assert guard.run_once(lambda: "RECOVERED") == "RECOVERED"
    assert guard.status().running is False
    assert guard.status().status == "COMPLETED"


def test_guard_records_cycle_failure_without_exposing_exception_text(
    database_engine,
):
    guard = PersistentCycleGuard(
        session_factory=lambda: Session(database_engine)
    )

    class BrokerError(Exception):
        pass

    with pytest.raises(BrokerError):
        guard.run_once(
            lambda: (_ for _ in ()).throw(
                BrokerError("sensitive provider response")
            )
        )

    status = guard.status()
    assert status.status == "FAILED"
    assert status.last_error == "BrokerError"
