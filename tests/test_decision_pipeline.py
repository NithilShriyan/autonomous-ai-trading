from datetime import datetime, timezone
from decimal import Decimal

import pytest

from backend.paper_trading.decision_pipeline import (
    AutonomousDecisionPipeline,
    MarketObservation,
)


def observation(prices):
    return MarketObservation(
        symbol="NSE_TEST",
        prices=[Decimal(str(p)) for p in prices],
        timestamp=datetime.now(timezone.utc),
    )


def test_hold_signal():
    pipeline = AutonomousDecisionPipeline()

    result = pipeline.generate(
        1,
        observation([200] * 21),
    )

    assert result.action == "HOLD"


def test_buy_crossover():
    pipeline = AutonomousDecisionPipeline()

    # Previous short MA is below the long MA.
    # Final price creates a bullish crossover.
    prices = [200] * 16 + [190] * 4 + [250]

    result = pipeline.generate(
        1,
        observation(prices),
    )

    assert result.action == "BUY"
    assert result.stop_loss is not None
    assert result.stop_loss < result.price


def test_sell_crossover():
    pipeline = AutonomousDecisionPipeline()

    # Previous short MA is above the long MA.
    # Final price creates a bearish crossover.
    prices = [200] * 16 + [210] * 4 + [150]

    result = pipeline.generate(
        1,
        observation(prices),
    )

    assert result.action == "SELL"
    assert result.stop_loss is None


def test_insufficient_history():
    pipeline = AutonomousDecisionPipeline()

    with pytest.raises(ValueError):
        pipeline.generate(
            1,
            observation([200] * 10),
        )


def test_invalid_price():
    pipeline = AutonomousDecisionPipeline()

    prices = [200] * 20 + [-10]

    with pytest.raises(ValueError):
        pipeline.generate(
            1,
            observation(prices),
        )


def test_invalid_moving_average_windows():
    with pytest.raises(ValueError):
        AutonomousDecisionPipeline(
            short_window=20,
            long_window=5,
        )


def test_invalid_stop_loss_percentage():
    with pytest.raises(ValueError):
        AutonomousDecisionPipeline(
            stop_loss_pct=Decimal("100"),
        )