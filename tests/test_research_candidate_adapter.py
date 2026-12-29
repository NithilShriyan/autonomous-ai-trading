from decimal import Decimal

from backend.trading_worker.research_candidate_adapter import (
    ResearchCandidateAdapter,
    ValidatedResearchResult,
)


def research_result(**overrides):

    values = {
        "strategy_id": 1,
        "strategy_name": "NSE_TEST",
        "strategy_version": 1,
        "symbol": "NSE_TEST",
        "entry_price": Decimal("200"),
        "stop_loss": Decimal("195"),
        "research_score": 0.85,
        "compatible_regimes": ["TRENDING"],
        "backtest_passed": True,
        "out_of_sample_passed": True,
        "optimization_passed": True,
        "risk_validation_passed": True,
    }

    values.update(overrides)

    return ValidatedResearchResult(**values)


def test_validated_research_accepted():
    adapter = ResearchCandidateAdapter()

    candidates = adapter.convert([
        research_result()
    ])

    assert len(candidates) == 1
    assert candidates[0].strategy_id == 1
    assert candidates[0].validation_status == "PAPER_APPROVED"


def test_failed_backtest_rejected():
    adapter = ResearchCandidateAdapter()

    candidates = adapter.convert([
        research_result(backtest_passed=False)
    ])

    assert candidates == []


def test_failed_out_of_sample_rejected():
    adapter = ResearchCandidateAdapter()

    candidates = adapter.convert([
        research_result(out_of_sample_passed=False)
    ])

    assert candidates == []


def test_failed_optimization_rejected():
    adapter = ResearchCandidateAdapter()

    candidates = adapter.convert([
        research_result(optimization_passed=False)
    ])

    assert candidates == []


def test_failed_risk_validation_rejected():
    adapter = ResearchCandidateAdapter()

    candidates = adapter.convert([
        research_result(risk_validation_passed=False)
    ])

    assert candidates == []


def test_invalid_stop_loss_rejected():
    adapter = ResearchCandidateAdapter()

    candidates = adapter.convert([
        research_result(stop_loss=Decimal("205"))
    ])

    assert candidates == []


def test_missing_regime_rejected():
    adapter = ResearchCandidateAdapter()

    candidates = adapter.convert([
        research_result(compatible_regimes=[])
    ])

    assert candidates == []


def test_invalid_strategy_id_rejected():
    adapter = ResearchCandidateAdapter()

    candidates = adapter.convert([
        research_result(strategy_id=0)
    ])

    assert candidates == []


def test_invalid_ml_probability_rejected():
    adapter = ResearchCandidateAdapter()

    candidates = adapter.convert([
        research_result(ml_probability=1.5)
    ])

    assert candidates == []