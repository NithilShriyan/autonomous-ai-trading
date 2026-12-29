from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
    MarketDataValidationError,
)

from backend.trading_worker.market_context import (
    MarketContextProvider,
    MarketContextError,
)


def snapshot(age_seconds=0):
    return MarketPriceSnapshot(
        symbol="NSE_TEST",
        price=Decimal("200"),
        timestamp=(
            datetime.now(timezone.utc)
            - timedelta(seconds=age_seconds)
        ),
    )


def test_valid_market_context():
    provider = MarketContextProvider(
        regime_provider=lambda: "TRENDING",
        quote_provider=lambda: snapshot(),
    )

    result = provider.get()

    assert result.regime == "TRENDING"
    assert result.snapshot.symbol == "NSE_TEST"


def test_invalid_regime_rejected():
    provider = MarketContextProvider(
        regime_provider=lambda: "",
        quote_provider=lambda: snapshot(),
    )

    with pytest.raises(MarketContextError):
        provider.get()


def test_stale_quote_rejected():
    provider = MarketContextProvider(
        regime_provider=lambda: "TRENDING",
        quote_provider=lambda: snapshot(120),
    )

    with pytest.raises(MarketDataValidationError):
        provider.get()