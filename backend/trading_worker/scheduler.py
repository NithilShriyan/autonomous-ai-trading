from dataclasses import dataclass
from threading import Lock
from typing import Callable, TypeVar

T = TypeVar("T")


class TradingCycleAlreadyRunning(Exception):
    """Raised when a trading cycle is already running."""


@dataclass(frozen=True)
class SchedulerStatus:
    running: bool


class PaperTradingScheduler:
    """
    Prevent overlapping paper-trading cycles in one process.

    This is not a distributed lock.
    """

    def __init__(self):
        self._lock = Lock()

    def status(self) -> SchedulerStatus:
        return SchedulerStatus(
            running=self._lock.locked()
        )

    def run_once(self, cycle: Callable[[], T]) -> T:
        if not self._lock.acquire(blocking=False):
            raise TradingCycleAlreadyRunning(
                "TRADING_CYCLE_ALREADY_RUNNING"
            )

        try:
            return cycle()
        finally:
            self._lock.release()