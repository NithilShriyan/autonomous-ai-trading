from typing import Callable

from sqlalchemy.orm import Session

from backend.trading_worker.database_candidate_provider import (
    DatabaseCandidateProvider,
)

from backend.trading_worker.candidate_pipeline import (
    AutonomousCandidatePipeline,
)

from backend.trading_worker.verified_strategy_coordinator import (
    VerifiedStrategyCoordinator,
)


def build_autonomous_coordinator(
    session_factory: Callable[[], Session],
    regime_provider: Callable[[], str],
) -> VerifiedStrategyCoordinator:
    """
    Build the database-backed autonomous paper coordinator.

    PAPER TRADING ONLY.
    """

    candidate_provider = DatabaseCandidateProvider(
        session_factory=session_factory
    )

    pipeline = AutonomousCandidatePipeline(
        candidate_provider=candidate_provider,
        regime_provider=regime_provider,
        session_factory=session_factory,
    )

    return VerifiedStrategyCoordinator(
        pipeline=pipeline,
        session_factory=session_factory,
    )