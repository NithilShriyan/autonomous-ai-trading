from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import backend.api.upstox_routes as upstox_routes
from backend.brokers.models import LiveOrderApprovalRecord
from backend.brokers.upstox import (
    UpstoxClient,
    UpstoxFundsSnapshot,
    UpstoxOrderDetails,
    UpstoxOrderOutcomeUnknown,
)
from backend.core.config import Settings, get_settings
from backend.db.base import Base
from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
)
from backend.trading_worker.nse_instrument_registry import (
    NSEInstrumentRecord,
)
from backend.trading_worker.upstox_instrument_master import (
    UpstoxInstrumentMaster,
)


def build_order_client(monkeypatch, live_enabled):
    settings = Settings(
        _env_file=None,
        app_admin_token="local-test-token",
        upstox_client_id="client-id",
        upstox_client_secret="client-secret",
        trading_mode="LIVE" if live_enabled else "PAPER",
        live_trading_enabled=live_enabled,
        max_live_order_value=1000,
    )
    broker = UpstoxClient(settings)
    broker._access_token = "temporary-test-token"
    broker._token_expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=5
    )
    broker.get_quote = lambda _key, _symbol: MarketPriceSnapshot(
        symbol="TEST",
        price=Decimal("100"),
        timestamp=datetime.now(timezone.utc),
        source="UPSTOX",
        instrument_key="NSE_EQ|INE000000001",
    )

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[LiveOrderApprovalRecord.__table__],
    )
    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )

    master = UpstoxInstrumentMaster(
        records={
            "NSE_EQ|INE000000001": NSEInstrumentRecord(
                symbol="TEST",
                instrument_key="NSE_EQ|INE000000001",
                exchange="NSE",
                segment="NSE_EQ",
                active=True,
            )
        }
    )

    monkeypatch.setattr(upstox_routes, "upstox", broker)
    monkeypatch.setattr(upstox_routes, "_get_instrument_master", lambda: master)
    monkeypatch.setattr(upstox_routes, "SessionLocal", session_factory)

    app = FastAPI()
    app.include_router(upstox_routes.router)
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app), broker, session_factory, engine


def order_preview(client):
    return client.post(
        "/api/upstox/orders/preview",
        headers={"Authorization": "Bearer local-test-token"},
        json={
            "symbol": "TEST",
            "instrument_key": "NSE_EQ|INE000000001",
            "side": "BUY",
            "quantity": 2,
            "limit_price": "100.25",
        },
    )


def test_order_review_is_persisted_without_sending_order(monkeypatch):
    client, broker, session_factory, engine = build_order_client(
        monkeypatch,
        live_enabled=False,
    )

    def unexpected_order(*_args, **_kwargs):
        raise AssertionError("Preview must not submit an order")

    monkeypatch.setattr(broker, "place_limit_order", unexpected_order)
    response = order_preview(client)

    assert response.status_code == 200
    assert response.json()["status"] == "PENDING_APPROVAL"
    assert response.json()["product"] == "I"
    assert response.json()["pending_quantity"] == 0
    assert Decimal(response.json()["notional_value"]) == Decimal("200.5")
    with session_factory() as session:
        saved = session.scalar(select(LiveOrderApprovalRecord))
        assert saved is not None
        assert saved.status == "PENDING_APPROVAL"

    engine.dispose()


def test_duplicate_active_order_review_is_rejected(monkeypatch):
    client, _broker, _session_factory, engine = build_order_client(
        monkeypatch,
        live_enabled=False,
    )

    first = order_preview(client)
    second = order_preview(client)

    assert first.status_code == 200
    assert second.status_code == 409
    assert (
        second.json()["detail"]
        == "ACTIVE_ORDER_ALREADY_EXISTS_FOR_INSTRUMENT_AND_SIDE"
    )
    engine.dispose()


def test_sell_preview_requires_intraday_position(monkeypatch):
    client, broker, _session_factory, engine = build_order_client(
        monkeypatch,
        live_enabled=False,
    )
    broker.get_positions = lambda: [
        {
            "instrument_token": "NSE_EQ|INE000000001",
            "product": "D",
            "quantity": 10,
        }
    ]
    response = client.post(
        "/api/upstox/orders/preview",
        headers={"Authorization": "Bearer local-test-token"},
        json={
            "symbol": "TEST",
            "instrument_key": "NSE_EQ|INE000000001",
            "side": "SELL",
            "quantity": 1,
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "NO_LONG_INTRADAY_POSITION_TO_SELL"
    engine.dispose()


def test_live_submission_is_off_by_default(monkeypatch):
    client, broker, _session_factory, engine = build_order_client(
        monkeypatch,
        live_enabled=False,
    )
    preview = order_preview(client)
    approval_id = preview.json()["approval_id"]

    response = client.post(
        f"/api/upstox/orders/{approval_id}/place",
        headers={"Authorization": "Bearer local-test-token"},
        json={"confirm": True},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "LIVE_ORDER_SUBMISSION_DISABLED"
    engine.dispose()


def test_funds_endpoint_returns_labeled_real_account_data(monkeypatch):
    settings = Settings(
        _env_file=None,
        app_admin_token="local-test-token",
    )

    class FakeUpstox:
        @staticmethod
        def get_funds():
            return UpstoxFundsSnapshot(
                available_to_trade=Decimal("1200"),
                cash_available_to_trade=Decimal("1000"),
                pledge_available_to_trade=Decimal("200"),
                fetched_at=datetime.now(timezone.utc),
            )

    monkeypatch.setattr(upstox_routes, "upstox", FakeUpstox())
    app = FastAPI()
    app.include_router(upstox_routes.router)
    app.dependency_overrides[get_settings] = lambda: settings

    with TestClient(app) as client:
        response = client.get(
            "/api/upstox/funds",
            headers={"Authorization": "Bearer local-test-token"},
        )

    assert response.status_code == 200
    assert response.json()["source"] == "UPSTOX_REAL_ACCOUNT"
    assert response.json()["cash_available_to_trade"] == "1000"


def test_reviewed_order_submits_once_and_repeat_returns_saved_result(
    monkeypatch,
):
    client, broker, _session_factory, engine = build_order_client(
        monkeypatch,
        live_enabled=True,
    )
    call_count = 0

    def submit_order(**_kwargs):
        nonlocal call_count
        call_count += 1
        return "UPSTOX-ORDER-1"

    monkeypatch.setattr(broker, "place_limit_order", submit_order)
    preview = order_preview(client)
    approval_id = preview.json()["approval_id"]
    headers = {"Authorization": "Bearer local-test-token"}

    first = client.post(
        f"/api/upstox/orders/{approval_id}/place",
        headers=headers,
        json={"confirm": True},
    )
    second = client.post(
        f"/api/upstox/orders/{approval_id}/place",
        headers=headers,
        json={"confirm": True},
    )

    assert first.status_code == 200
    assert first.json()["status"] == "SUBMITTED"
    assert first.json()["upstox_order_id"] == "UPSTOX-ORDER-1"
    assert second.json()["upstox_order_id"] == "UPSTOX-ORDER-1"
    assert call_count == 1
    engine.dispose()


def test_ambiguous_submission_is_marked_unknown_and_not_retried(monkeypatch):
    client, broker, session_factory, engine = build_order_client(
        monkeypatch,
        live_enabled=True,
    )
    call_count = 0

    def uncertain_submission(**_kwargs):
        nonlocal call_count
        call_count += 1
        raise UpstoxOrderOutcomeUnknown("UPSTOX_ORDER_OUTCOME_UNKNOWN")

    monkeypatch.setattr(broker, "place_limit_order", uncertain_submission)
    preview = order_preview(client)
    approval_id = preview.json()["approval_id"]
    headers = {"Authorization": "Bearer local-test-token"}
    endpoint = f"/api/upstox/orders/{approval_id}/place"

    first = client.post(endpoint, headers=headers, json={"confirm": True})
    second = client.post(endpoint, headers=headers, json={"confirm": True})

    assert first.status_code == 502
    assert second.status_code == 409
    assert second.json()["detail"] == "SUBMISSION_UNKNOWN"
    assert call_count == 1
    with session_factory() as session:
        saved = session.get(LiveOrderApprovalRecord, approval_id)
        assert saved is not None
        assert saved.status == "SUBMISSION_UNKNOWN"
    engine.dispose()


def test_submitted_order_can_be_cancelled_and_reconciled(monkeypatch):
    client, broker, session_factory, engine = build_order_client(
        monkeypatch,
        live_enabled=True,
    )
    broker.place_limit_order = lambda **_kwargs: "UPSTOX-ORDER-1"
    cancelled = []
    broker.cancel_order = lambda order_id: cancelled.append(order_id) or order_id
    broker.get_order_details = lambda order_id: UpstoxOrderDetails(
        order_id=order_id,
        status="CANCELLED",
        quantity=2,
        filled_quantity=0,
        pending_quantity=2,
        average_price=Decimal("0"),
        instrument_key="NSE_EQ|INE000000001",
        side="BUY",
        product="I",
        status_message="cancelled",
    )
    preview = order_preview(client)
    approval_id = preview.json()["approval_id"]
    headers = {"Authorization": "Bearer local-test-token"}
    placed = client.post(
        f"/api/upstox/orders/{approval_id}/place",
        headers=headers,
        json={"confirm": True},
    )
    cancel = client.post(
        f"/api/upstox/orders/{approval_id}/cancel",
        headers=headers,
    )
    refreshed = client.get(
        f"/api/upstox/orders/{approval_id}/status",
        headers=headers,
    )

    assert placed.status_code == 200
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "CANCEL_REQUESTED"
    assert cancelled == ["UPSTOX-ORDER-1"]
    assert refreshed.status_code == 200
    assert refreshed.json()["status"] == "CANCELLED"
    assert refreshed.json()["broker_status"] == "CANCELLED"
    with session_factory() as session:
        saved = session.get(LiveOrderApprovalRecord, approval_id)
        assert saved is not None
        assert saved.status == "CANCELLED"
        assert saved.pending_quantity == 2
    engine.dispose()


def test_ambiguous_cancel_is_not_retried_and_can_be_reconciled(monkeypatch):
    client, broker, session_factory, engine = build_order_client(
        monkeypatch,
        live_enabled=True,
    )
    broker.place_limit_order = lambda **_kwargs: "UPSTOX-ORDER-1"
    cancel_calls = []

    def uncertain_cancel(order_id):
        cancel_calls.append(order_id)
        raise UpstoxOrderOutcomeUnknown("UPSTOX_CANCEL_OUTCOME_UNKNOWN")

    broker.cancel_order = uncertain_cancel
    broker.get_order_details = lambda order_id: UpstoxOrderDetails(
        order_id=order_id,
        status="open",
        quantity=2,
        filled_quantity=0,
        pending_quantity=2,
        average_price=Decimal("0"),
        instrument_key="NSE_EQ|INE000000001",
        side="BUY",
        product="I",
        status_message="open",
    )
    preview = order_preview(client)
    approval_id = preview.json()["approval_id"]
    headers = {"Authorization": "Bearer local-test-token"}
    client.post(
        f"/api/upstox/orders/{approval_id}/place",
        headers=headers,
        json={"confirm": True},
    )

    first_cancel = client.post(
        f"/api/upstox/orders/{approval_id}/cancel",
        headers=headers,
    )
    duplicate_cancel = client.post(
        f"/api/upstox/orders/{approval_id}/cancel",
        headers=headers,
    )
    refreshed = client.get(
        f"/api/upstox/orders/{approval_id}/status",
        headers=headers,
    )

    assert first_cancel.status_code == 502
    assert duplicate_cancel.status_code == 409
    assert duplicate_cancel.json()["detail"] == "ORDER_NOT_CANCELLABLE"
    assert cancel_calls == ["UPSTOX-ORDER-1"]
    assert refreshed.status_code == 200
    assert refreshed.json()["status"] == "SUBMITTED"
    with session_factory() as session:
        saved = session.get(LiveOrderApprovalRecord, approval_id)
        assert saved is not None
        assert saved.error_code is None
    engine.dispose()


def test_broker_order_identity_mismatch_requires_reconciliation(monkeypatch):
    client, broker, session_factory, engine = build_order_client(
        monkeypatch,
        live_enabled=True,
    )
    broker.place_limit_order = lambda **_kwargs: "UPSTOX-ORDER-1"
    broker.get_order_details = lambda order_id: UpstoxOrderDetails(
        order_id=order_id,
        status="open",
        quantity=2,
        filled_quantity=0,
        pending_quantity=2,
        average_price=Decimal("0"),
        instrument_key="NSE_EQ|DIFFERENT",
        side="BUY",
        product="I",
        status_message="open",
    )
    preview = order_preview(client)
    approval_id = preview.json()["approval_id"]
    headers = {"Authorization": "Bearer local-test-token"}
    client.post(
        f"/api/upstox/orders/{approval_id}/place",
        headers=headers,
        json={"confirm": True},
    )

    response = client.get(
        f"/api/upstox/orders/{approval_id}/status",
        headers=headers,
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "BROKER_ORDER_IDENTITY_MISMATCH"
    with session_factory() as session:
        saved = session.get(LiveOrderApprovalRecord, approval_id)
        assert saved is not None
        assert saved.status == "RECONCILIATION_REQUIRED"
    engine.dispose()
