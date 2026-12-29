from decimal import Decimal

import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db import models

from backend.strategy_selection.models import StrategyCandidate

from backend.trading_worker.candidate_pipeline import (
    AutonomousCandidatePipeline,
)


@pytest.fixture
def database_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


def candidate():
    return StrategyCandidate(
        strategy_id=1,
        strategy_name="NSE_TEST",
        strategy_version=1,
        validation_status="PAPER_APPROVED",
        research_score=0.85,
        compatible_regimes=["TRENDING"],
        entry_price=Decimal("200"),
        stop_loss=Decimal("195"),
    )


def test_missing_database_validation_blocks_candidates():
    pipeline = AutonomousCandidatePipeline(
        candidate_provider=lambda: [candidate()],
        regime_provider=lambda: "TRENDING",
    )

    result = pipeline.run()

    assert result.generated_count == 1
    assert result.approved_count == 0


def test_missing_research_blocks_candidates(database_engine):
    pipeline = AutonomousCandidatePipeline(
        candidate_provider=lambda: [candidate()],
        regime_provider=lambda: "TRENDING",
        session_factory=lambda: Session(database_engine),
    )

    result = pipeline.run()

    assert result.generated_count == 1
    assert result.approved_count == 0
    assert result.candidates == []


def test_empty_candidates(database_engine):
    pipeline = AutonomousCandidatePipeline(
        candidate_provider=lambda: [],
        regime_provider=lambda: "TRENDING",
        session_factory=lambda: Session(database_engine),
    )

    result = pipeline.run()

    assert result.generated_count == 0
    assert result.approved_count == 0
