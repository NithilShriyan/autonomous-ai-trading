from dataclasses import dataclass
from typing import Callable

from backend.paper_trading.market_data_validator import (
    MarketDataValidator,
    MarketPriceSnapshot,
)

from backend.trading_worker.instrument_validation import (
    InstrumentValidator,
    VerifiedInstrument,
)

from backend.trading_worker.upstox_market_data import (
    UpstoxMarketDataProvider,
)


class VerifiedMarketContextError(Exception):
    """Raised when verified market context cannot be created."""


@dataclass(frozen=True)
class VerifiedMarketContext:
    instrument: VerifiedInstrument
    regime: str
    snapshot: MarketPriceSnapshot


class VerifiedMarketContextProvider:
    """
    Build market context from an explicitly verified instrument.

    Read-only market data.
    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        market_provider: UpstoxMarketDataProvider,
        regime_provider: Callable[[], str],
    ):
        self.market_provider = market_provider
        self.regime_provider = regime_provider
        self.instrument_validator = InstrumentValidator()
        self.market_validator = MarketDataValidator()

    def get(
        self,
        instrument: VerifiedInstrument,
    ) -> VerifiedMarketContext:

        self.instrument_validator.validate(instrument)

        regime = self.regime_provider()

        if not isinstance(regime, str) or not regime.strip():
            raise VerifiedMarketContextError(
                "INVALID_MARKET_REGIME"
            )

        snapshot = self.market_provider.get_snapshot(
            instrument_key=instrument.instrument_key,
            symbol=instrument.symbol,
        )

        if snapshot.symbol != instrument.symbol:
            raise VerifiedMarketContextError(
                "INSTRUMENT_SYMBOL_MISMATCH"
            )

        self.market_validator.validate(snapshot)

        return VerifiedMarketContext(
            instrument=instrument,
            regime=regime.strip(),
            snapshot=snapshot,
        )