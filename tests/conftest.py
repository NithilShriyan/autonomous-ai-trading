import pytest

@pytest.fixture(autouse=True)
def no_real_trade_history(monkeypatch):
    monkeypatch.setattr("backend.live_trading.engine.record_trade", lambda data: None)
