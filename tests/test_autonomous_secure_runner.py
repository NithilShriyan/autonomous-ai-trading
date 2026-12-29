from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db import models

from backend.trading_worker import instrument_binding_models

from backend.trading_worker.autonomous_secure_runner import (
    AutonomousSecureRunner,
)


class FakeSecureCycle:
    def run_once(self, **kwargs):
        raise AssertionError(
            "Secure execution must not run without candidates."
        )


def test_no_candidates_no_execution():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    try:
        runner = AutonomousSecureRunner(
            session_factory=lambda: Session(engine),
            secure_cycle=FakeSecureCycle(),
        )

        result = runner.run_once(account_id=1)

        assert not result.executed
        assert result.reason == "NO_RESEARCH_APPROVED_CANDIDATES"

    finally:
        engine.dispose()