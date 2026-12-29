from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from backend.paper_trading.market_data_validator import (
    MarketDataValidator,
    MarketPriceSnapshot,
    MarketDataValidationError,
)


@pytest.fixture
def validator():
    return MarketDataValidator(
        max_age_seconds=30,
        max_future_seconds=2,
    )


def test_fresh_market_data_accepted(validator):

    now = datetime.now(timezone.utc)

    snapshot = MarketPriceSnapshot(
        symbol="NSE_TEST",
        price=Decimal("200"),
        timestamp=now,
    )

    assert validator.validate(
        snapshot,
        now=now,
    ) == Decimal("200")


def test_stale_market_data_rejected(validator):

    now = datetime.now(timezone.utc)

    snapshot = MarketPriceSnapshot(
        symbol="NSE_TEST",
        price=Decimal("200"),
        timestamp=now - timedelta(seconds=60),
    )

    with pytest.raises(
        MarketDataValidationError,
        match="MARKET_DATA_STALE",
    ):
        validator.validate(snapshot, now=now)


def test_future_market_data_rejected(validator):

    now = datetime.now(timezone.utc)

    snapshot = MarketPriceSnapshot(
        symbol="NSE_TEST",
        price=Decimal("200"),
        timestamp=now + timedelta(seconds=10),
    )

    with pytest.raises(
        MarketDataValidationError,
        match="MARKET_DATA_FROM_FUTURE",
    ):
        validator.validate(snapshot, now=now)


def test_zero_price_rejected(validator):

    now = datetime.now(timezone.utc)

    snapshot = MarketPriceSnapshot(
        symbol="NSE_TEST",
        price=Decimal("0"),
        timestamp=now,
    )

    with pytest.raises(
        MarketDataValidationError,
        match="MARKET_PRICE_NOT_POSITIVE",
    ):
        validator.validate(snapshot, now=now)


def test_negative_price_rejected(validator):

    now = datetime.now(timezone.utc)

    snapshot = MarketPriceSnapshot(
        symbol="NSE_TEST",
        price=Decimal("-10"),
        timestamp=now,
    )

    with pytest.raises(
        MarketDataValidationError,
        match="MARKET_PRICE_NOT_POSITIVE",
    ):
        validator.validate(snapshot, now=now)


def test_nan_price_rejected(validator):

    now = datetime.now(timezone.utc)

    snapshot = MarketPriceSnapshot(
        symbol="NSE_TEST",
        price=Decimal("NaN"),
        timestamp=now,
    )

    with pytest.raises(
        MarketDataValidationError,
        match="MARKET_PRICE_NOT_FINITE",
    ):
        validator.validate(snapshot, now=now)


def test_naive_timestamp_rejected(validator):

    snapshot = MarketPriceSnapshot(
        symbol="NSE_TEST",
        price=Decimal("200"),
        timestamp=datetime.now(),
    )

    with pytest.raises(
        MarketDataValidationError,
        match="MARKET_TIMESTAMP_TIMEZONE_REQUIRED",
    ):
        validator.validate(snapshot)


def test_empty_symbol_rejected(validator):

    snapshot = MarketPriceSnapshot(
        symbol="",
        price=Decimal("200"),
        timestamp=datetime.now(timezone.utc),
    )

    with pytest.raises(
        MarketDataValidationError,
        match="MARKET_SYMBOL_REQUIRED",
    ):
        validator.validate(snapshot)