from dataclasses import dataclass
from decimal import Decimal
from typing import Callable

from sqlalchemy.orm import Session

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
)

from backend.trading_worker.persisted_instrument_binding import (
    PersistedInstrumentBindingValidator,
)

from backend.trading_worker.candidate_pipeline import (
    AutonomousCandidatePipeline,
)

from backend.trading_worker.verified_strategy_coordinator import (
    VerifiedStrategyCoordinator,
)


@dataclass(frozen=True)
class BoundStrategyExecutionResult:
    executed: bool
    strategy_id: int | None
    order_id: str | None
    reason: str


class BoundStrategyExecution:
    """
    Execute only the exact persisted and approved strategy version
    bound to the requested NSE instrument.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        coordinator: VerifiedStrategyCoordinator,
        session_factory: Callable[[], Session],
    ):
        self.coordinator = coordinator
        self.session_factory = session_factory

    def run_once(
        self,
        account_id: int,
        strategy_id: int,
        strategy_version: int,
        symbol: str,
        market_snapshot: MarketPriceSnapshot,
        stop_loss: Decimal,
    ) -> BoundStrategyExecutionResult:

        def reject(reason: str):
            return BoundStrategyExecutionResult(
                executed=False,
                strategy_id=strategy_id,
                order_id=None,
                reason=reason,
            )

        # 1. Verify exact persisted strategy/instrument binding.
        with self.session_factory() as session:
            validation = PersistedInstrumentBindingValidator(
                session
            ).validate(
                strategy_id=strategy_id,
                strategy_version=strategy_version,
                expected_symbol=symbol,
            )

        if not validation.approved:
            return reject(validation.reason)

        # 2. Verify market symbol.
        if market_snapshot.symbol != symbol:
            return reject("MARKET_SYMBOL_MISMATCH")

        # 3. Require persisted research approval.
        pipeline = self.coordinator.pipeline

        if pipeline.session_factory is None:
            return reject("PERSISTED_APPROVAL_REQUIRED")

        # 4. Generate and approve candidates.
        pipeline_result = pipeline.run()

        # 5. Keep only the exact strategy ID and version.
        matching_candidates = [
            candidate
            for candidate in pipeline_result.candidates
            if (
                candidate.strategy_id == strategy_id
                and candidate.strategy_version == strategy_version
            )
        ]

        if not matching_candidates:
            return reject("BOUND_STRATEGY_NOT_APPROVED")

        # 6. Ensure selected parameters match market context.
        candidate = matching_candidates[0]

        if candidate.entry_price != market_snapshot.price:
            return reject("ENTRY_PRICE_MISMATCH")

        if candidate.stop_loss != stop_loss:
            return reject("STOP_LOSS_MISMATCH")

        # 7. Build a restricted pipeline containing only
        # the exact approved strategy candidate.
        restricted_pipeline = AutonomousCandidatePipeline(
            candidate_provider=lambda: matching_candidates,
            regime_provider=lambda: pipeline_result.current_regime,
            session_factory=self.session_factory,
        )

        restricted_coordinator = VerifiedStrategyCoordinator(
            pipeline=restricted_pipeline,
            session_factory=self.session_factory,
        )

        # 8. Execute through existing risk and paper safeguards.
        result = restricted_coordinator.run_once(
            account_id=account_id,
            symbol=symbol,
            market_snapshot=market_snapshot,
            stop_loss=stop_loss,
        )

        if result.strategy_id not in (None, strategy_id):
            return reject("UNEXPECTED_SELECTED_STRATEGY")

        return BoundStrategyExecutionResult(
            executed=result.executed,
            strategy_id=result.strategy_id,
            order_id=result.order_id,
            reason=result.reason,
        )