import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db import models

from backend.trading_worker.persisted_research_validation import (
    PersistedResearchValidator,
)


@pytest.fixture
def database_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


def test_invalid_strategy_reference(database_engine):
    with Session(database_engine) as session:
        result = PersistedResearchValidator(session).validate(
            strategy_id=0,
            strategy_version=1,
        )

        assert not result.approved
        assert result.reason == "INVALID_STRATEGY_REFERENCE"


def test_missing_strategy_version(database_engine):
    with Session(database_engine) as session:
        result = PersistedResearchValidator(session).validate(
            strategy_id=9999,
            strategy_version=1,
        )

        assert not result.approved
        assert result.reason == "STRATEGY_VERSION_NOT_FOUND"