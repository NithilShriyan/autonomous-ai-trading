from dataclasses import dataclass
from typing import Callable

from backend.trading_worker.instrument_validation import (
    VerifiedInstrument,
)


class InstrumentRegistryError(Exception):
    """Raised when an instrument cannot be verified."""


@dataclass(frozen=True)
class NSEInstrumentRecord:
    symbol: str
    instrument_key: str
    exchange: str
    segment: str
    active: bool


class NSEInstrumentRegistry:
    """
    Verify an instrument against an externally supplied registry.

    The registry provider must use authoritative NSE/Upstox
    instrument reference data.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        record_provider: Callable[[str], NSEInstrumentRecord | None],
    ):
        self.record_provider = record_provider

    def verify(
        self,
        instrument: VerifiedInstrument,
    ) -> NSEInstrumentRecord:

        record = self.record_provider(
            instrument.instrument_key
        )

        if record is None:
            raise InstrumentRegistryError(
                "INSTRUMENT_NOT_FOUND"
            )

        if not record.active:
            raise InstrumentRegistryError(
                "INSTRUMENT_INACTIVE"
            )

        if record.exchange != "NSE":
            raise InstrumentRegistryError(
                "UNSUPPORTED_EXCHANGE"
            )

        if record.segment != "NSE_EQ":
            raise InstrumentRegistryError(
                "UNSUPPORTED_SEGMENT"
            )

        if record.instrument_key != instrument.instrument_key:
            raise InstrumentRegistryError(
                "INSTRUMENT_KEY_MISMATCH"
            )

        if record.symbol != instrument.symbol:
            raise InstrumentRegistryError(
                "INSTRUMENT_SYMBOL_MISMATCH"
            )

        return record