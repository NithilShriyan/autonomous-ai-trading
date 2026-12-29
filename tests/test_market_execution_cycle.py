from datetime import datetime, timezone
from decimal import Decimal

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
)

from backend.trading_worker.market_context import (
    MarketContextProvider,
)

from backend.trading_worker.market_execution_cycle import (
    AutonomousMarketExecutionCycle,
)


class FakeCoordinator:
    def run_once(
        self,
        account_id,
        symbol,
        market_snapshot,
        stop_loss,
    ):
        from backend.trading_worker.verified_strategy_coordinator import (
            VerifiedStrategyResult,
        )

        return VerifiedStrategyResult(
            executed=False,
            strategy_id=None,
            order_id=None,
            reason="NO_VERIFIED_STRATEGIES",
        )


def test_market_cycle_no_trade():

    provider = MarketContextProvider(
        regime_provider=lambda: "TRENDING",
        quote_provider=lambda: MarketPriceSnapshot(
            symbol="NSE_TEST",
            price=Decimal("200"),
            timestamp=datetime.now(timezone.utc),
        ),
    )

    cycle = AutonomousMarketExecutionCycle(
        coordinator=FakeCoordinator(),
        market_context_provider=provider,
    )

    result = cycle.run_once(
        account_id=1,
        stop_loss=Decimal("195"),
    )

    assert not result.executed
    assert result.reason == "NO_VERIFIED_STRATEGIES"