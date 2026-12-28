from backend.trading_worker.engine import AutomatedTradingWorker


def test_worker_defaults_to_no_trade():
    worker = AutomatedTradingWorker()

    decision = worker.run_once()

    assert decision.mode == "PAPER"
    assert decision.action == "NO_TRADE"
    assert decision.quantity == 0


def test_worker_emergency_stop():
    worker = AutomatedTradingWorker()

    worker.emergency_stop()

    decision = worker.run_once()

    assert decision.action == "NO_TRADE"
    assert decision.reason == "EMERGENCY_STOP_ACTIVE"