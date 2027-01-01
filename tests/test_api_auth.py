import pytest
from fastapi.testclient import TestClient

from backend.core.config import Settings, get_settings
from backend.main import app


@pytest.mark.parametrize("method,path", [
    ("get", "/api/auto/status"),
    ("get", "/api/auto/strategies"),
    ("post", "/api/auto/authorize"),
    ("get", "/api/angelone/funds"),
    ("post", "/api/research/strategies"),
])
def test_trading_routes_reject_anonymous(method, path):
    app.dependency_overrides[get_settings] = lambda: Settings(
        app_admin_token="test-token"
    )
    try:
        assert getattr(TestClient(app), method)(path).status_code == 401
    finally:
        app.dependency_overrides.pop(get_settings, None)
