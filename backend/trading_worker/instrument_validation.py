from dataclasses import dataclass


class InstrumentValidationError(Exception):
    """Raised when an instrument mapping is invalid."""


@dataclass(frozen=True)
class VerifiedInstrument:
    symbol: str
    instrument_key: str
    exchange: str = "NSE"
    segment: str = "NSE_EQ"


class InstrumentValidator:
    """
    Validate an explicitly configured NSE cash instrument.

    This validates mapping structure, not whether the
    instrument currently exists at Upstox.
    """

    def validate(
        self,
        instrument: VerifiedInstrument,
    ) -> VerifiedInstrument:

        if not instrument.symbol.strip():
            raise InstrumentValidationError(
                "INSTRUMENT_SYMBOL_REQUIRED"
            )

        if not instrument.instrument_key.strip():
            raise InstrumentValidationError(
                "INSTRUMENT_KEY_REQUIRED"
            )

        if instrument.exchange != "NSE":
            raise InstrumentValidationError(
                "UNSUPPORTED_EXCHANGE"
            )

        if instrument.segment != "NSE_EQ":
            raise InstrumentValidationError(
                "UNSUPPORTED_SEGMENT"
            )

        return instrument