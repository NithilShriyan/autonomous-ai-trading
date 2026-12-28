from decimal import Decimal

from backend.risk_management.engine import RiskManagementEngine
from backend.risk_management.models import TradeRequest
from backend.strategy_selection.models import (
    SelectionDecision,
    StrategyCandidate,
)


class AutonomousStrategySelector:
    """
    Select a validated strategy for paper trading.

    The risk engine has final authority.
    """

    def __init__(
        self,
        risk_engine: RiskManagementEngine,
        minimum_score: float = 0.0,
    ):
        self.risk_engine = risk_engine
        self.minimum_score = minimum_score

    def select(
        self,
        candidates: list[StrategyCandidate],
        current_regime: str,
        available_cash: Decimal,
        account_equity: Decimal,
        daily_realized_pnl: Decimal,
        open_positions: int,
        current_exposure: Decimal = Decimal("0"),
    ) -> SelectionDecision:

        rejected = []

        ranked = sorted(
            candidates,
            key=lambda item: item.research_score,
            reverse=True,
        )

        for candidate in ranked:

            if candidate.validation_status != "PAPER_APPROVED":
                rejected.append({
                    "strategy_id": candidate.strategy_id,
                    "reason": "NOT_PAPER_APPROVED",
                })
                continue

            if current_regime not in candidate.compatible_regimes:
                rejected.append({
                    "strategy_id": candidate.strategy_id,
                    "reason": "REGIME_NOT_COMPATIBLE",
                })
                continue

            if candidate.research_score < self.minimum_score:
                rejected.append({
                    "strategy_id": candidate.strategy_id,
                    "reason": "SCORE_BELOW_THRESHOLD",
                })
                continue

            # ML predictions are supporting evidence only.
            # Unvalidated ML output cannot authorize a trade.
            if (
                candidate.ml_probability is not None
                and candidate.ml_validated
                and candidate.ml_probability < 0.5
            ):
                rejected.append({
                    "strategy_id": candidate.strategy_id,
                    "reason": "LOW_VALIDATED_ML_PROBABILITY",
                })
                continue

            request = TradeRequest(
                order_id=(
                    f"PAPER-{candidate.strategy_id}-"
                    f"{candidate.strategy_version}"
                ),
                symbol=candidate.strategy_name,
                entry_price=candidate.entry_price,
                stop_loss=candidate.stop_loss,
                available_cash=available_cash,
                account_equity=account_equity,
                daily_realized_pnl=daily_realized_pnl,
                open_positions=open_positions,
                current_exposure=current_exposure,
            )

            risk_decision = self.risk_engine.evaluate(request)

            if not risk_decision.approved:
                rejected.append({
                    "strategy_id": candidate.strategy_id,
                    "reason": risk_decision.reason,
                })
                continue

            return SelectionDecision(
                decision="PAPER_TRADE",
                strategy_id=candidate.strategy_id,
                strategy_name=candidate.strategy_name,
                quantity=risk_decision.quantity,
                reason="VALIDATED_STRATEGY_AND_RISK_APPROVED",
                rejected_candidates=rejected,
            )

        return SelectionDecision(
            decision="NO_TRADE",
            reason="NO_ELIGIBLE_STRATEGY",
            rejected_candidates=rejected,
        )