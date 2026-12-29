import gzip
import json
from dataclasses import dataclass
from typing import Any

import httpx

from backend.trading_worker.nse_instrument_registry import (
    NSEInstrumentRecord,
)


class UpstoxInstrumentMasterError(Exception):
    """Raised when Upstox instrument data is invalid."""


@dataclass(frozen=True)
class UpstoxInstrumentMaster:
    records: dict[str, NSEInstrumentRecord]

    def get(self, instrument_key: str):
        return self.records.get(instrument_key)


class UpstoxInstrumentMasterProvider:
    """
    Load NSE cash instruments from Upstox reference data.

    READ ONLY.
    """

    URL = (
        "https://assets.upstox.com/market-quote/instruments/"
        "exchange/NSE.json.gz"
    )

    def download(self) -> UpstoxInstrumentMaster:
        try:
            with httpx.Client(timeout=30.0) as client:
                response = client.get(self.URL)
                response.raise_for_status()

                raw = gzip.decompress(response.content)
                payload = json.loads(raw)

        except (
            httpx.HTTPError,
            OSError,
            ValueError,
        ) as exc:
            raise UpstoxInstrumentMasterError(
                "INSTRUMENT_MASTER_DOWNLOAD_FAILED"
            ) from exc

        if not isinstance(payload, list):
            raise UpstoxInstrumentMasterError(
                "INVALID_INSTRUMENT_MASTER_FORMAT"
            )

        records: dict[str, NSEInstrumentRecord] = {}

        for item in payload:
            if not isinstance(item, dict):
                continue

            if item.get("segment") != "NSE_EQ":
                continue

            instrument_key = item.get("instrument_key")
            symbol = item.get("trading_symbol")

            if not instrument_key or not symbol:
                continue

            records[instrument_key] = NSEInstrumentRecord(
                symbol=symbol,
                instrument_key=instrument_key,
                exchange="NSE",
                segment="NSE_EQ",
                active=True,
            )

        if not records:
            raise UpstoxInstrumentMasterError(
                "NO_NSE_EQUITY_INSTRUMENTS"
            )

        return UpstoxInstrumentMaster(records=records)