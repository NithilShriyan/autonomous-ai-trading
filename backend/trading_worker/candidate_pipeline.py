from dataclasses import dataclass
from typing import Callable

from sqlalchemy.orm import Session

from backend.strategy_selection.models import StrategyCandidate

from backend.trading_worker.persisted_candidate_approval import (
    PersistedCandidateApproval,
)


class CandidatePipelineError(Exception):
    """Raised when strategy candidate generation fails."""


@dataclass(frozen=True)
class CandidatePipelineResult:
    candidates: list[StrategyCandidate]
    current_regime: str
    generated_count: int
    approved_count: int


class AutonomousCandidatePipeline:
    """
    Collect strategy candidates and verify persisted research
    before allowing them into the paper-trading selector.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        candidate_provider: Callable[[], list[StrategyCandidate]],
        regime_provider: Callable[[], str],
        session_factory: Callable[[], Session] | None = None,
    ):
        self.candidate_provider = candidate_provider
        self.regime_provider = regime_provider
        self.session_factory = session_factory

    def run(self) -> CandidatePipelineResult:

        candidates = self.candidate_provider()
        regime = self.regime_provider()

        if not isinstance(candidates, list):
            raise CandidatePipelineError(
                "CANDIDATE_PROVIDER_MUST_RETURN_LIST"
            )

        if not isinstance(regime, str) or not regime.strip():
            raise CandidatePipelineError(
                "INVALID_MARKET_REGIME"
            )

        for candidate in candidates:
            if not isinstance(candidate, StrategyCandidate):
                raise CandidatePipelineError(
                    "INVALID_STRATEGY_CANDIDATE"
                )

        # Fail closed when no database validation is available.
        if self.session_factory is None:
            return CandidatePipelineResult(
                candidates=[],
                current_regime=regime,
                generated_count=len(candidates),
                approved_count=0,
            )

        with self.session_factory() as session:
            approval = PersistedCandidateApproval(session).approve(
                candidates
            )

        approved = approval.approved_candidates

        return CandidatePipelineResult(
            candidates=approved,
            current_regime=regime,
            generated_count=len(candidates),
            approved_count=len(approved),
        )