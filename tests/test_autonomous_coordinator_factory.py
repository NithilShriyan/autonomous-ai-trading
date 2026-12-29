import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db import models

from backend.trading_worker.autonomous_coordinator_factory import (
    build_autonomous_coordinator,
)


@pytest.fixture
def database_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


def test_factory_builds_coordinator(database_engine):

    coordinator = build_autonomous_coordinator(
        session_factory=lambda: Session(database_engine),
        regime_provider=lambda: "TRENDING",
    )

    assert coordinator is not None
    assert coordinator.pipeline is not None