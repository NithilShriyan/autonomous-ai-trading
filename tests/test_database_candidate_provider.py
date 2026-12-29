import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db import models

from backend.trading_worker.database_candidate_provider import (
    DatabaseCandidateProvider,
)


@pytest.fixture
def database_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


def test_empty_database_returns_no_candidates(database_engine):

    provider = DatabaseCandidateProvider(
        session_factory=lambda: Session(database_engine)
    )

    assert provider() == []
    