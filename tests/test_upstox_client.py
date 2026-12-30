from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from backend.brokers.upstox import (
    UpstoxClient,
    UpstoxError,
    UpstoxOrderOutcomeUnknown,
)
from backend.core.config import Settings


def make_settings(**overrides):
    if overrides.get("live_trading_enabled"):
        overrides.setdefault("trading_mode", "LIVE")
    return Settings(
        _env_file=None,
        upstox_client_id="client-id",
        upstox_client_secret="client-secret",
        app_admin_token="admin-token",
        **overrides,
    )


def test_authorization_url_includes_expected_oauth_fields():
    client = UpstoxClient(make_settings())

    authorization_url, state = client.create_authorization_url()
    query = parse_qs(urlparse(authorization_url).query)

    assert query["client_id"] == ["client-id"]
    assert query["response_type"] == ["code"]
    assert query["redirect_uri"] == [
        "http://localhost:8000/api/upstox/callback"
    ]
    assert query["state"] == [state]


def test_oauth_callback_requires_matching_one_time_state():
    client = UpstoxClient(make_settings())
    _, state = client.create_authorization_url()

    with pytest.raises(UpstoxError, match="UPSTOX_OAUTH_STATE_INVALID"):
        client.exchange_authorization_code(
            code="single-use-code",
            state=state,
            state_cookie="wrong-state",
        )

    with pytest.raises(UpstoxError, match="UPSTOX_OAUTH_STATE_INVALID"):
        client.exchange_authorization_code(
            code="single-use-code",
            state=state,
            state_cookie=state,
        )


def test_funds_uses_documented_v3_endpoint_and_response(monkeypatch):
    observed = {}

    class FakeResponse:
        @staticmethod
        def json():
            return {
                "status": "success",
                "data": {
                    "available_to_trade": {
                        "total": 1200.5,
                        "cash_available_to_trade": {"total": 1000.25},
                        "pledge_available_to_trade": {"total": 200.25},
                    }
                },
            }

        @staticmethod
        def raise_for_status():
            return None

    class FakeHttpClient:
        def __init__(self, timeout):
            observed["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def get(self, url, **kwargs):
            observed["url"] = url
            observed["request"] = kwargs
            return FakeResponse()

    monkeypatch.setattr("backend.brokers.upstox.httpx.Client", FakeHttpClient)
    client = UpstoxClient(make_settings())
    client._access_token = "temporary-test-token"
    client._token_expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)

    funds = client.get_funds()

    assert observed["url"] == (
        "https://api.upstox.com/v3/user/get-funds-and-margin"
    )
    assert observed["request"]["headers"]["Api-Version"] == "3.0"
    assert funds.available_to_trade == Decimal("1200.5")
    assert funds.cash_available_to_trade == Decimal("1000.25")
    assert funds.pledge_available_to_trade == Decimal("200.25")


def test_funds_rejects_unexpected_response_schema(monkeypatch):
    class FakeResponse:
        @staticmethod
        def json():
            return {
                "status": "success",
                "data": {"available_to_trade": {"total": 500}},
            }

        @staticmethod
        def raise_for_status():
            return None

    class FakeHttpClient:
        def __init__(self, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def get(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr("backend.brokers.upstox.httpx.Client", FakeHttpClient)
    client = UpstoxClient(make_settings())
    client._access_token = "temporary-test-token"
    client._token_expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)

    with pytest.raises(UpstoxError, match="UPSTOX_FUNDS_RESPONSE_INVALID"):
        client.get_funds()


def test_live_orders_require_explicit_setting_and_admin_token():
    disabled = UpstoxClient(make_settings())
    enabled = UpstoxClient(
        make_settings(
            trading_mode="LIVE",
            live_trading_enabled=True,
        )
    )
    without_admin_token = UpstoxClient(
        Settings(
            _env_file=None,
            upstox_client_id="client-id",
            upstox_client_secret="client-secret",
            trading_mode="LIVE",
            live_trading_enabled=True,
        )
    )

    assert disabled.live_orders_ready is False
    assert enabled.live_orders_ready is True
    assert without_admin_token.live_orders_ready is False


def test_order_submission_uses_reviewed_limit_fields(monkeypatch):
    observed = {}

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"status": "success", "data": {"order_ids": ["UP-123"]}}

    class FakeHttpClient:
        def __init__(self, timeout):
            observed["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, url, **kwargs):
            observed["url"] = url
            observed["request"] = kwargs
            return FakeResponse()

    monkeypatch.setattr("backend.brokers.upstox.httpx.Client", FakeHttpClient)
    client = UpstoxClient(
        make_settings(
            trading_mode="LIVE",
            live_trading_enabled=True,
        )
    )
    client._access_token = "temporary-test-token"
    client._token_expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)

    order_id = client.place_limit_order(
        approval_id="approval-123",
        instrument_key="NSE_EQ|INE000000001",
        side="BUY",
        quantity=2,
        limit_price=100.25,
    )

    assert order_id == "UP-123"
    assert observed["url"] == client.ORDER_URL
    assert observed["request"]["json"] == {
        "quantity": 2,
        "product": "I",
        "validity": "DAY",
        "price": 100.25,
        "tag": "approval-123",
        "instrument_token": "NSE_EQ|INE000000001",
        "order_type": "LIMIT",
        "transaction_type": "BUY",
        "disclosed_quantity": 0,
        "trigger_price": 0,
        "is_amo": False,
        "slice": False,
        "market_protection": -1,
    }


def test_successful_but_unidentifiable_order_response_is_ambiguous(monkeypatch):
    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"status": "success", "data": {"order_ids": []}}

    class FakeHttpClient:
        def __init__(self, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr("backend.brokers.upstox.httpx.Client", FakeHttpClient)
    client = UpstoxClient(
        make_settings(trading_mode="LIVE", live_trading_enabled=True)
    )
    client._access_token = "temporary-test-token"
    client._token_expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)

    with pytest.raises(
        UpstoxOrderOutcomeUnknown,
        match="UPSTOX_ORDER_RESPONSE_REQUIRES_RECONCILIATION",
    ):
        client.place_limit_order(
            approval_id="approval-123",
            instrument_key="NSE_EQ|INE000000001",
            side="BUY",
            quantity=2,
            limit_price=100.25,
        )


def test_direct_order_submission_enforces_configured_notional_cap(monkeypatch):
    client = UpstoxClient(
        make_settings(
            trading_mode="LIVE",
            live_trading_enabled=True,
            max_live_order_value=100,
        )
    )

    def unexpected_http_client(*_args, **_kwargs):
        raise AssertionError("Orders above the cap must not reach Upstox")

    monkeypatch.setattr(
        "backend.brokers.upstox.httpx.Client",
        unexpected_http_client,
    )
    with pytest.raises(UpstoxError, match="LIVE_ORDER_REQUEST_INVALID"):
        client.place_limit_order(
            approval_id="approval-123",
            instrument_key="NSE_EQ|INE000000001",
            side="BUY",
            quantity=2,
            limit_price=100.25,
        )


def test_get_order_details_uses_documented_query_and_parses_order(monkeypatch):
    observed = {}

    class FakeResponse:
        @staticmethod
        def json():
            return {
                "status": "success",
                "data": {
                    "order_id": "UP-123",
                    "status": "partially filled",
                    "quantity": 3,
                    "filled_quantity": 1,
                    "pending_quantity": 2,
                    "average_price": 101.5,
                    "instrument_token": "NSE_EQ|INE000000001",
                    "transaction_type": "BUY",
                    "product": "I",
                    "status_message": "partially filled",
                },
            }

        @staticmethod
        def raise_for_status():
            return None

    class FakeHttpClient:
        def __init__(self, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def get(self, url, **kwargs):
            observed["url"] = url
            observed["request"] = kwargs
            return FakeResponse()

    monkeypatch.setattr("backend.brokers.upstox.httpx.Client", FakeHttpClient)
    client = UpstoxClient(make_settings())
    client._access_token = "temporary-test-token"
    client._token_expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)

    details = client.get_order_details("UP-123")

    assert observed["url"] == f"{client.BASE_URL}/order/details"
    assert observed["request"]["params"] == {"order_id": "UP-123"}
    assert details.status == "PARTIALLY FILLED"
    assert details.filled_quantity == 1
    assert details.product == "I"


def test_cancel_order_uses_v3_and_requires_matching_success_response(monkeypatch):
    observed = {}

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"status": "success", "data": {"order_id": "UP-123"}}

    class FakeHttpClient:
        def __init__(self, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def delete(self, url, **kwargs):
            observed["url"] = url
            observed["request"] = kwargs
            return FakeResponse()

    monkeypatch.setattr("backend.brokers.upstox.httpx.Client", FakeHttpClient)
    client = UpstoxClient(make_settings())
    client._access_token = "temporary-test-token"
    client._token_expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)

    assert client.cancel_order("UP-123") == "UP-123"
    assert observed["url"] == client.CANCEL_ORDER_URL
    assert observed["request"]["params"] == {"order_id": "UP-123"}


def test_order_submission_is_blocked_even_when_client_called_directly(
    monkeypatch,
):
    client = UpstoxClient(make_settings())

    def unexpected_http_client(*_args, **_kwargs):
        raise AssertionError("Disabled live orders must not reach Upstox")

    monkeypatch.setattr(
        "backend.brokers.upstox.httpx.Client",
        unexpected_http_client,
    )
    with pytest.raises(
        UpstoxError,
        match="LIVE_ORDER_SUBMISSION_DISABLED",
    ):
        client.place_limit_order(
            approval_id="approval-123",
            instrument_key="NSE_EQ|INE000000001",
            side="BUY",
            quantity=1,
            limit_price=100.0,
        )


def test_order_transport_timeout_is_never_retried(monkeypatch):
    class TimeoutHttpClient:
        def __init__(self, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, *_args, **_kwargs):
            raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(
        "backend.brokers.upstox.httpx.Client",
        TimeoutHttpClient,
    )
    client = UpstoxClient(make_settings(live_trading_enabled=True))
    client._access_token = "temporary-test-token"
    client._token_expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)

    with pytest.raises(
        UpstoxOrderOutcomeUnknown,
        match="UPSTOX_ORDER_OUTCOME_UNKNOWN",
    ):
        client.place_limit_order(
            approval_id="approval-123",
            instrument_key="NSE_EQ|INE000000001",
            side="BUY",
            quantity=2,
            limit_price=100.25,
        )
