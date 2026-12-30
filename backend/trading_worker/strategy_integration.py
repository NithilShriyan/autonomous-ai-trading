from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from backend.risk_management.engine import RiskManagementEngine
from backend.risk_management.models import RiskSettings
from backend.risk_management.configuration import (
    configured_risk_settings,
)
from backend.strategy_selection.selector import AutonomousStrategySelector
from backend.strategy_selection.models import StrategyCandidate


@dataclass(frozen=True)
class IntegratedStrategyResult:
    timestamp: datetime
    action: str
    strategy_id: str | None
    quantity: int
    reason: str


class IntegratedStrategyWorker:
    """
    Connect validated strategy selection to the trading worker.

    Selection only. No order execution.

    PAPER ONLY.
    """

    def __init__(
        self,
        minimum_score: float = 0.0,
        risk_settings: RiskSettings | None = None,
    ):
        self.minimum_score = minimum_score
        self.risk_settings = (
            risk_settings or configured_risk_settings()
        )

    def run_once(
        self,
        candidates: list[StrategyCandidate],
        current_regime: str,
        available_cash: Decimal,
        account_equity: Decimal,
        daily_realized_pnl: Decimal,
        open_positions: int,
        current_exposure: Decimal = Decimal("0"),
    ) -> IntegratedStrategyResult:

        selector = AutonomousStrategySelector(
            risk_engine=RiskManagementEngine(self.risk_settings),
            minimum_score=self.minimum_score,
        )

        decision = selector.select(
            candidates=candidates,
            current_regime=current_regime,
            available_cash=available_cash,
            account_equity=account_equity,
            daily_realized_pnl=daily_realized_pnl,
            open_positions=open_positions,
            current_exposure=current_exposure,
        )

        if decision.decision != "PAPER_TRADE":
            return IntegratedStrategyResult(
                timestamp=datetime.now(timezone.utc),
                action="NO_TRADE",
                strategy_id=None,
                quantity=0,
                reason=decision.reason,
            )

        return IntegratedStrategyResult(
            timestamp=datetime.now(timezone.utc),
            action="PAPER_TRADE",
            strategy_id=decision.strategy_id,
            quantity=decision.quantity,
            reason=decision.reason,
        )