from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
)

from backend.trading_worker.instrument_validation import (
    VerifiedInstrument,
)

from backend.trading_worker.secure_autonomous_cycle import (
    SecureAutonomousCycle,
)


@dataclass
class FakeContext:
    snapshot: MarketPriceSnapshot


class FakeMarketContextProvider:
    def get(self, instrument):
        return FakeContext(
            snapshot=MarketPriceSnapshot(
                symbol=instrument.symbol,
                price=Decimal("200"),
                timestamp=datetime.now(timezone.utc),
                instrument_key=instrument.instrument_key,
            )
        )


class FakeExecution:
    def run_once(self, **kwargs):
        from backend.trading_worker.registry_bound_execution import (
            RegistryBoundExecutionResult,
        )

        return RegistryBoundExecutionResult(
            executed=False,
            strategy_id=kwargs["strategy_id"],
            order_id=None,
            reason="NO_APPROVED_STRATEGY",
        )


def test_secure_cycle_no_trade():
    instrument = VerifiedInstrument(
        symbol="TEST",
        instrument_key="NSE_EQ|TEST",
    )

    cycle = SecureAutonomousCycle(
        market_context_provider=FakeMarketContextProvider(),
        execution=FakeExecution(),
    )

    result = cycle.run_once(
        account_id=1,
        strategy_id=1,
        strategy_version=1,
        instrument=instrument,
        stop_loss=Decimal("195"),
    )

    assert not result.executed
    assert result.reason == "NO_APPROVED_STRATEGY"