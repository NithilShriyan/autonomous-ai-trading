import json
import logging
import ssl
import struct
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

import websocket

from backend.brokers.angelone import AngelOneClient, AngelOneError


log = logging.getLogger(__name__)
WEBSOCKET_URL = "wss://smartapisocket.angelone.in/smart-stream"
SNAP_QUOTE_MODE = 3
NSE_CASH_EXCHANGE_TYPE = 1


@dataclass(frozen=True)
class MarketTick:
    token: str
    price: Decimal
    exchange_time: datetime
    received_at: datetime


class AngelOneMarketFeed:
    """Verified-TLS SmartAPI v2 feed with exchange-timestamped NSE ticks."""

    def __init__(
        self,
        client: AngelOneClient,
        tokens: list[str],
        *,
        clock=lambda: datetime.now(timezone.utc),
        reconnect_delay_seconds: float = 1,
        max_reconnect_delay_seconds: float = 30,
    ):
        if not tokens or any(not token.isdigit() for token in tokens):
            raise ValueError("ANGELONE_FEED_TOKENS_INVALID")
        if len(set(tokens)) != len(tokens):
            raise ValueError("ANGELONE_FEED_TOKENS_DUPLICATE")
        self.client = client
        self.tokens = tokens
        self.clock = clock
        if (
            reconnect_delay_seconds <= 0
            or max_reconnect_delay_seconds < reconnect_delay_seconds
        ):
            raise ValueError("ANGELONE_FEED_RECONNECT_DELAY_INVALID")
        self.reconnect_delay_seconds = reconnect_delay_seconds
        self.max_reconnect_delay_seconds = max_reconnect_delay_seconds
        self._ticks: dict[str, MarketTick] = {}
        self._lock = threading.Lock()
        self._opened = threading.Event()
        self._closed = threading.Event()
        self._closed.set()
        self._stop_requested = threading.Event()
        self._error: str | None = None
        self._app: websocket.WebSocketApp | None = None
        self._thread: threading.Thread | None = None

    def start(self, timeout_seconds: float = 10) -> None:
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("ANGELONE_FEED_ALREADY_STARTED")
        self._stop_requested.clear()
        self._opened.clear()
        self._closed.set()
        self._error = None
        self._thread = threading.Thread(
            target=self._run,
            name="angelone-market-feed",
            daemon=True,
        )
        self._thread.start()
        if not self._opened.wait(timeout_seconds):
            self.stop()
            if self._error:
                raise AngelOneError("ANGELONE_FEED_CONNECTION_FAILED")
            raise AngelOneError("ANGELONE_FEED_CONNECT_TIMEOUT")

    def stop(self) -> None:
        self._stop_requested.set()
        if self._app is not None:
            self._app.close()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._closed.set()

    def quote(self, token: str, max_age_seconds: float = 5) -> MarketTick:
        with self._lock:
            tick = self._ticks.get(token)
        if tick is None:
            raise AngelOneError("ANGELONE_FEED_QUOTE_UNAVAILABLE")
        age = (self.clock() - tick.exchange_time).total_seconds()
        if age < -2 or age > max_age_seconds:
            raise AngelOneError("ANGELONE_FEED_QUOTE_STALE")
        if self._closed.is_set() or self._error:
            raise AngelOneError("ANGELONE_FEED_DISCONNECTED")
        return tick

    def _run(self) -> None:
        delay = self.reconnect_delay_seconds
        while not self._stop_requested.is_set():
            self._opened.clear()
            self._closed.set()
            try:
                access_token, api_key, client_code, feed_token = (
                    self.client.websocket_credentials()
                )
                app = websocket.WebSocketApp(
                    WEBSOCKET_URL,
                    header={
                        "Authorization": access_token,
                        "x-api-key": api_key,
                        "x-client-code": client_code,
                        "x-feed-token": feed_token,
                    },
                    on_open=self._on_open,
                    on_data=self._on_data,
                    on_error=self._on_error,
                    on_close=self._on_close,
                )
                self._app = app
                app.run_forever(
                    ping_interval=10,
                    ping_timeout=5,
                    ping_payload="ping",
                    sslopt={"cert_reqs": ssl.CERT_REQUIRED},
                )
            except Exception as exc:
                self._error = type(exc).__name__
                log.error("Angel One market feed connection failed: %s", self._error)
            finally:
                if self._opened.is_set():
                    delay = self.reconnect_delay_seconds
                self._closed.set()

            if self._stop_requested.is_set():
                return
            log.warning(
                "Angel One market feed disconnected; reconnecting in %.1f seconds",
                delay,
            )
            if self._stop_requested.wait(delay):
                return
            delay = min(delay * 2, self.max_reconnect_delay_seconds)

    def _on_open(self, app) -> None:
        self._closed.clear()
        self._error = None
        request = {
            "correlationID": "autonomous-live",
            "action": 1,
            "params": {
                "mode": SNAP_QUOTE_MODE,
                "tokenList": [
                    {
                        "exchangeType": NSE_CASH_EXCHANGE_TYPE,
                        "tokens": self.tokens,
                    }
                ],
            },
        }
        try:
            app.send(json.dumps(request))
        except Exception as exc:
            self._error = type(exc).__name__
            app.close()
            return
        self._opened.set()

    def _on_data(self, _app, packet, data_type, _continue_flag) -> None:
        if data_type != websocket.ABNF.OPCODE_BINARY:
            return
        try:
            tick = self.parse_snap_quote(packet, self.clock())
        except (ValueError, struct.error, OverflowError):
            self._error = "ANGELONE_FEED_PACKET_INVALID"
            log.error("Angel One market feed received an invalid packet")
            return
        if tick.token not in self.tokens:
            self._error = "ANGELONE_FEED_UNSUBSCRIBED_TOKEN"
            log.error("Angel One market feed returned an unrequested token")
            return
        with self._lock:
            self._ticks[tick.token] = tick

    def _on_error(self, _app, _error) -> None:
        self._error = "ANGELONE_FEED_SOCKET_ERROR"
        self._closed.set()

    def _on_close(self, _app, _status_code, _message) -> None:
        self._closed.set()

    @staticmethod
    def parse_snap_quote(
        packet: bytes,
        received_at: datetime,
    ) -> MarketTick:
        # Packet offsets and paise scaling follow Angel One's SmartWebSocketV2.
        if len(packet) < 51 or packet[0] != SNAP_QUOTE_MODE:
            raise ValueError("ANGELONE_FEED_PACKET_INVALID")
        token_bytes = packet[2:27].split(b"\0", 1)[0]
        token = token_bytes.decode("ascii")
        exchange_ms = struct.unpack("<q", packet[35:43])[0]
        raw_price = struct.unpack("<q", packet[43:51])[0]
        exchange_time = datetime.fromtimestamp(
            exchange_ms / 1000,
            tz=timezone.utc,
        )
        price = Decimal(raw_price) / Decimal("100")
        if not token.isdigit() or not price.is_finite() or price <= 0:
            raise ValueError("ANGELONE_FEED_PACKET_INVALID")
        return MarketTick(
            token=token,
            price=price,
            exchange_time=exchange_time,
            received_at=received_at.astimezone(timezone.utc),
        )
