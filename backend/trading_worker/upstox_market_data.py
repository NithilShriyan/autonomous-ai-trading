from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

import httpx

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
    MarketDataValidator,
)


class UpstoxMarketDataError(Exception):
    """Raised when Upstox market data cannot be validated."""


class UpstoxMarketDataProvider:
    """
    Authenticated, read-only Upstox quote provider.

    PAPER TRADING ONLY.
    """

    BASE_URL = "https://api.upstox.com/v2"

    def __init__(
        self,
        access_token: str,
        timeout_seconds: float = 10.0,
    ):
        if not access_token.strip():
            raise ValueError("UPSTOX_ACCESS_TOKEN_REQUIRED")

        self.access_token = access_token
        self.timeout_seconds = timeout_seconds
        self.validator = MarketDataValidator()

    def get_snapshot(
        self,
        instrument_key: str,
        symbol: str,
    ) -> MarketPriceSnapshot:

        if not instrument_key.strip():
            raise UpstoxMarketDataError(
                "INSTRUMENT_KEY_REQUIRED"
            )

        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
        }

        try:
            with httpx.Client(
                timeout=self.timeout_seconds
            ) as client:
                response = client.get(
                    f"{self.BASE_URL}/market-quote/ltp",
                    headers=headers,
                    params={
                        "instrument_key": instrument_key
                    },
                )

                response.raise_for_status()
                payload = response.json()

        except (httpx.HTTPError, ValueError) as exc:
            raise UpstoxMarketDataError(
                "UPSTOX_QUOTE_REQUEST_FAILED"
            ) from exc

        if payload.get("status") != "success":
            raise UpstoxMarketDataError(
                "UPSTOX_QUOTE_STATUS_INVALID"
            )

        data = payload.get("data")

        if not isinstance(data, dict):
            raise UpstoxMarketDataError(
                "UPSTOX_QUOTE_DATA_INVALID"
            )

        quote = data.get(instrument_key)

        if not isinstance(quote, dict):
            raise UpstoxMarketDataError(
                "UPSTOX_INSTRUMENT_NOT_FOUND"
            )

        try:
            price = Decimal(
                str(quote["last_price"])
            )
        except (
            KeyError,
            ValueError,
            TypeError,
            InvalidOperation,
        ) as exc:
            raise UpstoxMarketDataError(
                "UPSTOX_PRICE_INVALID"
            ) from exc

        timestamp_ms = quote.get("last_trade_time")

        if timestamp_ms is None:
            raise UpstoxMarketDataError(
                "UPSTOX_EXCHANGE_TIMESTAMP_REQUIRED"
            )

        try:
            timestamp = datetime.fromtimestamp(
                int(timestamp_ms) / 1000,
                tz=timezone.utc,
            )
        except (ValueError, TypeError, OverflowError) as exc:
            raise UpstoxMarketDataError(
                "UPSTOX_TIMESTAMP_INVALID"
            ) from exc

        snapshot = MarketPriceSnapshot(
            symbol=symbol,
            price=price,
            timestamp=timestamp,
            source="UPSTOX",
            instrument_key=instrument_key,
        )

        self.validator.validate_instrument(
            snapshot,
            expected_instrument_key=instrument_key,
        )

        return snapshot