from dataclasses import dataclass
from decimal import Decimal

from backend.trading_worker.market_context import (
    MarketContextProvider,
)

from backend.trading_worker.verified_strategy_coordinator import (
    VerifiedStrategyCoordinator,
)


@dataclass(frozen=True)
class MarketExecutionCycleResult:
    executed: bool
    strategy_id: int | None
    order_id: str | None
    reason: str


class AutonomousMarketExecutionCycle:
    """
    Run one market-context-aware autonomous paper cycle.

    PAPER ONLY.
    """

    def __init__(
        self,
        coordinator: VerifiedStrategyCoordinator,
        market_context_provider: MarketContextProvider,
    ):
        self.coordinator = coordinator
        self.market_context_provider = market_context_provider

    def run_once(
        self,
        account_id: int,
        stop_loss: Decimal,
    ) -> MarketExecutionCycleResult:

        context = self.market_context_provider.get()

        result = self.coordinator.run_once(
            account_id=account_id,
            symbol=context.snapshot.symbol,
            market_snapshot=context.snapshot,
            stop_loss=stop_loss,
        )

        return MarketExecutionCycleResult(
            executed=result.executed,
            strategy_id=result.strategy_id,
            order_id=result.order_id,
            reason=result.reason,
        )
    