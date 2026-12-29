from decimal import Decimal

import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db import models

from backend.strategy_selection.models import StrategyCandidate

from backend.trading_worker.persisted_candidate_approval import (
    PersistedCandidateApproval,
)


@pytest.fixture
def database_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


def candidate(
    strategy_id=1,
    status="PAPER_APPROVED",
):
    return StrategyCandidate(
        strategy_id=strategy_id,
        strategy_name="NSE_TEST",
        strategy_version=1,
        validation_status=status,
        research_score=0.85,
        compatible_regimes=["TRENDING"],
        entry_price=Decimal("200"),
        stop_loss=Decimal("195"),
    )


def test_empty_candidates(database_engine):
    with Session(database_engine) as session:
        result = PersistedCandidateApproval(session).approve([])

        assert result.approved_candidates == []
        assert result.rejected_candidates == []


def test_missing_research_rejected(database_engine):
    with Session(database_engine) as session:
        result = PersistedCandidateApproval(session).approve([
            candidate()
        ])

        assert result.approved_candidates == []
        assert result.rejected_candidates[0]["reason"] == (
            "STRATEGY_VERSION_NOT_FOUND"
        )


def test_unapproved_candidate_rejected(database_engine):
    with Session(database_engine) as session:
        result = PersistedCandidateApproval(session).approve([
            candidate(status="CANDIDATE")
        ])

        assert result.approved_candidates == []
        assert result.rejected_candidates[0]["reason"] == (
            "NOT_PAPER_APPROVED"
        )


def test_multiple_missing_research_rejected(database_engine):
    with Session(database_engine) as session:
        result = PersistedCandidateApproval(session).approve([
            candidate(strategy_id=1),
            candidate(strategy_id=2),
        ])

        assert len(result.rejected_candidates) == 2
        assert result.approved_candidates == []