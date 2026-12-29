import pytest

from backend.trading_worker.scheduler import (
    PaperTradingScheduler,
    TradingCycleAlreadyRunning,
)


def test_scheduler_executes_cycle():
    scheduler = PaperTradingScheduler()

    result = scheduler.run_once(lambda: "SUCCESS")

    assert result == "SUCCESS"
    assert scheduler.status().running is False


def test_scheduler_blocks_overlapping_cycle():
    scheduler = PaperTradingScheduler()

    def nested_cycle():
        with pytest.raises(TradingCycleAlreadyRunning):
            scheduler.run_once(lambda: "SECOND")

        return "FIRST"

    assert scheduler.run_once(nested_cycle) == "FIRST"


def test_scheduler_releases_lock_after_failure():
    scheduler = PaperTradingScheduler()

    def failing_cycle():
        raise RuntimeError("SIMULATED_FAILURE")

    with pytest.raises(RuntimeError):
        scheduler.run_once(failing_cycle)

    assert scheduler.status().running is False
    assert scheduler.run_once(lambda: "RECOVERED") == "RECOVERED"