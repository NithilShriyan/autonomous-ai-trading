from contextlib import contextmanager

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import OperationalError

import backend.main as main


class HealthyConnection:
    def execute(self, _statement):
        return 1


class HealthyEngine:
    @contextmanager
    def connect(self):
        yield HealthyConnection()


class UnhealthyEngine:
    @contextmanager
    def connect(self):
        raise OperationalError("connect", {}, RuntimeError("offline"))
        yield


def test_health_checks_database_and_reports_disabled_mode(monkeypatch):
    monkeypatch.setattr(main, "engine", HealthyEngine())

    result = main.health()

    assert result["status"] == "healthy"
    assert result["database"] == "healthy"
    assert result["trading_mode"] == "DISABLED"
    assert result["live_trading_enabled"] is False


def test_health_fails_when_database_is_unavailable(monkeypatch):
    monkeypatch.setattr(main, "engine", UnhealthyEngine())

    with pytest.raises(HTTPException) as error:
        main.health()

    assert error.value.status_code == 503
    assert error.value.detail == "DATABASE_UNAVAILABLE"
