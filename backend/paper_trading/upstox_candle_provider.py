from datetime import datetime
from urllib.parse import quote

import httpx
import pandas as pd

from backend.market_data.models import Timeframe
from backend.market_data.providers import MarketDataProvider
from backend.market_data.validator import validate_ohlcv


class UpstoxCandleProviderError(ValueError):
    """Raised when Upstox historical candles cannot be used."""


class UpstoxCandleProvider(MarketDataProvider):
    """Fetch authenticated Upstox V3 historical candles."""

    BASE_URL = "https://api.upstox.com/v3"

    TIMEFRAME_CONFIG = {
        Timeframe.MINUTE_5: ("minutes", "5", 31),
        Timeframe.MINUTE_15: ("minutes", "15", 31),
        Timeframe.HOUR_1: ("hours", "1", 92),
        Timeframe.DAY_1: ("days", "1", 3652),
    }

    def __init__(
        self,
        access_token: str,
        timeout_seconds: float = 20.0,
    ):
        if not access_token.strip():
            raise ValueError("UPSTOX_ACCESS_TOKEN_REQUIRED")
        self.access_token = access_token
        self.timeout_seconds = timeout_seconds

    def get_historical_data(
        self,
        instrument: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        if not instrument.strip():
            raise UpstoxCandleProviderError("INSTRUMENT_KEY_REQUIRED")
        if start.tzinfo is None or end.tzinfo is None:
            raise UpstoxCandleProviderError(
                "HISTORICAL_DATES_MUST_INCLUDE_TIMEZONE"
            )
        if start >= end:
            raise UpstoxCandleProviderError("INVALID_HISTORICAL_DATE_RANGE")
        if timeframe not in self.TIMEFRAME_CONFIG:
            raise UpstoxCandleProviderError("UNSUPPORTED_TIMEFRAME")

        unit, interval, max_days = (
            self.TIMEFRAME_CONFIG[timeframe]
        )
        requested_days = (end.date() - start.date()).days + 1
        if requested_days > max_days:
            raise UpstoxCandleProviderError(
                f"UPSTOX_HISTORY_RANGE_EXCEEDED:{max_days}_DAYS"
            )

        encoded_instrument = quote(instrument.strip(), safe="")
        url = (
            f"{self.BASE_URL}/historical-candle/"
            f"{encoded_instrument}/{unit}/{interval}/"
            f"{end.date().isoformat()}/{start.date().isoformat()}"
        )

        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.get(
                    url,
                    headers={
                        "Authorization": f"Bearer {self.access_token}",
                        "Accept": "application/json",
                    },
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise UpstoxCandleProviderError(
                "UPSTOX_HISTORICAL_REQUEST_FAILED"
            ) from exc

        if not isinstance(payload, dict) or payload.get("status") != "success":
            raise UpstoxCandleProviderError(
                "UPSTOX_HISTORICAL_RESPONSE_INVALID"
            )

        response_data = payload.get("data")
        candles = (
            response_data.get("candles")
            if isinstance(response_data, dict)
            else None
        )
        if not isinstance(candles, list) or not candles:
            raise UpstoxCandleProviderError(
                "UPSTOX_HISTORICAL_CANDLES_EMPTY"
            )

        rows = []
        for candle in candles:
            if not isinstance(candle, list) or len(candle) < 6:
                raise UpstoxCandleProviderError(
                    "UPSTOX_HISTORICAL_CANDLE_INVALID"
                )
            rows.append(
                {
                    "timestamp": candle[0],
                    "open": candle[1],
                    "high": candle[2],
                    "low": candle[3],
                    "close": candle[4],
                    "volume": candle[5],
                }
            )

        try:
            data = validate_ohlcv(pd.DataFrame(rows))
        except (TypeError, ValueError) as exc:
            raise UpstoxCandleProviderError(
                "UPSTOX_HISTORICAL_CANDLE_INVALID"
            ) from exc

        return validate_ohlcv(data)