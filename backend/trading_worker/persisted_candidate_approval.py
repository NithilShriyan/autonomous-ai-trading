from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from backend.strategy_selection.models import StrategyCandidate

from backend.trading_worker.persisted_research_validation import (
    PersistedResearchValidator,
)


@dataclass(frozen=True)
class CandidateApprovalResult:
    approved_candidates: list[StrategyCandidate]
    rejected_candidates: list[dict] = field(default_factory=list)


class PersistedCandidateApproval:
    """
    Approve paper-trading candidates only when their
    strategy version has matching stored research evidence.

    This does not execute orders or change database records.
    """

    def __init__(self, session: Session):
        self.validator = PersistedResearchValidator(session)

    def approve(
        self,
        candidates: list[StrategyCandidate],
    ) -> CandidateApprovalResult:

        approved = []
        rejected = []

        for candidate in candidates:

            if candidate.validation_status != "PAPER_APPROVED":
                rejected.append({
                    "strategy_id": candidate.strategy_id,
                    "reason": "NOT_PAPER_APPROVED",
                })
                continue

            validation = self.validator.validate(
                strategy_id=candidate.strategy_id,
                strategy_version=candidate.strategy_version,
            )

            if not validation.approved:
                rejected.append({
                    "strategy_id": candidate.strategy_id,
                    "reason": validation.reason,
                })
                continue

            approved.append(candidate)

        return CandidateApprovalResult(
            approved_candidates=approved,
            rejected_candidates=rejected,
        )