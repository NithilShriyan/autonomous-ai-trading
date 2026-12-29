from datetime import datetime, timedelta, timezone
from decimal import Decimal

from backend.trading_worker.research_validation import (
    ResearchEvidence,
    ResearchEvidenceValidator,
)


def evidence(**overrides):
    values = {
        "strategy_id": 1,
        "strategy_version": 1,
        "backtest_trade_count": 50,
        "out_of_sample_trade_count": 20,
        "backtest_sharpe": 1.2,
        "out_of_sample_sharpe": 0.8,
        "out_of_sample_max_drawdown_pct": Decimal("10"),
        "optimization_completed": True,
        "risk_checks_passed": True,
        "validated_at": datetime.now(timezone.utc),
    }

    values.update(overrides)

    return ResearchEvidence(**values)


def test_valid_research_approved():
    result = ResearchEvidenceValidator().validate(
        evidence()
    )

    assert result.approved


def test_insufficient_backtest_rejected():
    result = ResearchEvidenceValidator().validate(
        evidence(backtest_trade_count=5)
    )

    assert not result.approved


def test_insufficient_out_of_sample_rejected():
    result = ResearchEvidenceValidator().validate(
        evidence(out_of_sample_trade_count=2)
    )

    assert not result.approved


def test_low_sharpe_rejected():
    result = ResearchEvidenceValidator().validate(
        evidence(out_of_sample_sharpe=0.1)
    )

    assert not result.approved


def test_excessive_drawdown_rejected():
    result = ResearchEvidenceValidator().validate(
        evidence(
            out_of_sample_max_drawdown_pct=Decimal("30")
        )
    )

    assert not result.approved


def test_stale_evidence_rejected():
    result = ResearchEvidenceValidator().validate(
        evidence(
            validated_at=(
                datetime.now(timezone.utc)
                - timedelta(days=60)
            )
        )
    )

    assert not result.approved


def test_failed_risk_checks_rejected():
    result = ResearchEvidenceValidator().validate(
        evidence(risk_checks_passed=False)
    )

    assert not result.approved