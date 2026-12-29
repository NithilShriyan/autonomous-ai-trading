from dataclasses import dataclass

from backend.trading_worker.instrument_validation import (
    InstrumentValidator,
    VerifiedInstrument,
)


class StrategyInstrumentBindingError(Exception):
    """Raised when a strategy/instrument binding is invalid."""


@dataclass(frozen=True)
class StrategyInstrumentBinding:
    strategy_id: int
    strategy_version: int
    instrument: VerifiedInstrument


class StrategyInstrumentBindingValidator:
    """
    Validate an explicit strategy-to-instrument binding.

    PAPER TRADING ONLY.
    """

    def __init__(self):
        self.instrument_validator = InstrumentValidator()

    def validate(
        self,
        binding: StrategyInstrumentBinding,
        expected_strategy_id: int,
        expected_strategy_version: int,
        expected_symbol: str,
    ) -> StrategyInstrumentBinding:

        if binding.strategy_id != expected_strategy_id:
            raise StrategyInstrumentBindingError(
                "STRATEGY_ID_MISMATCH"
            )

        if binding.strategy_version != expected_strategy_version:
            raise StrategyInstrumentBindingError(
                "STRATEGY_VERSION_MISMATCH"
            )

        self.instrument_validator.validate(
            binding.instrument
        )

        if binding.instrument.symbol != expected_symbol:
            raise StrategyInstrumentBindingError(
                "STRATEGY_INSTRUMENT_MISMATCH"
            )

        return binding