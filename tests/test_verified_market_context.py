from datetime import datetime, timezone
from decimal import Decimal

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
)

from backend.trading_worker.instrument_validation import (
    VerifiedInstrument,
)

from backend.trading_worker.verified_market_context import (
    VerifiedMarketContextProvider,
)


class FakeMarketProvider:
    def get_snapshot(self, instrument_key, symbol):
        return MarketPriceSnapshot(
            symbol=symbol,
            price=Decimal("200"),
            timestamp=datetime.now(timezone.utc),
            source="TEST",
        )


def test_verified_market_context():
    provider = VerifiedMarketContextProvider(
        market_provider=FakeMarketProvider(),
        regime_provider=lambda: "TRENDING",
    )

    instrument = VerifiedInstrument(
        symbol="TEST",
        instrument_key="NSE_EQ|TEST",
    )

    context = provider.get(instrument)

    assert context.instrument.symbol == "TEST"
    assert context.snapshot.price == Decimal("200")
    assert context.regime == "TRENDING"