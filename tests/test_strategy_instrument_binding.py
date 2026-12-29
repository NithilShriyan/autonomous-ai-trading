import pytest

from backend.trading_worker.instrument_validation import (
    VerifiedInstrument,
)

from backend.trading_worker.strategy_instrument_binding import (
    StrategyInstrumentBinding,
    StrategyInstrumentBindingValidator,
    StrategyInstrumentBindingError,
)


def binding():
    return StrategyInstrumentBinding(
        strategy_id=1,
        strategy_version=1,
        instrument=VerifiedInstrument(
            symbol="TEST",
            instrument_key="NSE_EQ|TEST",
        ),
    )


def test_valid_binding():
    result = StrategyInstrumentBindingValidator().validate(
        binding=binding(),
        expected_strategy_id=1,
        expected_strategy_version=1,
        expected_symbol="TEST",
    )

    assert result.strategy_id == 1


def test_strategy_id_mismatch_rejected():
    with pytest.raises(StrategyInstrumentBindingError):
        StrategyInstrumentBindingValidator().validate(
            binding=binding(),
            expected_strategy_id=2,
            expected_strategy_version=1,
            expected_symbol="TEST",
        )


def test_symbol_mismatch_rejected():
    with pytest.raises(StrategyInstrumentBindingError):
        StrategyInstrumentBindingValidator().validate(
            binding=binding(),
            expected_strategy_id=1,
            expected_strategy_version=1,
            expected_symbol="OTHER",
        )