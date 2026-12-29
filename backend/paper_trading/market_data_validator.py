from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal


class MarketDataValidationError(Exception):
    """Raised when market data is invalid or stale."""


@dataclass(frozen=True)
class MarketPriceSnapshot:
    symbol: str
    price: Decimal
    timestamp: datetime
    source: str = "SIMULATED"
    instrument_key: str | None = None


class MarketDataValidator:
    """
    Validate paper-trading market snapshots.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        max_age_seconds: int = 30,
        max_future_seconds: int = 2,
    ):
        self.max_age = timedelta(
            seconds=max_age_seconds
        )
        self.max_future = timedelta(
            seconds=max_future_seconds
        )

    def validate(
        self,
        snapshot: MarketPriceSnapshot,
        now: datetime | None = None,
    ) -> Decimal:

        if not snapshot.symbol.strip():
            raise MarketDataValidationError(
                "MARKET_SYMBOL_REQUIRED"
            )

        if not snapshot.price.is_finite():
            raise MarketDataValidationError(
                "MARKET_PRICE_NOT_FINITE"
            )

        if snapshot.price <= 0:
            raise MarketDataValidationError(
                "MARKET_PRICE_NOT_POSITIVE"
            )

        if snapshot.timestamp.tzinfo is None:
            raise MarketDataValidationError(
                "MARKET_TIMESTAMP_TIMEZONE_REQUIRED"
            )

        current_time = now or datetime.now(timezone.utc)

        if current_time.tzinfo is None:
            raise MarketDataValidationError(
                "CURRENT_TIME_TIMEZONE_REQUIRED"
            )

        age = (
            current_time.astimezone(timezone.utc)
            - snapshot.timestamp.astimezone(timezone.utc)
        )

        if age > self.max_age:
            raise MarketDataValidationError(
                "MARKET_DATA_STALE"
            )

        if age < -self.max_future:
            raise MarketDataValidationError(
                "MARKET_DATA_FROM_FUTURE"
            )

        return snapshot.price

    def validate_instrument(
        self,
        snapshot: MarketPriceSnapshot,
        expected_instrument_key: str,
    ) -> Decimal:
        """
        Require exact instrument-key identity.
        """
        price = self.validate(snapshot)

        if not expected_instrument_key.strip():
            raise MarketDataValidationError(
                "EXPECTED_INSTRUMENT_KEY_REQUIRED"
            )

        if snapshot.instrument_key is None:
            raise MarketDataValidationError(
                "SNAPSHOT_INSTRUMENT_KEY_MISSING"
            )

        if snapshot.instrument_key != expected_instrument_key:
            raise MarketDataValidationError(
                "SNAPSHOT_INSTRUMENT_KEY_MISMATCH"
            )

        return price