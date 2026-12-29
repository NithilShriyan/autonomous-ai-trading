import pytest

from backend.trading_worker.instrument_validation import (
    VerifiedInstrument,
)

from backend.trading_worker.nse_instrument_registry import (
    NSEInstrumentRecord,
    NSEInstrumentRegistry,
    InstrumentRegistryError,
)


def instrument():
    return VerifiedInstrument(
        symbol="TEST",
        instrument_key="NSE_EQ|TEST",
    )


def test_valid_registry_record():
    registry = NSEInstrumentRegistry(
        record_provider=lambda key: NSEInstrumentRecord(
            symbol="TEST",
            instrument_key=key,
            exchange="NSE",
            segment="NSE_EQ",
            active=True,
        )
    )

    result = registry.verify(instrument())

    assert result.active


def test_missing_registry_record_rejected():
    registry = NSEInstrumentRegistry(
        record_provider=lambda key: None
    )

    with pytest.raises(InstrumentRegistryError):
        registry.verify(instrument())


def test_inactive_instrument_rejected():
    registry = NSEInstrumentRegistry(
        record_provider=lambda key: NSEInstrumentRecord(
            symbol="TEST",
            instrument_key=key,
            exchange="NSE",
            segment="NSE_EQ",
            active=False,
        )
    )

    with pytest.raises(InstrumentRegistryError):
        registry.verify(instrument())