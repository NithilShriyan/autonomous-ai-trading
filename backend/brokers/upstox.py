from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from dataclasses import dataclass
from math import isfinite
from threading import Lock
from urllib.parse import urlencode
import secrets

import httpx
import pandas as pd

from backend.core.config import Settings
from backend.market_data.models import Timeframe
from backend.paper_trading.upstox_candle_provider import (
    UpstoxCandleProvider,
)
from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
)
from backend.trading_worker.upstox_market_data import (
    UpstoxMarketDataProvider,
)


class UpstoxError(Exception):
    """Raised when an Upstox request cannot be completed safely."""


class UpstoxOrderRejected(UpstoxError):
    """Raised when Upstox definitively rejects an order request."""


class UpstoxOrderOutcomeUnknown(UpstoxError):
    """Raised when an order may have reached Upstox but is unconfirmed."""


@dataclass(frozen=True)
class UpstoxFundsSnapshot:
    available_to_trade: Decimal
    cash_available_to_trade: Decimal
    pledge_available_to_trade: Decimal
    fetched_at: datetime


@dataclass(frozen=True)
class UpstoxOrderDetails:
    order_id: str
    status: str
    quantity: int
    filled_quantity: int
    pending_quantity: int
    average_price: Decimal
    instrument_key: str
    side: str
    product: str
    status_message: str | None


class UpstoxClient:
    AUTH_URL = "https://api.upstox.com/v2/login/authorization/dialog"
    TOKEN_URL = "https://api.upstox.com/v2/login/authorization/token"
    BASE_URL = "https://api.upstox.com/v2"
    ORDER_URL = "https://api-hft.upstox.com/v3/order/place"
    CANCEL_ORDER_URL = "https://api-hft.upstox.com/v3/order/cancel"
    OAUTH_STATE_TTL = timedelta(minutes=5)

    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = Lock()
        self._oauth_state: str | None = None
        self._oauth_state_created_at: datetime | None = None
        self._access_token: str | None = None
        self._token_expires_at: datetime | None = None

    @property
    def configured(self) -> bool:
        return bool(
            self.settings.upstox_client_id
            and self.settings.upstox_client_id.strip()
            and self.settings.upstox_client_secret
            and self.settings.upstox_client_secret.strip()
            and self.settings.upstox_redirect_uri.strip()
        )

    @property
    def connected(self) -> bool:
        with self._lock:
            return bool(
                self._access_token
                and self._token_expires_at
                and self._token_expires_at > datetime.now(timezone.utc)
            )

    @property
    def live_orders_ready(self) -> bool:
        return bool(
            self.settings.trading_mode == "LIVE"
            and self.settings.live_trading_enabled
            and self.settings.app_admin_token
            and self.settings.app_admin_token.strip()
            and self.configured
        )

    def create_authorization_url(self) -> tuple[str, str]:
        if not self.configured:
            raise UpstoxError("UPSTOX_OAUTH_NOT_CONFIGURED")

        state = secrets.token_urlsafe(32)
        with self._lock:
            self._oauth_state = state
            self._oauth_state_created_at = datetime.now(timezone.utc)

        query = urlencode(
            {
                "response_type": "code",
                "client_id": self.settings.upstox_client_id,
                "redirect_uri": self.settings.upstox_redirect_uri,
                "state": state,
            }
        )
        return f"{self.AUTH_URL}?{query}", state

    def exchange_authorization_code(
        self,
        code: str,
        state: str,
        state_cookie: str | None,
    ) -> None:
        if not code.strip() or not state.strip():
            raise UpstoxError("UPSTOX_OAUTH_CALLBACK_INVALID")

        now = datetime.now(timezone.utc)
        with self._lock:
            expected_state = self._oauth_state
            created_at = self._oauth_state_created_at
            self._oauth_state = None
            self._oauth_state_created_at = None

        if (
            expected_state is None
            or created_at is None
            or now - created_at > self.OAUTH_STATE_TTL
            or state_cookie is None
            or not secrets.compare_digest(state, expected_state)
            or not secrets.compare_digest(state_cookie, expected_state)
        ):
            raise UpstoxError("UPSTOX_OAUTH_STATE_INVALID")

        try:
            with httpx.Client(timeout=10.0) as client:
                response = client.post(
                    self.TOKEN_URL,
                    headers={
                        "Accept": "application/json",
                        "Content-Type": (
                            "application/x-www-form-urlencoded"
                        ),
                    },
                    data={
                        "code": code,
                        "client_id": self.settings.upstox_client_id,
                        "client_secret": (
                            self.settings.upstox_client_secret
                        ),
                        "redirect_uri": self.settings.upstox_redirect_uri,
                        "grant_type": "authorization_code",
                    },
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise UpstoxError("UPSTOX_TOKEN_EXCHANGE_FAILED") from exc

        if not isinstance(payload, dict):
            raise UpstoxError("UPSTOX_TOKEN_RESPONSE_INVALID")

        access_token = payload.get("access_token")
        if not isinstance(access_token, str) or not access_token.strip():
            raise UpstoxError("UPSTOX_TOKEN_RESPONSE_INVALID")

        expires_in = payload.get("expires_in", 20 * 60 * 60)
        try:
            token_lifetime = max(60, min(int(expires_in), 24 * 60 * 60))
        except (ValueError, TypeError, OverflowError) as exc:
            raise UpstoxError("UPSTOX_TOKEN_EXPIRY_INVALID") from exc

        with self._lock:
            self._access_token = access_token
            self._token_expires_at = now + timedelta(
                seconds=token_lifetime
            )

    def access_token(self) -> str:
        with self._lock:
            if (
                self._access_token is None
                or self._token_expires_at is None
                or self._token_expires_at <= datetime.now(timezone.utc)
            ):
                self._access_token = None
                self._token_expires_at = None
                raise UpstoxError("UPSTOX_NOT_CONNECTED")
            return self._access_token

    def disconnect(self) -> None:
        with self._lock:
            self._access_token = None
            self._token_expires_at = None

    def get_profile(self) -> dict:
        payload = self._get_json(f"{self.BASE_URL}/user/profile")
        data = payload.get("data")
        if payload.get("status") != "success" or not isinstance(data, dict):
            raise UpstoxError("UPSTOX_PROFILE_RESPONSE_INVALID")
        return data

    def get_funds(self) -> UpstoxFundsSnapshot:
        payload = self._get_json(
            "https://api.upstox.com/v3/user/get-funds-and-margin",
            extra_headers={"Api-Version": "3.0"},
        )
        data = payload.get("data")
        available = (
            data.get("available_to_trade")
            if isinstance(data, dict)
            else None
        )
        cash = (
            available.get("cash_available_to_trade")
            if isinstance(available, dict)
            else None
        )
        pledge = (
            available.get("pledge_available_to_trade")
            if isinstance(available, dict)
            else None
        )
        if (
            payload.get("status") != "success"
            or not isinstance(available, dict)
            or not isinstance(cash, dict)
            or not isinstance(pledge, dict)
        ):
            raise UpstoxError("UPSTOX_FUNDS_RESPONSE_INVALID")

        def amount(container: dict, key: str) -> Decimal:
            try:
                value = Decimal(str(container[key]))
            except (KeyError, InvalidOperation, TypeError, ValueError) as exc:
                raise UpstoxError(
                    "UPSTOX_FUNDS_RESPONSE_INVALID"
                ) from exc
            if not value.is_finite() or value < 0:
                raise UpstoxError("UPSTOX_FUNDS_RESPONSE_INVALID")
            return value

        return UpstoxFundsSnapshot(
            available_to_trade=amount(available, "total"),
            cash_available_to_trade=amount(cash, "total"),
            pledge_available_to_trade=amount(pledge, "total"),
            fetched_at=datetime.now(timezone.utc),
        )

    def get_quote(
        self,
        instrument_key: str,
        symbol: str,
    ) -> MarketPriceSnapshot:
        return UpstoxMarketDataProvider(
            access_token=self.access_token()
        ).get_snapshot(
            instrument_key=instrument_key,
            symbol=symbol,
        )

    def get_historical_data(
        self,
        instrument_key: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        return UpstoxCandleProvider(
            access_token=self.access_token()
        ).get_historical_data(
            instrument=instrument_key,
            timeframe=timeframe,
            start=start,
            end=end,
        )

    def get_holdings(self) -> list[dict]:
        payload = self._get_json(
            f"{self.BASE_URL}/portfolio/long-term-holdings"
        )
        data = payload.get("data")
        if payload.get("status") != "success" or not isinstance(data, list):
            raise UpstoxError("UPSTOX_HOLDINGS_RESPONSE_INVALID")
        return [holding for holding in data if isinstance(holding, dict)]

    def get_positions(self) -> list[dict]:
        payload = self._get_json(
            f"{self.BASE_URL}/portfolio/short-term-positions"
        )
        data = payload.get("data")
        if (
            payload.get("status") != "success"
            or not isinstance(data, list)
            or any(not isinstance(position, dict) for position in data)
        ):
            raise UpstoxError("UPSTOX_POSITIONS_RESPONSE_INVALID")
        return data

    def get_order_details(self, order_id: str) -> UpstoxOrderDetails:
        if not isinstance(order_id, str) or not order_id.strip():
            raise UpstoxError("UPSTOX_ORDER_ID_REQUIRED")

        payload = self._get_json(
            f"{self.BASE_URL}/order/details",
            params={"order_id": order_id},
        )
        data = payload.get("data")
        if payload.get("status") != "success" or not isinstance(data, dict):
            raise UpstoxError("UPSTOX_ORDER_DETAILS_RESPONSE_INVALID")

        try:
            returned_order_id = data["order_id"]
            status = data["status"]
            quantity = int(data["quantity"])
            filled_quantity = int(data["filled_quantity"])
            pending_quantity = int(data["pending_quantity"])
            average_price = Decimal(str(data.get("average_price") or 0))
            instrument_key = data["instrument_token"]
            side = data["transaction_type"]
            product = data["product"]
            status_message = data.get("status_message")
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            raise UpstoxError(
                "UPSTOX_ORDER_DETAILS_RESPONSE_INVALID"
            ) from exc

        if (
            returned_order_id != order_id
            or not isinstance(status, str)
            or not status.strip()
            or quantity < 1
            or filled_quantity < 0
            or pending_quantity < 0
            or filled_quantity + pending_quantity > quantity
            or not average_price.is_finite()
            or average_price < 0
            or not isinstance(instrument_key, str)
            or not isinstance(side, str)
            or side not in {"BUY", "SELL"}
            or not isinstance(product, str)
            or (
                status_message is not None
                and not isinstance(status_message, str)
            )
        ):
            raise UpstoxError("UPSTOX_ORDER_DETAILS_RESPONSE_INVALID")

        return UpstoxOrderDetails(
            order_id=order_id,
            status=status.strip().upper(),
            quantity=quantity,
            filled_quantity=filled_quantity,
            pending_quantity=pending_quantity,
            average_price=average_price,
            instrument_key=instrument_key,
            side=side,
            product=product,
            status_message=status_message,
        )

    def cancel_order(self, order_id: str) -> str:
        if not isinstance(order_id, str) or not order_id.strip():
            raise UpstoxError("UPSTOX_ORDER_ID_REQUIRED")
        try:
            with httpx.Client(timeout=10.0) as client:
                response = client.delete(
                    self.CANCEL_ORDER_URL,
                    headers={
                        "Authorization": f"Bearer {self.access_token()}",
                        "Accept": "application/json",
                    },
                    params={"order_id": order_id},
                )
        except httpx.HTTPError as exc:
            raise UpstoxOrderOutcomeUnknown(
                "UPSTOX_CANCEL_OUTCOME_UNKNOWN"
            ) from exc

        if 400 <= response.status_code < 500:
            raise UpstoxOrderRejected("UPSTOX_CANCEL_REJECTED")
        if response.status_code >= 500:
            raise UpstoxOrderOutcomeUnknown(
                "UPSTOX_CANCEL_OUTCOME_UNKNOWN"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise UpstoxOrderOutcomeUnknown(
                "UPSTOX_CANCEL_OUTCOME_UNKNOWN"
            ) from exc

        if not isinstance(payload, dict):
            raise UpstoxOrderOutcomeUnknown(
                "UPSTOX_CANCEL_OUTCOME_UNKNOWN"
            )
        data = payload.get("data")
        returned_order_id = (
            data.get("order_id") if isinstance(data, dict) else None
        )
        if (
            payload.get("status") != "success"
            or returned_order_id != order_id
        ):
            raise UpstoxOrderOutcomeUnknown(
                "UPSTOX_CANCEL_OUTCOME_UNKNOWN"
            )
        return order_id

    def place_limit_order(
        self,
        *,
        approval_id: str,
        instrument_key: str,
        side: str,
        quantity: int,
        limit_price: float,
    ) -> str:
        if not self.live_orders_ready:
            raise UpstoxError("LIVE_ORDER_SUBMISSION_DISABLED")
        if (
            not isinstance(approval_id, str)
            or not approval_id.strip()
            or not isinstance(instrument_key, str)
            or not instrument_key.startswith("NSE_EQ|")
            or not isinstance(side, str)
            or side not in {"BUY", "SELL"}
            or not isinstance(quantity, int)
            or isinstance(quantity, bool)
            or quantity < 1
            or not isinstance(limit_price, (int, float))
            or isinstance(limit_price, bool)
            or not isfinite(limit_price)
            or limit_price <= 0
            or (
                Decimal(str(limit_price)) * quantity
                > Decimal(str(self.settings.max_live_order_value))
            )
        ):
            raise UpstoxError("LIVE_ORDER_REQUEST_INVALID")

        body = {
            "quantity": quantity,
            "product": "I",
            "validity": "DAY",
            "price": limit_price,
            "tag": approval_id[:40],
            "instrument_token": instrument_key,
            "order_type": "LIMIT",
            "transaction_type": side,
            "disclosed_quantity": 0,
            "trigger_price": 0,
            "is_amo": False,
            "slice": False,
            "market_protection": -1,
        }

        try:
            with httpx.Client(timeout=10.0) as client:
                response = client.post(
                    self.ORDER_URL,
                    headers={
                        "Authorization": f"Bearer {self.access_token()}",
                        "Accept": "application/json",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
        except httpx.HTTPError as exc:
            raise UpstoxOrderOutcomeUnknown(
                "UPSTOX_ORDER_OUTCOME_UNKNOWN"
            ) from exc

        if 400 <= response.status_code < 500:
            raise UpstoxOrderRejected("UPSTOX_ORDER_REJECTED")

        if response.status_code >= 500:
            raise UpstoxOrderOutcomeUnknown(
                "UPSTOX_ORDER_OUTCOME_UNKNOWN"
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise UpstoxOrderOutcomeUnknown(
                "UPSTOX_ORDER_OUTCOME_UNKNOWN"
            ) from exc

        if not isinstance(payload, dict):
            raise UpstoxOrderOutcomeUnknown(
                "UPSTOX_ORDER_OUTCOME_UNKNOWN"
            )

        data = payload.get("data")
        order_ids = data.get("order_ids") if isinstance(data, dict) else None
        if payload.get("status") != "success":
            raise UpstoxOrderRejected("UPSTOX_ORDER_REJECTED")
        if (
            not isinstance(order_ids, list)
            or len(order_ids) != 1
            or not isinstance(order_ids[0], str)
            or not order_ids[0].strip()
        ):
            raise UpstoxOrderOutcomeUnknown(
                "UPSTOX_ORDER_RESPONSE_REQUIRES_RECONCILIATION"
            )

        return order_ids[0]

    def _get_json(
        self,
        url: str,
        extra_headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> dict:
        try:
            headers = {
                "Authorization": f"Bearer {self.access_token()}",
                "Accept": "application/json",
            }
            if extra_headers:
                headers.update(extra_headers)
            with httpx.Client(timeout=10.0) as client:
                response = client.get(
                    url,
                    headers=headers,
                    params=params,
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise UpstoxError("UPSTOX_REQUEST_FAILED") from exc

        if not isinstance(payload, dict):
            raise UpstoxError("UPSTOX_RESPONSE_INVALID")
        return payload
