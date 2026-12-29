from dataclasses import dataclass
from decimal import Decimal
from typing import Callable

from sqlalchemy.orm import Session

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
)

from backend.trading_worker.candidate_pipeline import (
    AutonomousCandidatePipeline,
)

from backend.trading_worker.validated_strategy_execution import (
    ValidatedStrategyExecution,
)


@dataclass(frozen=True)
class VerifiedStrategyResult:
    executed: bool
    strategy_id: int | None
    order_id: str | None
    reason: str


class VerifiedStrategyCoordinator:
    """
    Connect persisted research approval to paper execution.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        pipeline: AutonomousCandidatePipeline,
        session_factory: Callable[[], Session],
    ):
        self.pipeline = pipeline
        self.session_factory = session_factory

    def run_once(
        self,
        account_id: int,
        symbol: str,
        market_snapshot: MarketPriceSnapshot,
        stop_loss: Decimal,
    ) -> VerifiedStrategyResult:

        # Require a database-backed approval pipeline.
        if self.pipeline.session_factory is None:
            return VerifiedStrategyResult(
                False,
                None,
                None,
                "PERSISTED_APPROVAL_REQUIRED",
            )

        pipeline_result = self.pipeline.run()

        if not pipeline_result.candidates:
            return VerifiedStrategyResult(
                False,
                None,
                None,
                "NO_VERIFIED_STRATEGIES",
            )

        execution = ValidatedStrategyExecution(
            session_factory=self.session_factory
        )

        result = execution.execute(
            account_id=account_id,
            candidates=pipeline_result.candidates,
            current_regime=pipeline_result.current_regime,
            symbol=symbol,
            market_snapshot=market_snapshot,
            stop_loss=stop_loss,
        )

        return VerifiedStrategyResult(
            executed=result.executed,
            strategy_id=result.strategy_id,
            order_id=result.order_id,
            reason=result.reason,
        )