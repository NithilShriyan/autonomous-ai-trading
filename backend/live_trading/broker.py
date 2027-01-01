import json
import logging
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable

import httpx

from backend.brokers.angelone import AngelOneClient, AngelOneError
from backend.core.config import Settings


log = logging.getLogger(__name__)
INSTRUMENT_MASTER_URL = (
    "https://margincalculator.angelone.in/OpenAPI_File/files/"
    "OpenAPIScripMaster.json"
)
ORDER_PATH = "/rest/secure/angelbroking/order/v1/placeOrder"
CANCEL_PATH = "/rest/secure/angelbroking/order/v1/cancelOrder"
ACTIVE_ORDER_STATUSES = {
    "open",
    "pending",
    "trigger pending",
    "validation pending",
    "put order req received",
    "modify pending",
    "cancel pending",
}


@dataclass(frozen=True)
class NSEEquityInstrument:
    symbol: str
    token: str
    tick_size: Decimal


class AngelOneLiveBroker:
    """Strict Angel One order adapter; ambiguous submissions are never retried."""

    def __init__(
        self,
        client: AngelOneClient,
        settings: Settings,
        *,
        http_client_factory=httpx.Client,
        authorization_check: Callable[[], bool] | None = None,
    ):
        self.client = client
        self.settings = settings
        self.http_client_factory = http_client_factory
        self.authorization_check = authorization_check or (lambda: False)

    def resolve_instruments(
        self,
        symbols: list[str],
        cache_dir: Path,
        cache_key: str,
    ) -> dict[str, NSEEquityInstrument]:
        if (
            not symbols
            or len(symbols) > 25
            or len(set(symbols)) != len(symbols)
            or any(not re.fullmatch(r"[A-Z0-9&._-]{1,30}", s) for s in symbols)
        ):
            raise AngelOneError("ANGELONE_SYMBOLS_INVALID")
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file = cache_dir / f"nse-instruments-{cache_key}.json"
        try:
            records = json.loads(cache_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            records = self._download_instruments()
            temporary = cache_file.with_suffix(".tmp")
            temporary.write_text(
                json.dumps(records),
                encoding="utf-8",
            )
            temporary.replace(cache_file)
        except (OSError, ValueError, TypeError):
            raise AngelOneError("ANGELONE_INSTRUMENT_CACHE_INVALID") from None

        if not isinstance(records, list):
            raise AngelOneError("ANGELONE_INSTRUMENT_MASTER_INVALID")
        resolved: dict[str, NSEEquityInstrument] = {}
        for symbol in symbols:
            matches = [
                row
                for row in records
                if isinstance(row, dict)
                and row.get("exch_seg") == "NSE"
                and row.get("instrumenttype") in {"", "EQ"}
                and isinstance(row.get("symbol"), str)
                and row["symbol"].endswith("-EQ")
                and row.get("symbol") == symbol
            ]
            if len(matches) != 1:
                raise AngelOneError("ANGELONE_INSTRUMENT_NOT_UNIQUE")
            row = matches[0]
            token = row.get("token")
            try:
                tick_size = Decimal(str(row["tick_size"])) / Decimal("100")
                lot_size = int(row["lotsize"])
            except (KeyError, InvalidOperation, TypeError, ValueError):
                raise AngelOneError(
                    "ANGELONE_INSTRUMENT_MASTER_INVALID"
                ) from None
            if (
                not isinstance(token, str)
                or not token.isdigit()
                or not tick_size.is_finite()
                or tick_size <= 0
                or lot_size != 1
            ):
                raise AngelOneError("ANGELONE_INSTRUMENT_MASTER_INVALID")
            resolved[symbol] = NSEEquityInstrument(
                symbol=symbol,
                token=token,
                tick_size=tick_size,
            )
        return resolved

    def get_positions(self) -> list[dict[str, Any]]:
        return self.client.get_positions()

    def get_order_book(self) -> list[dict[str, Any]]:
        return self.client.get_order_book()

    def available_cash(self) -> Decimal:
        funds = self.client.get_funds()
        try:
            cash = Decimal(str(funds["availablecash"]))
        except (KeyError, InvalidOperation, TypeError, ValueError):
            raise AngelOneError("ANGELONE_FUNDS_RESPONSE_INVALID") from None
        if not cash.is_finite() or cash < 0:
            raise AngelOneError("ANGELONE_FUNDS_RESPONSE_INVALID")
        return cash

    def place_limit(
        self,
        *,
        instrument: NSEEquityInstrument,
        side: str,
        quantity: int,
        price: Decimal,
        order_tag: str,
    ) -> str:
        return self._place(
            {
                "variety": "NORMAL",
                "tradingsymbol": instrument.symbol,
                "symboltoken": instrument.token,
                "transactiontype": side,
                "exchange": "NSE",
                "ordertype": "LIMIT",
                "producttype": "INTRADAY",
                "duration": "DAY",
                "price": str(price),
                "quantity": str(quantity),
                "squareoff": "0",
                "stoploss": "0",
                "ordertag": order_tag,
            },
            side=side,
            quantity=quantity,
            price=price,
        )

    def place_stop_limit(
        self,
        *,
        instrument: NSEEquityInstrument,
        quantity: int,
        trigger_price: Decimal,
        limit_price: Decimal,
        order_tag: str,
    ) -> str:
        self._ensure_live_enabled()
        if not self.settings.angelone_stop_order_schema_confirmed:
            raise AngelOneError("ANGELONE_STOP_ORDER_SCHEMA_NOT_CONFIRMED")
        if (
            not trigger_price.is_finite()
            or not limit_price.is_finite()
            or trigger_price <= 0
            or limit_price <= 0
            or limit_price >= trigger_price
        ):
            raise AngelOneError("ANGELONE_STOP_LIMIT_PRICE_INVALID")
        return self._place(
            {
                "variety": "STOPLOSS",
                "tradingsymbol": instrument.symbol,
                "symboltoken": instrument.token,
                "transactiontype": "SELL",
                "exchange": "NSE",
                "ordertype": "STOPLOSS_LIMIT",
                "producttype": "INTRADAY",
                "duration": "DAY",
                "price": str(limit_price),
                "triggerprice": str(trigger_price),
                "quantity": str(quantity),
                "squareoff": "0",
                "stoploss": "0",
                "ordertag": order_tag,
            },
            side="SELL",
            quantity=quantity,
            price=limit_price,
        )

    def cancel_order(self, order_id: str, variety: str) -> None:
        if (
            not isinstance(order_id, str)
            or not order_id.strip()
            or variety not in {"NORMAL", "STOPLOSS"}
        ):
            raise AngelOneError("ANGELONE_CANCEL_REQUEST_INVALID")
        payload = self.client._request_json(
            "POST",
            CANCEL_PATH,
            json_body={"variety": variety, "orderid": order_id},
            authenticated=True,
        )
        if payload.get("status") is not True:
            raise AngelOneError("ANGELONE_CANCEL_REJECTED")
        data = payload.get("data")
        if data is not None and not isinstance(data, dict):
            raise AngelOneError("ANGELONE_CANCEL_RESPONSE_INVALID")

    @staticmethod
    def _download_instruments() -> list[dict[str, Any]]:
        try:
            with httpx.Client(timeout=60.0, follow_redirects=True) as client:
                response = client.get(INSTRUMENT_MASTER_URL)
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError):
            raise AngelOneError("ANGELONE_INSTRUMENT_DOWNLOAD_FAILED") from None
        if (
            not isinstance(payload, list)
            or any(not isinstance(row, dict) for row in payload)
        ):
            raise AngelOneError("ANGELONE_INSTRUMENT_MASTER_INVALID")
        return payload

    def _place(
        self,
        payload: dict[str, str],
        *,
        side: str,
        quantity: int,
        price: Decimal,
    ) -> str:
        self._ensure_live_enabled()
        if not self.settings.angelone_order_tag_schema_confirmed:
            raise AngelOneError("ANGELONE_ORDER_TAG_SCHEMA_NOT_CONFIRMED")
        if (
            not re.fullmatch(r"AT[0-9a-f]{16}", payload["ordertag"])
            or side not in {"BUY", "SELL"}
            or isinstance(quantity, bool)
            or not isinstance(quantity, int)
            or quantity < 1
            or not price.is_finite()
            or price <= 0
            or (
                side == "BUY"
                and price * quantity
                > Decimal(str(self.settings.max_live_order_value))
            )
        ):
            raise AngelOneError("ANGELONE_ORDER_REQUEST_INVALID")
        try:
            response = self.client._request_json(
                "POST",
                ORDER_PATH,
                json_body=payload,
                authenticated=True,
            )
        except AngelOneError:
            raise AngelOneError("ANGELONE_ORDER_OUTCOME_UNKNOWN") from None
        if response.get("status") is False:
            raise AngelOneError("ANGELONE_ORDER_REJECTED")
        data = response.get("data")
        order_id = data.get("orderid") if isinstance(data, dict) else None
        if (
            response.get("status") is not True
            or not isinstance(order_id, str)
            or not order_id.strip()
        ):
            raise AngelOneError("ANGELONE_ORDER_OUTCOME_UNKNOWN")
        return order_id

    def _ensure_live_enabled(self) -> None:
        if not (
            self.settings.trading_mode == "AUTO"
            and self.settings.live_trading_enabled
            and self.settings.angelone_live_enabled
            and self.settings.broker == "angelone"
            and self.authorization_check()
        ):
            raise AngelOneError("LIVE_ORDER_SUBMISSION_DISABLED")
