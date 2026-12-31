import base64
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx

import backend.api.angelone_routes as angelone_routes
from backend.brokers.angelone import AngelOneClient, AngelOneError
from backend.brokers.totp import generate_totp
from backend.core.config import Settings, get_settings


def make_settings():
    return Settings(
        _env_file=None,
        app_admin_token="admin-token",
        angelone_api_key="api-key",
        angelone_client_local_ip="192.0.2.10",
        angelone_client_public_ip="198.51.100.10",
        angelone_mac_address="00:11:22:33:44:55",
    )


def make_jwt(expiry: datetime) -> str:
    payload = base64.urlsafe_b64encode(
        json.dumps({"exp": int(expiry.timestamp())}).encode()
    ).decode().rstrip("=")
    return f"header.{payload}.signature"


def test_smartapi_login_and_profile_follow_vendor_request_shape(monkeypatch):
    observed = []
    expiry = datetime.now(timezone.utc) + timedelta(hours=1)

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self.payload

    class FakeHttpClient:
        def __init__(self, timeout):
            assert timeout == 10.0

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def request(self, method, url, **kwargs):
            observed.append((method, url, kwargs))
            if method == "POST":
                return FakeResponse(
                    {
                        "status": True,
                        "data": {
                            "jwtToken": make_jwt(expiry),
                            "refreshToken": "refresh-token",
                            "feedToken": "feed-token",
                        },
                    }
                )
            return FakeResponse(
                {
                    "status": True,
                    "data": {
                        "clientcode": "A12345",
                        "exchanges": ["NSE", "BSE"],
                    },
                }
            )

    monkeypatch.setattr("backend.brokers.angelone.httpx.Client", FakeHttpClient)
    client = AngelOneClient(make_settings())

    client.login(client_code="A12345", pin="1234", totp="123456")
    profile = client.get_profile()

    assert client.connected
    assert profile["clientcode"] == "A12345"
    assert observed[0][0:2] == (
        "POST",
        f"{client.BASE_URL}{client.LOGIN_PATH}",
    )
    login_request = observed[0][2]
    assert login_request["json"] == {
        "clientcode": "A12345",
        "password": "1234",
        "totp": "123456",
    }
    assert login_request["headers"]["X-PrivateKey"] == "api-key"
    assert login_request["headers"]["X-ClientPublicIP"] == "198.51.100.10"
    assert observed[1][0:2] == (
        "GET",
        f"{client.BASE_URL}{client.PROFILE_PATH}",
    )
    assert observed[1][2]["params"] == json.dumps(
        {"refreshToken": "refresh-token"}
    )
    assert observed[1][2]["headers"]["Authorization"].startswith("Bearer ")


def test_failed_new_login_clears_previous_session(monkeypatch):
    expiry = datetime.now(timezone.utc) + timedelta(hours=1)

    class FakeResponse:
        status_code = 200

        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self.payload

    class FakeHttpClient:
        response = None

        def __init__(self, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def request(self, *_args, **_kwargs):
            return self.response

    monkeypatch.setattr("backend.brokers.angelone.httpx.Client", FakeHttpClient)
    client = AngelOneClient(make_settings())
    FakeHttpClient.response = FakeResponse(
        {
            "status": True,
            "data": {
                "jwtToken": make_jwt(expiry),
                "refreshToken": "refresh-token",
                "feedToken": "feed-token",
                "feedToken": "feed-token",
            },
        }
    )
    client.login(client_code="A12345", pin="1234", totp="123456")
    assert client.connected

    FakeHttpClient.response = FakeResponse(
        {"status": False, "message": "credentials rejected"}
    )
    with pytest.raises(AngelOneError, match="ANGELONE_LOGIN_REJECTED"):
        client.login(client_code="A12345", pin="wrong", totp="123456")
    assert not client.connected


def test_smartapi_rejects_missing_network_identity():
    settings = Settings(_env_file=None, angelone_api_key="api-key")

    assert not AngelOneClient(settings).configured


def test_smartapi_rejects_invalid_network_identity():
    settings = Settings(
        _env_file=None,
        angelone_api_key="api-key",
        angelone_client_local_ip="not-an-ip",
        angelone_client_public_ip="198.51.100.10",
        angelone_mac_address="00:11:22:33:44:55",
    )

    assert not AngelOneClient(settings).configured


def test_automatic_login_uses_server_credentials_and_current_totp(monkeypatch):
    settings = Settings(
        _env_file=None,
        angelone_api_key="api-key",
        angelone_client_code="A12345",
        angelone_pin="private-pin",
        angelone_totp_secret="JBSWY3DPEHPK3PXP",
        angelone_client_local_ip="192.0.2.10",
        angelone_client_public_ip="198.51.100.10",
        angelone_mac_address="00:11:22:33:44:55",
    )
    client = AngelOneClient(settings)
    observed = {}
    monkeypatch.setattr(
        "backend.brokers.angelone.generate_totp",
        lambda secret: "123456" if secret == "JBSWY3DPEHPK3PXP" else "wrong",
    )
    monkeypatch.setattr(
        client,
        "login",
        lambda **kwargs: observed.update(kwargs),
    )

    client.login_from_settings()

    assert client.automatic_login_configured
    assert observed == {
        "client_code": "A12345",
        "pin": "private-pin",
        "totp": "123456",
    }


def test_angelone_routes_require_admin_and_never_offer_live_orders(
    monkeypatch,
):
    settings = make_settings()

    class FakeAngelOne:
        configured = True
        connected = False
        automatic_login_configured = True

        def login(self, **_kwargs):
            self.connected = True

        def login_from_settings(self):
            self.connected = True

        def get_profile(self):
            return {
                "clientcode": "A12345",
                "exchanges": ["NSE"],
            }

        def get_funds(self):
            return {"availablecash": "5000"}

        def get_positions(self):
            return [{"tradingsymbol": "ABC-EQ", "netqty": "1"}]

        def get_order_book(self):
            return [{"orderid": "order-1"}]

        def search_scrip(self, **_kwargs):
            return [{"tradingsymbol": "ABC-EQ", "symboltoken": "123"}]

        def get_ltp(self, **_kwargs):
            return {"ltp": "100.00"}

        def get_candles(self, **_kwargs):
            return [["2026-12-30T09:15:00+05:30", "100", "101", "99", "100", "10"]]

        def disconnect(self):
            self.connected = False

    fake = FakeAngelOne()
    monkeypatch.setattr(angelone_routes, "angelone", fake)
    app = FastAPI()
    app.include_router(angelone_routes.router)
    app.dependency_overrides[get_settings] = lambda: settings

    with TestClient(app) as client:
        status = client.get("/api/angelone/status")
        unauthorized = client.post(
            "/api/angelone/connect",
            json={
                "client_code": "A12345",
                "pin": "1234",
                "totp": "123456",
            },
        )
        headers = {"Authorization": "Bearer admin-token"}
        connected = client.post(
            "/api/angelone/connect",
            headers=headers,
            json={
                "client_code": "A12345",
                "pin": "1234",
                "totp": "123456",
            },
        )
        profile = client.get("/api/angelone/profile", headers=headers)
        automatic = client.post(
            "/api/angelone/connect/automatic",
            headers=headers,
        )
        funds = client.get("/api/angelone/funds", headers=headers)
        positions = client.get("/api/angelone/positions", headers=headers)
        orders = client.get("/api/angelone/orders", headers=headers)
        instruments = client.get(
            "/api/angelone/instruments/search?search_text=ABC",
            headers=headers,
        )
        quote = client.get(
            "/api/angelone/quote?symbol=ABC-EQ&symbol_token=123",
            headers=headers,
        )
        candles = client.get(
            "/api/angelone/candles"
            "?symbol_token=123&interval=FIVE_MINUTE"
            "&from_date=2026-12-30%2009:15"
            "&to_date=2026-12-30%2010:15",
            headers=headers,
        )

    assert status.status_code == 200
    assert status.json()["live_orders_enabled"] is False
    assert status.json()["automatic_login_configured"] is True
    assert unauthorized.status_code == 401
    assert connected.status_code == 200
    assert connected.json()["live_orders_enabled"] is False
    assert automatic.status_code == 200
    assert funds.json()["funds"]["availablecash"] == "5000"
    assert positions.json()["positions"][0]["netqty"] == "1"
    assert orders.json()["orders"][0]["orderid"] == "order-1"
    assert instruments.json()["instruments"][0]["symboltoken"] == "123"
    assert quote.json()["quote"]["ltp"] == "100.00"
    assert len(candles.json()["candles"]) == 1
    assert profile.json() == {
        "client_code": "A12345",
        "exchanges": ["NSE"],
        "source": "ANGELONE_SMARTAPI",
        "live_orders_enabled": False,
    }


def test_invalid_totp_validation_does_not_echo_pin():
    app = FastAPI()
    app.include_router(angelone_routes.router)
    app.dependency_overrides[get_settings] = lambda: make_settings()
    with TestClient(app) as client:
        response = client.post(
            "/api/angelone/connect",
            headers={"Authorization": "Bearer admin-token"},
            json={
                "client_code": "A12345",
                "pin": "private-pin-123",
                "totp": "bad",
            },
        )

    assert response.status_code == 422
    assert "private-pin-123" not in response.text
    assert '"input":"bad"' not in response.text


def test_rfc6238_totp_test_vector_matches_six_digit_code():
    assert (
        generate_totp(
            "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ",
            at_time=59,
        )
        == "287082"
    )


def test_smartapi_data_requests_use_vendor_paths_and_shapes(monkeypatch):
    expiry = datetime.now(timezone.utc) + timedelta(hours=1)
    calls = []

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self.payload

    class FakeHttpClient:
        def __init__(self, timeout):
            assert timeout == 10.0

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def request(self, method, url, **kwargs):
            calls.append((method, url, kwargs))
            if url.endswith(AngelOneClient.LOGIN_PATH):
                return FakeResponse(
                    {
                        "status": True,
                        "data": {
                            "jwtToken": make_jwt(expiry),
                            "refreshToken": "refresh",
                            "feedToken": "feed",
                        },
                    }
                )
            if url.endswith(AngelOneClient.RMS_PATH):
                return FakeResponse({"status": True, "data": {"availablecash": "5000"}})
            if url.endswith(AngelOneClient.POSITIONS_PATH):
                return FakeResponse({"status": True, "data": []})
            if url.endswith(AngelOneClient.ORDER_BOOK_PATH):
                return FakeResponse({"status": True, "data": []})
            if url.endswith(AngelOneClient.LTP_PATH):
                return FakeResponse({"status": True, "data": {"ltp": "100"}})
            if url.endswith(AngelOneClient.CANDLE_PATH):
                return FakeResponse({"status": True, "data": [["t", "1", "2", "1", "2", "3"]]})
            if url.endswith(AngelOneClient.SEARCH_SCRIP_PATH):
                return FakeResponse({"status": True, "data": [{"symboltoken": "123"}]})
            raise AssertionError(f"Unexpected SmartAPI URL: {url}")

    monkeypatch.setattr("backend.brokers.angelone.httpx.Client", FakeHttpClient)
    client = AngelOneClient(make_settings())
    client.login(client_code="A12345", pin="1234", totp="123456")

    assert client.get_funds()["availablecash"] == "5000"
    assert client.get_positions() == []
    assert client.get_order_book() == []
    assert client.search_scrip(exchange="NSE", search_text="ABC")[0]["symboltoken"] == "123"
    assert client.get_ltp(
        exchange="NSE",
        symbol="ABC-EQ",
        symbol_token="123",
    )["ltp"] == "100"
    assert len(
        client.get_candles(
            exchange="NSE",
            symbol_token="123",
            interval="FIVE_MINUTE",
            from_date="2026-12-30 09:15",
            to_date="2026-12-30 10:15",
        )
    ) == 1
    assert any(call[1].endswith(AngelOneClient.CANDLE_PATH) for call in calls)


def test_smartapi_candle_requests_reject_unknown_interval_and_reversed_range():
    client = AngelOneClient(make_settings())
    with pytest.raises(AngelOneError, match="ANGELONE_CANDLE_INPUT_INVALID"):
        client.get_candles(
            exchange="NSE",
            symbol_token="123",
            interval="UNSUPPORTED",
            from_date="2026-12-30 10:15",
            to_date="2026-12-30 09:15",
        )
