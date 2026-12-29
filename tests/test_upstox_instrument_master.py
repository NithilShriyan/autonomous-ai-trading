from backend.trading_worker.nse_instrument_registry import (
    NSEInstrumentRegistry,
)

from backend.trading_worker.upstox_instrument_master import (
    UpstoxInstrumentMaster,
)

from backend.trading_worker.nse_instrument_registry import (
    NSEInstrumentRecord,
)

from backend.trading_worker.instrument_validation import (
    VerifiedInstrument,
)


def test_instrument_master_lookup():
    master = UpstoxInstrumentMaster(
        records={
            "NSE_EQ|TEST": NSEInstrumentRecord(
                symbol="TEST",
                instrument_key="NSE_EQ|TEST",
                exchange="NSE",
                segment="NSE_EQ",
                active=True,
            )
        }
    )

    registry = NSEInstrumentRegistry(
        record_provider=master.get
    )

    result = registry.verify(
        VerifiedInstrument(
            symbol="TEST",
            instrument_key="NSE_EQ|TEST",
        )
    )

    assert result.instrument_key == "NSE_EQ|TEST"