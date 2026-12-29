import pytest

from backend.trading_worker.candidate_pipeline import (
    AutonomousCandidatePipeline,
    CandidatePipelineError,
)


def test_empty_candidates():
    pipeline = AutonomousCandidatePipeline(
        candidate_provider=lambda: [],
        regime_provider=lambda: "TRENDING",
    )

    result = pipeline.run()

    assert result.generated_count == 0
    assert result.approved_count == 0
    assert result.candidates == []


def test_invalid_candidate_provider():
    pipeline = AutonomousCandidatePipeline(
        candidate_provider=lambda: None,
        regime_provider=lambda: "TRENDING",
    )

    with pytest.raises(
        CandidatePipelineError,
        match="CANDIDATE_PROVIDER_MUST_RETURN_LIST",
    ):
        pipeline.run()


def test_invalid_regime():
    pipeline = AutonomousCandidatePipeline(
        candidate_provider=lambda: [],
        regime_provider=lambda: "",
    )

    with pytest.raises(
        CandidatePipelineError,
        match="INVALID_MARKET_REGIME",
    ):
        pipeline.run()