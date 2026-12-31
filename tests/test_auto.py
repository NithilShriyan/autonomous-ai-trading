from datetime import datetime, timedelta
from backend.auto import core
from backend.trading_worker.live_strategy import IST, LiveStrategyConfig, evaluate_signal

def test_breakout_needs_price_and_volume():
    start = datetime(2026, 12, 30, 9, 15, tzinfo=IST)
    rows = [[(start + timedelta(minutes=5*i)).isoformat(), 100, 101, 99, 100, 1000] for i in range(22)]
    rows.append([(start + timedelta(minutes=110)).isoformat(), 100, 103, 100, 102, 5000])
    config = LiveStrategyConfig(name="t", kind="breakout", enabled=True)
    now = start + timedelta(minutes=115)
    assert evaluate_signal(rows, config, now=now, has_open_position=False).action == "BUY"
    assert core.scan({"A-EQ": rows}, config, 5000)[0]["symbol"] == "A-EQ"
    rows[-1][5] = 1000
    assert evaluate_signal(rows, config, now=now, has_open_position=False).action == "NO_TRADE"

def test_backtest_needs_real_charges(monkeypatch):
    import pytest
    monkeypatch.setenv("ANGELONE_ESTIMATED_ROUND_TRIP_COST", "0")
    with pytest.raises(ValueError):
        core.cost_percent(0.5)
    monkeypatch.setenv("ANGELONE_ESTIMATED_ROUND_TRIP_COST", "10")
    assert core.cost_percent(0.5) > 0.3
