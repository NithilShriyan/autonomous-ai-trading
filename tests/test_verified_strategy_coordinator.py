from datetime import datetime, timezone
from decimal import Decimal

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
)

from backend.trading_worker.candidate_pipeline import (
    AutonomousCandidatePipeline,
)

from backend.trading_worker.verified_strategy_coordinator import (
    VerifiedStrategyCoordinator,
)


def test_unverified_pipeline_blocks_execution():
    pipeline = AutonomousCandidatePipeline(
        candidate_provider=lambda: [],
        regime_provider=lambda: "TRENDING",
    )

    coordinator = VerifiedStrategyCoordinator(
        pipeline=pipeline,
        session_factory=lambda: None,
    )

    result = coordinator.run_once(
        account_id=1,
        symbol="NSE_TEST",
        market_snapshot=MarketPriceSnapshot(
            symbol="NSE_TEST",
            price=Decimal("200"),
            timestamp=datetime.now(timezone.utc),
        ),
        stop_loss=Decimal("195"),
    )

    assert not result.executed
    assert result.reason == "PERSISTED_APPROVAL_REQUIRED"