import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
from fastapi import FastAPI

from backend.api import auto_routes
from backend.api.angelone_routes import _require_admin
from backend.core.config import Settings
from backend.live_trading.authorization import create_auto_authorization


def _test_app(monkeypatch, directory):
    settings = Settings(
        _env_file=None,
        app_admin_token="test-token",
        trading_mode="AUTO",
        live_trading_enabled=True,
        angelone_live_enabled=True,
        angelone_order_tag_schema_confirmed=True,
        angelone_stop_order_schema_confirmed=True,
    )
    monkeypatch.setattr(auto_routes, "get_settings", lambda: settings)
    monkeypatch.setattr(
        auto_routes,
        "LiveRunnerConfig",
        lambda: SimpleNamespace(state_dir=str(directory)),
    )
    app = FastAPI()
    app.include_router(auto_routes.router)
    app.dependency_overrides[_require_admin] = lambda: None
    return app


def test_authorization_is_revoked_if_grant_cannot_be_audited(
    monkeypatch,
    tmp_path,
):
    app = _test_app(monkeypatch, tmp_path)

    def fail_audit(*_args, **_kwargs):
        raise OSError("audit unavailable")

    monkeypatch.setattr(auto_routes, "_append_audit", fail_audit)
    with TestClient(app) as client:
        response = client.post(
            "/api/auto/authorize",
            json={
                "confirmation": "AUTHORIZE AUTO TRADING",
                "duration_minutes": 30,
            },
        )

    assert response.status_code == 500
    assert not (tmp_path / "auto_authorization.json").exists()


def test_resume_does_not_write_command_if_audit_fails(
    monkeypatch,
    tmp_path,
):
    app = _test_app(monkeypatch, tmp_path)
    create_auto_authorization(
        tmp_path / "auto_authorization.json",
        30,
    )

    def fail_audit(*_args, **_kwargs):
        raise OSError("audit unavailable")

    monkeypatch.setattr(auto_routes, "_append_audit", fail_audit)
    with TestClient(app) as client:
        response = client.post(
            "/api/auto/resume",
            json={"confirmation": "RECONCILE AND RESUME"},
        )

    assert response.status_code == 500
    assert not (tmp_path / "RESUME").exists()


def test_authorization_and_resume_are_audited_before_success(
    monkeypatch,
    tmp_path,
):
    app = _test_app(monkeypatch, tmp_path)
    with TestClient(app) as client:
        authorization = client.post(
            "/api/auto/authorize",
            json={
                "confirmation": "AUTHORIZE AUTO TRADING",
                "duration_minutes": 30,
            },
        )
        resume = client.post(
            "/api/auto/resume",
            json={"confirmation": "RECONCILE AND RESUME"},
        )

    assert authorization.status_code == 200
    assert resume.status_code == 200
    assert json.loads((tmp_path / "RESUME").read_text())["requested_mode"] == "AUTO"
    actions = [
        json.loads(line)["action"]
        for line in (tmp_path / "audit.jsonl").read_text().splitlines()
    ]
    assert actions == [
        "auto_authorization_granted",
        "reconcile_and_resume_requested",
    ]
