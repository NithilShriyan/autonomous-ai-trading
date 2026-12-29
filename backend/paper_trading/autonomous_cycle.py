from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.orm import Session

from backend.paper_trading.decision_pipeline import (
    AutonomousDecisionPipeline,
    MarketObservation,
)

from backend.paper_trading.strategy_worker import (
    StrategyWorker,
)

from backend.paper_trading.autonomous_execution import (
    AutonomousExecutionResult,
)


@dataclass
class AutonomousCycleResult:
    symbol: str
    strategy_id: str
    action: str
    executed: bool
    reason: str
    order_id: str


class AutonomousPaperTradingCycle:
    """
    Run one autonomous paper trading decision cycle.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        session: Session,
        pipeline: AutonomousDecisionPipeline | None = None,
    ):
        self.session = session
        self.pipeline = pipeline or AutonomousDecisionPipeline()
        self.worker = StrategyWorker(session)

    def run(
        self,
        account_id: int,
        observation: MarketObservation,
    ) -> AutonomousCycleResult:

        decision = self.pipeline.generate(
            account_id=account_id,
            observation=observation,
        )

        execution_result = self.worker.process(decision)

        return AutonomousCycleResult(
            symbol=observation.symbol,
            strategy_id=decision.strategy_id,
            action=decision.action,
            executed=execution_result.executed,
            reason=execution_result.reason,
            order_id=execution_result.order_id,
        )