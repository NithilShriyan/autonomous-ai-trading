from dataclasses import dataclass
from typing import Callable

from backend.paper_trading.market_data_validator import (
    MarketDataValidator,
    MarketPriceSnapshot,
)


class MarketContextError(Exception):
    """Raised when market context is invalid."""


@dataclass(frozen=True)
class MarketContext:
    regime: str
    snapshot: MarketPriceSnapshot


class MarketContextProvider:
    """
    Combine independently supplied market regime and quote.

    This does not invent market data or place orders.

    PAPER ONLY.
    """

    def __init__(
        self,
        regime_provider: Callable[[], str],
        quote_provider: Callable[[], MarketPriceSnapshot],
        validator: MarketDataValidator | None = None,
    ):
        self.regime_provider = regime_provider
        self.quote_provider = quote_provider
        self.validator = validator or MarketDataValidator()

    def get(self) -> MarketContext:

        regime = self.regime_provider()
        snapshot = self.quote_provider()

        if not isinstance(regime, str) or not regime.strip():
            raise MarketContextError("INVALID_MARKET_REGIME")

        if not isinstance(snapshot, MarketPriceSnapshot):
            raise MarketContextError("INVALID_MARKET_SNAPSHOT")

        self.validator.validate(snapshot)

        return MarketContext(
            regime=regime.strip(),
            snapshot=snapshot,
        )