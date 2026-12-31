import base64
from ipaddress import ip_address
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock
from typing import Any

import httpx
from pydantic import SecretStr

from backend.core.config import Settings
from backend.brokers.totp import generate_totp


class AngelOneError(Exception):
    """Raised when SmartAPI cannot be used safely."""


@dataclass(frozen=True)
class AngelOneSession:
    client_code: str
    access_token: str
    refresh_token: str
    feed_token: str
    expires_at: datetime


class AngelOneClient:
    """SmartAPI authentication and read-only account/market-data adapter."""

    BASE_URL = "https://apiconnect.angelone.in"
    LOGIN_PATH = "/rest/auth/angelbroking/user/v1/loginByPassword"
    PROFILE_PATH = "/rest/secure/angelbroking/user/v1/getProfile"
    RMS_PATH = "/rest/secure/angelbroking/user/v1/getRMS"
    POSITIONS_PATH = "/rest/secure/angelbroking/order/v1/getPosition"
    LTP_PATH = "/rest/secure/angelbroking/order/v1/getLtpData"
    CANDLE_PATH = "/rest/secure/angelbroking/historical/v1/getCandleData"
    ORDER_BOOK_PATH = "/rest/secure/angelbroking/order/v1/getOrderBook"
    SEARCH_SCRIP_PATH = "/rest/secure/angelbroking/order/v1/searchScrip"
    ACCESS_TOKEN_SAFETY_SECONDS = 30
    CANDLE_INTERVALS = frozenset(
        {
            "ONE_MINUTE",
            "THREE_MINUTE",
            "FIVE_MINUTE",
            "TEN_MINUTE",
            "FIFTEEN_MINUTE",
            "THIRTY_MINUTE",
            "ONE_HOUR",
            "ONE_DAY",
        }
    )

    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = Lock()
        self._session: AngelOneSession | None = None

    @property
    def configured(self) -> bool:
        api_key = self.settings.angelone_api_key
        if not isinstance(api_key, SecretStr) or not api_key.get_secret_value():
            return False
        if not all(
            isinstance(value, str) and bool(value.strip())
            for value in (
                self.settings.angelone_client_local_ip,
                self.settings.angelone_client_public_ip,
                self.settings.angelone_mac_address,
            )
        ):
            return False
        try:
            ip_address(self.settings.angelone_client_local_ip or "")
            ip_address(self.settings.angelone_client_public_ip or "")
        except ValueError:
            return False
        return bool(
            re.fullmatch(
                r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}",
                self.settings.angelone_mac_address or "",
            )
        )

    @property
    def connected(self) -> bool:
        with self._lock:
            return bool(
                self._session
                and self._session.expires_at
                > datetime.now(timezone.utc)
            )

    @property
    def automatic_login_configured(self) -> bool:
        return bool(
            self.configured
            and self.settings.angelone_client_code
            and self.settings.angelone_client_code.strip()
            and self.settings.angelone_pin
            and self.settings.angelone_pin.get_secret_value()
            and self.settings.angelone_totp_secret
            and self.settings.angelone_totp_secret.get_secret_value()
        )

    def login(
        self,
        *,
        client_code: str,
        pin: str,
        totp: str,
    ) -> None:
        if not self.configured:
            raise AngelOneError("ANGELONE_NOT_CONFIGURED")
        if (
            not isinstance(client_code, str)
            or not isinstance(pin, str)
            or not isinstance(totp, str)
            or not client_code.strip()
            or not pin
            or len(pin) > 32
            or not totp.isascii()
            or not totp.isdigit()
            or len(totp) != 6
        ):
            raise AngelOneError("ANGELONE_LOGIN_INPUT_INVALID")

        self.disconnect()
        payload = self._request_json(
            "POST",
            self.LOGIN_PATH,
            json_body={
                "clientcode": client_code.strip(),
                "password": pin,
                "totp": totp,
            },
            authenticated=False,
        )
        data = payload.get("data")
        if payload.get("status") is not True or not isinstance(data, dict):
            raise AngelOneError("ANGELONE_LOGIN_REJECTED")

        access_token = data.get("jwtToken")
        refresh_token = data.get("refreshToken")
        feed_token = data.get("feedToken")
        if not all(
            isinstance(value, str) and value.strip()
            for value in (access_token, refresh_token, feed_token)
        ):
            raise AngelOneError("ANGELONE_LOGIN_RESPONSE_INVALID")

        expires_at = self._jwt_expiry(access_token)
        with self._lock:
            self._session = AngelOneSession(
                client_code=client_code.strip(),
                access_token=access_token,
                refresh_token=refresh_token,
                feed_token=feed_token,
                expires_at=expires_at,
            )

    def websocket_credentials(self) -> tuple[str, str, str, str]:
        session = self._current_session()
        api_key = self.settings.angelone_api_key
        if not isinstance(api_key, SecretStr) or not api_key.get_secret_value():
            raise AngelOneError("ANGELONE_NOT_CONFIGURED")
        return (
            session.access_token,
            api_key.get_secret_value(),
            session.client_code,
            session.feed_token,
        )

    def login_from_settings(self) -> None:
        if not self.automatic_login_configured:
            raise AngelOneError("ANGELONE_AUTO_LOGIN_NOT_CONFIGURED")

        try:
            totp = generate_totp(
                self.settings.angelone_totp_secret.get_secret_value()
            )
        except ValueError:
            raise AngelOneError("ANGELONE_TOTP_SECRET_INVALID") from None

        self.login(
            client_code=self.settings.angelone_client_code or "",
            pin=self.settings.angelone_pin.get_secret_value(),
            totp=totp,
        )

    def get_profile(self) -> dict[str, Any]:
        session = self._current_session()
        payload = self._request_json(
            "GET",
            self.PROFILE_PATH,
            params=json.dumps({"refreshToken": session.refresh_token}),
            authenticated=True,
        )
        data = payload.get("data")
        if payload.get("status") is not True or not isinstance(data, dict):
            raise AngelOneError("ANGELONE_PROFILE_RESPONSE_INVALID")
        return data

    def get_funds(self) -> dict[str, Any]:
        payload = self._request_json(
            "GET",
            self.RMS_PATH,
            authenticated=True,
        )
        data = payload.get("data")
        if payload.get("status") is not True or not isinstance(data, dict):
            raise AngelOneError("ANGELONE_FUNDS_RESPONSE_INVALID")
        return data

    def get_positions(self) -> list[dict[str, Any]]:
        payload = self._request_json(
            "GET",
            self.POSITIONS_PATH,
            authenticated=True,
        )
        data = payload.get("data")
        if payload.get("status") is True and data is None:
            return []
        if (
            payload.get("status") is not True
            or not isinstance(data, list)
            or any(not isinstance(position, dict) for position in data)
        ):
            raise AngelOneError("ANGELONE_POSITIONS_RESPONSE_INVALID")
        return data

    def get_order_book(self) -> list[dict[str, Any]]:
        payload = self._request_json(
            "GET",
            self.ORDER_BOOK_PATH,
            authenticated=True,
        )
        data = payload.get("data")
        if payload.get("status") is True and data is None:
            return []
        if (
            payload.get("status") is not True
            or not isinstance(data, list)
            or any(not isinstance(order, dict) for order in data)
        ):
            raise AngelOneError("ANGELONE_ORDER_BOOK_RESPONSE_INVALID")
        return data

    def search_scrip(
        self,
        *,
        exchange: str,
        search_text: str,
    ) -> list[dict[str, Any]]:
        if exchange != "NSE" or not search_text.strip():
            raise AngelOneError("ANGELONE_SEARCH_INPUT_INVALID")
        payload = self._request_json(
            "POST",
            self.SEARCH_SCRIP_PATH,
            json_body={
                "exchange": exchange,
                "searchscrip": search_text.strip(),
            },
            authenticated=True,
        )
        data = payload.get("data")
        if (
            payload.get("status") is not True
            or not isinstance(data, list)
            or any(not isinstance(instrument, dict) for instrument in data)
        ):
            raise AngelOneError("ANGELONE_SEARCH_RESPONSE_INVALID")
        return data

    def get_ltp(
        self,
        *,
        exchange: str,
        symbol: str,
        symbol_token: str,
    ) -> dict[str, Any]:
        if (
            exchange != "NSE"
            or not symbol.strip()
            or not re.fullmatch(r"\d+", symbol_token)
        ):
            raise AngelOneError("ANGELONE_QUOTE_INPUT_INVALID")
        payload = self._request_json(
            "POST",
            self.LTP_PATH,
            json_body={
                "exchange": exchange,
                "tradingsymbol": symbol.strip(),
                "symboltoken": symbol_token,
            },
            authenticated=True,
        )
        data = payload.get("data")
        if payload.get("status") is not True or not isinstance(data, dict):
            raise AngelOneError("ANGELONE_QUOTE_RESPONSE_INVALID")
        return data

    def get_candles(
        self,
        *,
        exchange: str,
        symbol_token: str,
        interval: str,
        from_date: str,
        to_date: str,
    ) -> list[list[Any]]:
        if (
            exchange != "NSE"
            or not re.fullmatch(r"\d+", symbol_token)
            or interval not in self.CANDLE_INTERVALS
            or not self._valid_candle_range(from_date, to_date)
        ):
            raise AngelOneError("ANGELONE_CANDLE_INPUT_INVALID")
        payload = self._request_json(
            "POST",
            self.CANDLE_PATH,
            json_body={
                "exchange": exchange,
                "symboltoken": symbol_token,
                "interval": interval,
                "fromdate": from_date,
                "todate": to_date,
            },
            authenticated=True,
        )
        data = payload.get("data")
        if (
            payload.get("status") is not True
            or not isinstance(data, list)
            or any(not isinstance(candle, list) for candle in data)
        ):
            raise AngelOneError("ANGELONE_CANDLE_RESPONSE_INVALID")
        return data

    @staticmethod
    def _valid_candle_range(from_date: str, to_date: str) -> bool:
        date_format = "%Y-%m-%d %H:%M"
        try:
            start = datetime.strptime(from_date, date_format)
            end = datetime.strptime(to_date, date_format)
        except (TypeError, ValueError):
            return False
        return start < end

    def disconnect(self) -> None:
        with self._lock:
            self._session = None

    def _current_session(self) -> AngelOneSession:
        with self._lock:
            session = self._session
            if (
                session is None
                or session.expires_at <= datetime.now(timezone.utc)
            ):
                self._session = None
                raise AngelOneError("ANGELONE_NOT_CONNECTED")
            return session

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, str] | None = None,
        params: dict[str, str] | str | None = None,
        authenticated: bool,
    ) -> dict[str, Any]:
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-PrivateKey": (
                self.settings.angelone_api_key.get_secret_value()
                if self.settings.angelone_api_key
                else ""
            ),
            "X-UserType": "USER",
            "X-SourceID": "WEB",
            "X-ClientLocalIP": (
                self.settings.angelone_client_local_ip or ""
            ),
            "X-ClientPublicIP": (
                self.settings.angelone_client_public_ip or ""
            ),
            "X-MACAddress": self.settings.angelone_mac_address or "",
        }
        if authenticated:
            headers["Authorization"] = (
                f"Bearer {self._current_session().access_token}"
            )

        try:
            with httpx.Client(timeout=10.0) as client:
                response = client.request(
                    method,
                    f"{self.BASE_URL}{path}",
                    headers=headers,
                    json=json_body,
                    params=params,
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError):
            raise AngelOneError("ANGELONE_REQUEST_FAILED") from None

        if not isinstance(payload, dict):
            raise AngelOneError("ANGELONE_RESPONSE_INVALID")
        return payload

    @classmethod
    def _jwt_expiry(cls, token: str) -> datetime:
        try:
            encoded_payload = token.split(".")[1]
            padded = encoded_payload + "=" * (-len(encoded_payload) % 4)
            claims = json.loads(
                base64.urlsafe_b64decode(padded.encode("ascii"))
            )
            expiry = int(claims["exp"])
            expires_at = datetime.fromtimestamp(expiry, tz=timezone.utc)
        except (IndexError, KeyError, TypeError, ValueError, OverflowError):
            raise AngelOneError("ANGELONE_TOKEN_EXPIRY_INVALID") from None

        minimum_expiry = datetime.now(timezone.utc).timestamp() + (
            cls.ACCESS_TOKEN_SAFETY_SECONDS
        )
        if expires_at.timestamp() <= minimum_expiry:
            raise AngelOneError("ANGELONE_TOKEN_EXPIRED")
        return expires_at
