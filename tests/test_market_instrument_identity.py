from datetime import datetime, timezone
from decimal import Decimal

import pytest

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
    MarketDataValidator,
    MarketDataValidationError,
)


def snapshot(instrument_key):
    return MarketPriceSnapshot(
        symbol="TEST",
        price=Decimal("200"),
        timestamp=datetime.now(timezone.utc),
        source="TEST",
        instrument_key=instrument_key,
    )


def test_matching_instrument_key():
    validator = MarketDataValidator()

    price = validator.validate_instrument(
        snapshot("NSE_EQ|TEST"),
        expected_instrument_key="NSE_EQ|TEST",
    )

    assert price == Decimal("200")


def test_missing_instrument_key_rejected():
    validator = MarketDataValidator()

    with pytest.raises(MarketDataValidationError):
        validator.validate_instrument(
            snapshot(None),
            expected_instrument_key="NSE_EQ|TEST",
        )


def test_wrong_instrument_key_rejected():
    validator = MarketDataValidator()

    with pytest.raises(MarketDataValidationError):
        validator.validate_instrument(
            snapshot("NSE_EQ|OTHER"),
            expected_instrument_key="NSE_EQ|TEST",
        )