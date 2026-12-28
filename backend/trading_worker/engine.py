from datetime import datetime, timezone

from backend.trading_worker.models import WorkerDecision


class AutomatedTradingWorker:
    """
    Safe research-only worker.

    This version does not submit orders.
    It defaults to NO_TRADE until validated
    strategy and market-data integrations exist.
    """

    def __init__(self):
        self.emergency_stopped = False

    def emergency_stop(self) -> None:
        self.emergency_stopped = True

    def run_once(self) -> WorkerDecision:
        now = datetime.now(timezone.utc)

        if self.emergency_stopped:
            return WorkerDecision(
                timestamp=now,
                mode="PAPER",
                action="NO_TRADE",
                reason="EMERGENCY_STOP_ACTIVE",
            )

        return WorkerDecision(
            timestamp=now,
            mode="PAPER",
            action="NO_TRADE",
            reason="NO_VALIDATED_STRATEGY_AVAILABLE",
        )