from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from math import isfinite


@dataclass(frozen=True)
class ResearchEvidence:
    strategy_id: int
    strategy_version: int

    backtest_trade_count: int
    out_of_sample_trade_count: int

    backtest_sharpe: float
    out_of_sample_sharpe: float

    out_of_sample_max_drawdown_pct: Decimal

    optimization_completed: bool
    risk_checks_passed: bool

    validated_at: datetime


@dataclass(frozen=True)
class ResearchValidationDecision:
    approved: bool
    reason: str


class ResearchEvidenceValidator:
    """
    Validate research evidence before paper eligibility.

    This checks supplied evidence, not its authenticity.
    PAPER ONLY.
    """

    def __init__(
        self,
        minimum_backtest_trades: int = 30,
        minimum_out_of_sample_trades: int = 10,
        minimum_out_of_sample_sharpe: float = 0.5,
        maximum_drawdown_pct: Decimal = Decimal("20"),
        maximum_evidence_age_days: int = 30,
    ):
        self.minimum_backtest_trades = minimum_backtest_trades
        self.minimum_out_of_sample_trades = (
            minimum_out_of_sample_trades
        )
        self.minimum_out_of_sample_sharpe = (
            minimum_out_of_sample_sharpe
        )
        self.maximum_drawdown_pct = maximum_drawdown_pct
        self.maximum_evidence_age = timedelta(
            days=maximum_evidence_age_days
        )

    def validate(
        self,
        evidence: ResearchEvidence,
    ) -> ResearchValidationDecision:

        def reject(reason):
            return ResearchValidationDecision(False, reason)

        if evidence.strategy_id <= 0:
            return reject("INVALID_STRATEGY_ID")

        if evidence.strategy_version < 1:
            return reject("INVALID_STRATEGY_VERSION")

        if evidence.validated_at.tzinfo is None:
            return reject("INVALID_VALIDATION_TIMESTAMP")

        now = datetime.now(timezone.utc)

        age = now - evidence.validated_at.astimezone(
            timezone.utc
        )

        if age < timedelta(0):
            return reject("FUTURE_VALIDATION_TIMESTAMP")

        if age > self.maximum_evidence_age:
            return reject("STALE_RESEARCH_EVIDENCE")

        if (
            evidence.backtest_trade_count
            < self.minimum_backtest_trades
        ):
            return reject("INSUFFICIENT_BACKTEST_TRADES")

        if (
            evidence.out_of_sample_trade_count
            < self.minimum_out_of_sample_trades
        ):
            return reject("INSUFFICIENT_OUT_OF_SAMPLE_TRADES")

        if not isfinite(evidence.backtest_sharpe):
            return reject("INVALID_BACKTEST_SHARPE")

        if not isfinite(evidence.out_of_sample_sharpe):
            return reject("INVALID_OUT_OF_SAMPLE_SHARPE")

        if (
            evidence.out_of_sample_sharpe
            < self.minimum_out_of_sample_sharpe
        ):
            return reject("LOW_OUT_OF_SAMPLE_SHARPE")

        drawdown = evidence.out_of_sample_max_drawdown_pct

        if not drawdown.is_finite() or drawdown < 0:
            return reject("INVALID_DRAWDOWN")

        if drawdown > self.maximum_drawdown_pct:
            return reject("EXCESSIVE_DRAWDOWN")

        if not evidence.optimization_completed:
            return reject("OPTIMIZATION_NOT_COMPLETED")

        if not evidence.risk_checks_passed:
            return reject("RISK_VALIDATION_FAILED")

        return ResearchValidationDecision(
            approved=True,
            reason="RESEARCH_EVIDENCE_ACCEPTED",
        )