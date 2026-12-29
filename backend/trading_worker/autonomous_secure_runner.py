from dataclasses import dataclass
from decimal import Decimal
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models import StrategyVersion

from backend.trading_worker.database_candidate_provider import (
    DatabaseCandidateProvider,
)

from backend.trading_worker.instrument_binding_models import (
    StrategyInstrumentBindingRecord,
)

from backend.trading_worker.instrument_validation import (
    VerifiedInstrument,
)

from backend.trading_worker.secure_autonomous_cycle import (
    SecureAutonomousCycle,
)


@dataclass(frozen=True)
class AutonomousSecureRunnerResult:
    executed: bool
    strategy_id: int | None
    order_id: str | None
    reason: str


class AutonomousSecureRunner:
    """
    Discover persisted research-approved strategies and
    route them through secure paper execution.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session],
        secure_cycle: SecureAutonomousCycle,
    ):
        self.session_factory = session_factory
        self.secure_cycle = secure_cycle

        self.candidate_provider = DatabaseCandidateProvider(
            session_factory=session_factory
        )

    def run_once(
        self,
        account_id: int,
    ) -> AutonomousSecureRunnerResult:

        candidates = self.candidate_provider()

        if not candidates:
            return AutonomousSecureRunnerResult(
                False,
                None,
                None,
                "NO_RESEARCH_APPROVED_CANDIDATES",
            )

        # Evaluate candidates in descending research-score order.
        candidates = sorted(
            candidates,
            key=lambda candidate: candidate.research_score,
            reverse=True,
        )

        for candidate in candidates:
            with self.session_factory() as session:
                version = session.scalar(
                    select(StrategyVersion).where(
                        StrategyVersion.strategy_id
                        == candidate.strategy_id,
                        StrategyVersion.version
                        == candidate.strategy_version,
                    )
                )

                if version is None:
                    continue

                binding = session.scalar(
                    select(StrategyInstrumentBindingRecord).where(
                        StrategyInstrumentBindingRecord.strategy_version_id
                        == version.id
                    )
                )

                if binding is None:
                    continue

                instrument = VerifiedInstrument(
                    symbol=binding.symbol,
                    instrument_key=binding.instrument_key,
                    exchange=binding.exchange,
                    segment=binding.segment,
                )

            # Every candidate must pass through the secure cycle.
            result = self.secure_cycle.run_once(
                account_id=account_id,
                strategy_id=candidate.strategy_id,
                strategy_version=candidate.strategy_version,
                instrument=instrument,
                stop_loss=Decimal(
                    str(candidate.stop_loss)
                ),
            )

            if result.executed:
                return AutonomousSecureRunnerResult(
                    True,
                    result.strategy_id,
                    result.order_id,
                    result.reason,
                )

        return AutonomousSecureRunnerResult(
            False,
            None,
            None,
            "NO_ELIGIBLE_SECURE_STRATEGY",
        )