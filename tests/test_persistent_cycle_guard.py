from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.trading_worker.persistent_cycle_guard import (
    PersistentCycleGuard,
)


def test_guard_executes_cycle():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "cycle.db"

        engine = create_engine(
            f"sqlite+pysqlite:///{path.as_posix()}",
            connect_args={
                "check_same_thread": False,
                "timeout": 1,
            },
        )

        try:
            guard = PersistentCycleGuard(
                session_factory=lambda: Session(engine)
            )

            result = guard.run_once(
                lambda: "COMPLETED"
            )

            assert result == "COMPLETED"

        finally:
            engine.dispose()