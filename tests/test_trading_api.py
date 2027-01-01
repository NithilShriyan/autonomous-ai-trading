import pytest
from fastapi.testclient import TestClient

from backend.api.angelone_routes import _require_admin
from backend.main import app


client = TestClient(app)


def test_account_endpoint():
    response = client.get("/api/account")

    assert response.status_code == 200
    assert response.json()["mode"] == "PAPER"


def test_positions_endpoint():
    response = client.get("/api/positions")

    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_trades_endpoint():
    response = client.get("/api/trades")

    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_strategy_generation():
    response = client.get("/api/strategies/generate?count=3")

    assert response.status_code == 200
    assert len(response.json()) == 3


def test_invalid_strategy_count():
    response = client.get("/api/strategies/generate?count=100")

    assert response.status_code == 400


def test_market_regime_endpoint():
    response = client.post(
        "/api/market-regime",
        json={
            "instrument": "NSE_TEST",
            "timeframe": "5m",
        },
    )

    assert response.status_code == 200
    assert response.json()["data_source"] == "SIMULATED"

@pytest.fixture(autouse=True)
def signed_in():
    app.dependency_overrides[_require_admin] = lambda: None
    yield
    app.dependency_overrides.pop(_require_admin, None)
