from dataclasses import dataclass
from decimal import Decimal
from typing import Callable

from sqlalchemy.orm import Session

from backend.paper_trading.market_data_validator import (
    MarketDataValidator,
    MarketDataValidationError,
    MarketPriceSnapshot,
)

from backend.trading_worker.bound_strategy_execution import (
    BoundStrategyExecution,
)

from backend.trading_worker.persisted_instrument_binding import (
    PersistedInstrumentBindingValidator,
)

from backend.trading_worker.nse_instrument_registry import (
    NSEInstrumentRegistry,
    InstrumentRegistryError,
)


@dataclass(frozen=True)
class RegistryBoundExecutionResult:
    executed: bool
    strategy_id: int | None
    order_id: str | None
    reason: str


class RegistryBoundExecution:
    """
    Verify research, persisted instrument binding,
    authoritative instrument registry, and quote identity
    before paper execution.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        bound_execution: BoundStrategyExecution,
        registry: NSEInstrumentRegistry,
        session_factory: Callable[[], Session],
    ):
        self.bound_execution = bound_execution
        self.registry = registry
        self.session_factory = session_factory
        self.market_validator = MarketDataValidator()

    def run_once(
        self,
        account_id: int,
        strategy_id: int,
        strategy_version: int,
        symbol: str,
        market_snapshot: MarketPriceSnapshot,
        stop_loss: Decimal,
    ) -> RegistryBoundExecutionResult:

        def reject(reason: str):
            return RegistryBoundExecutionResult(
                executed=False,
                strategy_id=strategy_id,
                order_id=None,
                reason=reason,
            )

        # 1. Validate persisted strategy/instrument binding.
        with self.session_factory() as session:
            binding = PersistedInstrumentBindingValidator(
                session
            ).validate(
                strategy_id=strategy_id,
                strategy_version=strategy_version,
                expected_symbol=symbol,
            )

        if not binding.approved or binding.instrument is None:
            return reject(binding.reason)

        # 2. Verify authoritative NSE instrument record.
        try:
            self.registry.verify(binding.instrument)
        except InstrumentRegistryError as exc:
            return reject(str(exc))

        # 3. Verify exact quote symbol.
        if market_snapshot.symbol != symbol:
            return reject("MARKET_SYMBOL_MISMATCH")

        # 4. Verify exact quote instrument key.
        try:
            self.market_validator.validate_instrument(
                market_snapshot,
                expected_instrument_key=(
                    binding.instrument.instrument_key
                ),
            )
        except MarketDataValidationError as exc:
            return reject(str(exc))

        # 5. Delegate to restricted, approved paper execution.
        result = self.bound_execution.run_once(
            account_id=account_id,
            strategy_id=strategy_id,
            strategy_version=strategy_version,
            symbol=symbol,
            market_snapshot=market_snapshot,
            stop_loss=stop_loss,
        )

        return RegistryBoundExecutionResult(
            executed=result.executed,
            strategy_id=result.strategy_id,
            order_id=result.order_id,
            reason=result.reason,
        )