"""Tests for HMM training, filtering, and regime stability."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from hmmlearn.hmm import GaussianHMM

from backend.core.trading_settings import TradingSettings
from backend.market_regime import hmm_engine
from backend.market_regime.feature_engineering import (
    FEATURE_COLUMNS,
    create_regime_features,
)
from backend.market_regime.hmm_engine import (
    HMMRegimeEngine,
    NoValidHMMCandidateError,
    _candidate_converged,
    _filter_rows,
    _parameter_count,
)
from backend.market_regime.models import RegimeInfo


class FakeMonitor:
    converged = True
    iter = 12
    history = [-1.0, -0.9995]


class FakeGaussianHMM:
    fit_calls = 0
    all_converged = True

    def __init__(self, n_components, **kwargs):
        self.n_components = n_components
        self.n_iter = kwargs.get("n_iter", 500)
        self.tol = kwargs.get("tol", 1e-3)

    def fit(self, observations):
        type(self).fit_calls += 1
        feature_count = observations.shape[1]
        self.startprob_ = np.full(self.n_components, 1 / self.n_components)
        self.transmat_ = np.full(
            (self.n_components, self.n_components),
            1 / self.n_components,
        )
        self.means_ = np.zeros((self.n_components, feature_count))
        self.means_[:, 0] = np.linspace(-1.5, 1.5, self.n_components)
        self.covars_ = np.repeat(
            (np.eye(feature_count) * 0.4)[np.newaxis, :, :],
            self.n_components,
            axis=0,
        )
        self.monitor_ = FakeMonitor()
        self.monitor_.converged = type(self).all_converged
        return self

    def score(self, observations):
        return -float(len(observations))

    def predict(self, *_args, **_kwargs):
        raise AssertionError("Viterbi prediction must not be used")

    def predict_proba(self, *_args, **_kwargs):
        raise AssertionError("Smoothed posterior must not be used")


def make_features(count=600, freq="D"):
    rng = np.random.default_rng(17)
    values = rng.normal(0, 0.15, size=(count, len(FEATURE_COLUMNS)))
    values[:, 0] = np.tile(np.linspace(-2, 2, 20), count // 20 + 1)[:count]
    return pd.DataFrame(
        values,
        index=pd.date_range(
            "2025-01-01",
            periods=count,
            freq=freq,
            tz="UTC",
        ),
        columns=FEATURE_COLUMNS,
    )


@pytest.fixture
def fake_model_factory(monkeypatch):
    FakeGaussianHMM.fit_calls = 0
    FakeGaussianHMM.all_converged = True
    monkeypatch.setattr(hmm_engine, "GaussianHMM", FakeGaussianHMM)
    return FakeGaussianHMM


def test_training_selects_lowest_bic_valid_candidate_and_logs_diagnostics(
    fake_model_factory,
):
    features = make_features()
    returns = pd.Series(features["log_return_1"] * 0.01, index=features.index)
    engine = HMMRegimeEngine()

    engine.fit(features, returns)

    assert FakeGaussianHMM.fit_calls == 50
    assert engine.model.n_components == 3
    assert engine.training_metadata["converged"] is True
    assert engine.training_metadata["parameter_count"] == _parameter_count(3, 14)
    assert len(engine.training_metadata["candidate_trials"]) == 50
    assert {
        trial["state_count"]
        for trial in engine.training_metadata["candidate_trials"]
    } == {3, 4, 5, 6, 7}
    assert all(
        trial["bars_per_state"]
        for trial in engine.training_metadata["candidate_trials"]
        if trial["valid"]
    )
    assert {info.regime_name for info in engine.regime_infos} == {
        "BEAR",
        "NEUTRAL",
        "BULL",
    }
    return_means = sorted(info.expected_return for info in engine.regime_infos)
    return_labels = {
        info.regime_name: info.expected_return
        for info in engine.regime_infos
    }
    assert return_labels["BEAR"] <= return_labels["NEUTRAL"]
    assert return_labels["NEUTRAL"] <= return_labels["BULL"]
    assert len(return_means) == 3


def test_display_labels_follow_return_rank_for_three_through_seven_states():
    expected_labels = {
        3: ("BEAR", "NEUTRAL", "BULL"),
        4: ("CRASH", "BEAR", "BULL", "EUPHORIA"),
        5: ("CRASH", "BEAR", "NEUTRAL", "BULL", "EUPHORIA"),
        6: (
            "CRASH",
            "STRONG_BEAR",
            "WEAK_BEAR",
            "WEAK_BULL",
            "STRONG_BULL",
            "EUPHORIA",
        ),
        7: (
            "CRASH",
            "STRONG_BEAR",
            "WEAK_BEAR",
            "NEUTRAL",
            "WEAK_BULL",
            "STRONG_BULL",
            "EUPHORIA",
        ),
    }
    engine = HMMRegimeEngine()

    for state_count, labels in expected_labels.items():
        probabilities = np.eye(state_count).repeat(10, axis=0)
        raw_returns = np.repeat(np.arange(state_count), 10)

        label_by_state, infos = engine._build_regime_infos(
            probabilities,
            raw_returns,
        )

        assert tuple(label_by_state[state_id] for state_id in range(state_count)) == labels
        assert {
            info.regime_id: info.regime_name for info in infos
        } == label_by_state


def test_candidates_that_do_not_converge_fail_closed(fake_model_factory):
    FakeGaussianHMM.all_converged = False
    features = make_features()

    with pytest.raises(NoValidHMMCandidateError):
        HMMRegimeEngine().fit(
            features,
            pd.Series(np.zeros(len(features)), index=features.index),
        )


def test_max_iteration_requires_likelihood_tolerance():
    model = SimpleNamespace(
        monitor_=SimpleNamespace(
            converged=True,
            iter=500,
            history=[-100.0, -99.0],
        ),
        n_iter=500,
        tol=1e-3,
    )

    assert not _candidate_converged(model)

    model.monitor_.history = [-100.0, -99.9995]
    assert _candidate_converged(model)

    model.monitor_.history = [-99.0, -100.0]
    assert not _candidate_converged(model)


def test_real_hmm_candidate_fitting_selects_valid_model():
    rng = np.random.default_rng(23)
    state_ids = np.tile(np.repeat(np.arange(3), 200), 1)
    observations = rng.normal(
        0,
        0.2,
        size=(len(state_ids), len(FEATURE_COLUMNS)),
    )
    observations[:, 0] += np.choose(state_ids, [-2.0, 0.0, 2.0])
    observations[:, 1] += np.choose(state_ids, [1.0, -1.0, 1.0])
    timestamps = pd.date_range(
        "2024-01-01",
        periods=len(state_ids),
        freq="D",
        tz="UTC",
    )
    features = pd.DataFrame(
        observations,
        index=timestamps,
        columns=FEATURE_COLUMNS,
    )
    returns = pd.Series(
        np.choose(state_ids, [-0.002, 0.0, 0.002]),
        index=timestamps,
    )
    settings = TradingSettings.model_validate(
        {"hmm": {"n_candidates": 3, "n_init": 1, "max_iter": 100}}
    )

    engine = HMMRegimeEngine(settings).fit(features, returns)

    assert engine.training_metadata["converged"]
    assert len(engine.training_metadata["candidate_trials"]) == 3
    assert engine.training_metadata["state_count"] in (3, 4, 5)
    assert min(engine.training_metadata["bars_per_state"]) >= 28


def test_intraday_training_requires_six_months_of_five_minute_bars(
    fake_model_factory,
):
    features = make_features(504)
    engine = HMMRegimeEngine()

    with pytest.raises(ValueError, match="expected_at_least_9450"):
        engine.fit(
            features,
            np.zeros(len(features)),
            product="INTRADAY",
            timeframe="5m",
        )

    intraday_features = make_features(9450, freq="5min")
    accepted = engine._training_data(
        intraday_features,
        np.zeros(9450),
        "INTRADAY",
        "5m",
    )
    assert accepted[0].shape == (9450, len(FEATURE_COLUMNS))
    settings = TradingSettings.model_validate(
        {"hmm": {"n_candidates": 3, "n_init": 1}}
    )
    intraday_engine = HMMRegimeEngine(settings).fit(
        intraday_features,
        np.zeros(9450),
        product="INTRADAY",
        timeframe="5m",
    )
    assert intraday_engine.product == "INTRADAY"
    assert intraday_engine.timeframe == "5m"
    assert intraday_engine.training_metadata["state_count"] in (3, 4, 5)


def test_forward_filter_is_invariant_to_appended_future_bars(
    fake_model_factory,
):
    features = make_features()
    engine = HMMRegimeEngine().fit(
        features,
        pd.Series(features["log_return_1"] * 0.01, index=features.index),
    )
    cutoff = 80
    future_end = 125

    short_engine = HMMRegimeEngine()
    short_engine.model = engine.model
    short_engine.training_metadata = engine.training_metadata
    long_engine = HMMRegimeEngine()
    long_engine.model = engine.model
    long_engine.training_metadata = engine.training_metadata
    short_probabilities = short_engine.predict_regime_proba(
        features.iloc[:cutoff]
    )
    long_probabilities = long_engine.predict_regime_proba(
        features.iloc[:future_end]
    )

    np.testing.assert_allclose(
        short_probabilities,
        long_probabilities[:cutoff],
        rtol=0,
        atol=1e-12,
    )


def test_regime_at_cutoff_is_unchanged_by_future_market_bars(
    fake_model_factory,
):
    bar_count = 1250
    steps = np.arange(bar_count)
    close = 100 + steps * 0.025 + np.sin(steps / 7)
    timestamps = pd.date_range(
        "2023-01-01",
        periods=bar_count,
        freq="D",
        tz="UTC",
    )
    bars = pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": close - 0.1,
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": 1000 + steps % 31,
        }
    )
    cutoff = 1150
    short_features = create_regime_features(bars.iloc[:cutoff]).dropna()
    extended_features = create_regime_features(bars).dropna()
    extended_prefix = extended_features.loc[short_features.index]
    pd.testing.assert_frame_equal(short_features, extended_prefix)

    raw_returns = pd.Series(
        np.log(close),
        index=timestamps,
    ).diff()
    fitted = HMMRegimeEngine().fit(
        short_features,
        raw_returns.reindex(short_features.index),
    )

    short_engine = HMMRegimeEngine()
    extended_engine = HMMRegimeEngine()
    for engine in (short_engine, extended_engine):
        engine.model = fitted.model
        engine.training_metadata = fitted.training_metadata
        engine._label_by_state = fitted._label_by_state.copy()
    short_probabilities = short_engine.predict_regime_proba(short_features)
    extended_probabilities = extended_engine.predict_regime_proba(
        extended_features
    )
    np.testing.assert_allclose(
        short_probabilities[-1],
        extended_probabilities[len(short_features) - 1],
        rtol=0,
        atol=1e-12,
    )

    cutoff_timestamp = short_features.index[-1].to_pydatetime()
    short_state = short_engine.update_regime_state(
        short_probabilities[-1],
        cutoff_timestamp,
    )
    extended_state = extended_engine.update_regime_state(
        extended_probabilities[len(short_features) - 1],
        cutoff_timestamp,
    )
    assert short_state == extended_state


def test_forward_filter_cache_processes_only_appended_rows(fake_model_factory):
    features = make_features()
    engine = HMMRegimeEngine().fit(
        features,
        pd.Series(features["log_return_1"] * 0.01, index=features.index),
    )

    prefix = engine.predict_regime_proba(features.iloc[:80])
    extended = engine.predict_regime_proba(features.iloc[:120])
    full_engine = HMMRegimeEngine()
    full_engine.model = engine.model
    full_engine.training_metadata = engine.training_metadata
    expected = full_engine.predict_regime_proba(features.iloc[:120])

    np.testing.assert_allclose(prefix, extended[:80], atol=1e-12)
    np.testing.assert_allclose(expected, extended, atol=1e-12)


def test_forward_filter_works_with_a_fitted_hmmlearn_model():
    rng = np.random.default_rng(9)
    observations = rng.normal(size=(500, len(FEATURE_COLUMNS)))
    model = GaussianHMM(
        n_components=3,
        covariance_type="full",
        n_iter=20,
        min_covar=0.001,
        random_state=4,
    ).fit(observations)

    probabilities, _ = _filter_rows(model, observations[:25])

    assert probabilities.shape == (25, 3)
    np.testing.assert_allclose(probabilities.sum(axis=1), 1.0, atol=1e-8)


def test_regime_change_needs_three_bars_and_reduces_transition_size():
    engine = HMMRegimeEngine()
    engine.model = FakeGaussianHMM(3).fit(np.zeros((3, 14)))
    engine._label_by_state = {0: "BEAR", 1: "NEUTRAL", 2: "BULL"}
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    initial = engine.update_regime_state(
        np.array([0.9, 0.05, 0.05]),
        start,
    )
    first_change = engine.update_regime_state(
        np.array([0.05, 0.9, 0.05]),
        start + timedelta(days=1),
    )
    second_change = engine.update_regime_state(
        np.array([0.05, 0.9, 0.05]),
        start + timedelta(days=2),
    )
    transition_size_multiplier = engine.current_size_multiplier
    confirmed = engine.update_regime_state(
        np.array([0.05, 0.9, 0.05]),
        start + timedelta(days=3),
    )

    assert initial.is_confirmed
    assert not first_change.is_confirmed
    assert not second_change.is_confirmed
    assert transition_size_multiplier == 0.75
    assert confirmed.is_confirmed
    assert confirmed.label == "NEUTRAL"
    assert engine.current_size_multiplier == 1.0


def test_flickering_forces_uncertain_state_and_half_size():
    settings = TradingSettings.model_validate(
        {
            "hmm": {
                "flicker_window": 4,
                "flicker_threshold": 1,
            }
        }
    )
    engine = HMMRegimeEngine(settings)
    engine.model = FakeGaussianHMM(3).fit(np.zeros((3, 14)))
    engine._label_by_state = {0: "BEAR", 1: "NEUTRAL", 2: "BULL"}
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    states = (0, 1, 0, 1)
    latest = None
    for offset, state_id in enumerate(states):
        probability = np.zeros(3)
        probability[state_id] = 1
        latest = engine.update_regime_state(
            probability,
            start + timedelta(days=offset),
        )

    assert latest.label == "UNCERTAIN"
    assert not latest.is_confirmed
    assert engine.is_flickering()
    assert engine.get_regime_flicker_rate() == 1.0
    assert engine.current_size_multiplier == 0.5


def test_retraining_age_is_strictly_more_than_seven_days():
    engine = HMMRegimeEngine()
    engine.model = FakeGaussianHMM(3)
    engine.trained_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

    assert not engine.should_retrain(
        datetime(2026, 1, 8, tzinfo=timezone.utc)
    )
    assert engine.should_retrain(
        datetime(2026, 1, 8, 0, 0, 1, tzinfo=timezone.utc)
    )


def test_model_artifact_saves_model_and_metadata(tmp_path):
    observations = np.random.default_rng(5).normal(
        size=(500, len(FEATURE_COLUMNS))
    )
    model = GaussianHMM(
        n_components=3,
        covariance_type="full",
        n_iter=10,
        min_covar=0.001,
        random_state=4,
    ).fit(observations)
    engine = HMMRegimeEngine()
    engine.model = model
    engine.trained_at = datetime.now(timezone.utc)
    engine.training_metadata = {
        "product": "DELIVERY",
        "timeframe": "1d",
        "trained_at": engine.trained_at.isoformat(),
        "feature_columns": list(FEATURE_COLUMNS),
        "state_count": 3,
        "label_by_state": {
            "0": "BEAR",
            "1": "NEUTRAL",
            "2": "BULL",
        },
        "regime_infos": [
            RegimeInfo(
                regime_id=0,
                regime_name="BEAR",
                expected_return=-0.01,
                expected_volatility=0.02,
                recommended_strategy_type="LowVolBullStrategy",
                max_leverage_allowed=1.0,
                max_position_size_pct=0.95,
                min_confidence_to_act=0.55,
            ).__dict__,
            RegimeInfo(
                regime_id=1,
                regime_name="NEUTRAL",
                expected_return=0.0,
                expected_volatility=0.03,
                recommended_strategy_type="MidVolCautiousStrategy",
                max_leverage_allowed=1.0,
                max_position_size_pct=0.6,
                min_confidence_to_act=0.55,
            ).__dict__,
            RegimeInfo(
                regime_id=2,
                regime_name="BULL",
                expected_return=0.01,
                expected_volatility=0.04,
                recommended_strategy_type="HighVolDefensiveStrategy",
                max_leverage_allowed=1.0,
                max_position_size_pct=0.6,
                min_confidence_to_act=0.55,
            ).__dict__,
        ],
    }

    saved = engine.save_model(tmp_path / "regime-model.pkl")

    assert saved.exists()
    loaded = HMMRegimeEngine.load_model(saved)
    assert loaded.model.n_components == 3
    assert loaded.training_metadata["product"] == "DELIVERY"
    assert loaded.should_retrain(engine.trained_at + timedelta(days=1)) is False
