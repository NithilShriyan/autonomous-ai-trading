from dataclasses import dataclass
from decimal import Decimal
from typing import Callable

from backend.trading_worker.instrument_validation import (
    VerifiedInstrument,
)

from backend.trading_worker.verified_market_context import (
    VerifiedMarketContextProvider,
)

from backend.trading_worker.registry_bound_execution import (
    RegistryBoundExecution,
)


@dataclass(frozen=True)
class SecureAutonomousCycleResult:
    executed: bool
    strategy_id: int | None
    order_id: str | None
    reason: str


class SecureAutonomousCycle:
    """
    Run one registry-bound autonomous paper cycle.

    All orders must pass through persisted research,
    instrument binding, registry, and risk checks.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        market_context_provider: VerifiedMarketContextProvider,
        execution: RegistryBoundExecution,
    ):
        self.market_context_provider = market_context_provider
        self.execution = execution

    def run_once(
        self,
        account_id: int,
        strategy_id: int,
        strategy_version: int,
        instrument: VerifiedInstrument,
        stop_loss: Decimal,
    ) -> SecureAutonomousCycleResult:

        # 1. Get verified market context.
        context = self.market_context_provider.get(
            instrument
        )

        # 2. Execute only through registry-bound gateway.
        result = self.execution.run_once(
            account_id=account_id,
            strategy_id=strategy_id,
            strategy_version=strategy_version,
            symbol=instrument.symbol,
            market_snapshot=context.snapshot,
            stop_loss=stop_loss,
        )

        return SecureAutonomousCycleResult(
            executed=result.executed,
            strategy_id=result.strategy_id,
            order_id=result.order_id,
            reason=result.reason,
        )