import pytest

from backend.trading_worker.instrument_validation import (
    InstrumentValidator,
    InstrumentValidationError,
    VerifiedInstrument,
)


def test_valid_instrument_mapping():
    instrument = VerifiedInstrument(
        symbol="TEST",
        instrument_key="NSE_EQ|TEST",
    )

    result = InstrumentValidator().validate(instrument)

    assert result.symbol == "TEST"


def test_missing_instrument_key_rejected():
    instrument = VerifiedInstrument(
        symbol="TEST",
        instrument_key="",
    )

    with pytest.raises(InstrumentValidationError):
        InstrumentValidator().validate(instrument)


def test_non_nse_exchange_rejected():
    instrument = VerifiedInstrument(
        symbol="TEST",
        instrument_key="OTHER|TEST",
        exchange="BSE",
    )

    with pytest.raises(InstrumentValidationError):
        InstrumentValidator().validate(instrument)