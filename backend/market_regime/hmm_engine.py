"""HMM volatility-regime training and causal filtering."""

from __future__ import annotations

import logging
import hashlib
import os
import tempfile
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import joblib
import numpy as np
import pandas as pd
from hmmlearn.hmm import GaussianHMM
from scipy.special import logsumexp

from backend.core.trading_settings import TradingSettings, load_trading_settings
from backend.market_regime.feature_engineering import FEATURE_COLUMNS
from backend.market_regime.models import RegimeInfo, RegimeState


log = logging.getLogger(__name__)

STATE_LABELS = {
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


class NoValidHMMCandidateError(RuntimeError):
    """Raised when no trained HMM candidate passes the required checks."""


def _parameter_count(state_count: int, feature_count: int) -> int:
    """Count free start, transition, mean, and full-covariance parameters."""
    return (
        state_count - 1
        + state_count * (state_count - 1)
        + state_count * feature_count
        + state_count * feature_count * (feature_count + 1) // 2
    )


def _candidate_converged(model: GaussianHMM) -> bool:
    """Require a convergence criterion, not merely exhaustion of max_iter."""
    monitor = model.monitor_
    if not monitor.converged or len(monitor.history) < 2:
        return False
    likelihood_delta = monitor.history[-1] - monitor.history[-2]
    return abs(likelihood_delta) < model.tol


def _log_emissions(
    model: GaussianHMM,
    observations: np.ndarray,
) -> np.ndarray:
    state_count, feature_count = model.means_.shape
    values = np.empty((len(observations), state_count), dtype=float)
    normalizer = feature_count * np.log(2 * np.pi)
    for state in range(state_count):
        covariance = np.asarray(model.covars_[state], dtype=float)
        cholesky = np.linalg.cholesky(covariance)
        difference = (observations - model.means_[state]).T
        standardized = np.linalg.solve(cholesky, difference)
        mahalanobis = np.square(standardized).sum(axis=0)
        log_determinant = 2 * np.log(np.diag(cholesky)).sum()
        values[:, state] = -0.5 * (
            normalizer + log_determinant + mahalanobis
        )
    return values


def _filter_rows(
    model: GaussianHMM,
    observations: np.ndarray,
    initial_log_alpha: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Apply only the normalized forward recursion to one or more bars."""
    if observations.ndim != 2 or len(observations) == 0:
        raise ValueError("HMM_OBSERVATIONS_MUST_BE_NONEMPTY_MATRIX")
    emissions = _log_emissions(model, observations)
    with np.errstate(divide="ignore"):
        log_start = np.where(model.startprob_ > 0, np.log(model.startprob_), -np.inf)
        log_transition = np.where(
            model.transmat_ > 0,
            np.log(model.transmat_),
            -np.inf,
        )
    alpha = initial_log_alpha
    probabilities = np.empty_like(emissions)
    for index, emission in enumerate(emissions):
        if alpha is None:
            next_alpha = log_start + emission
        else:
            next_alpha = logsumexp(
                alpha[:, np.newaxis] + log_transition,
                axis=0,
            ) + emission
        normalizer = logsumexp(next_alpha)
        if not np.isfinite(normalizer):
            raise ValueError("HMM_FORWARD_PROBABILITIES_INVALID")
        alpha = next_alpha - normalizer
        probabilities[index] = np.exp(alpha)
    return probabilities, alpha


class HMMRegimeEngine:
    """Fit valid full-covariance HMMs and infer regimes without future bars."""

    def __init__(self, settings: TradingSettings | None = None):
        self.settings = settings or load_trading_settings()
        self.model: GaussianHMM | None = None
        self.product: Literal["DELIVERY", "INTRADAY"] | None = None
        self.timeframe: Literal["1d", "5m"] | None = None
        self.trained_at: datetime | None = None
        self.training_metadata: dict = {}
        self.regime_infos: list[RegimeInfo] = []
        self._label_by_state: dict[int, str] = {}
        self._reset_prediction_state()

    def _reset_prediction_state(self) -> None:
        self._cached_features: np.ndarray | None = None
        self._cached_index: pd.Index | None = None
        self._cached_probabilities: np.ndarray | None = None
        self._cached_log_alpha: np.ndarray | None = None
        self._confirmed_state_id: int | None = None
        self._pending_state_id: int | None = None
        self._pending_bars = 0
        self._confirmed_bars = 0
        self._state_history: deque[int] = deque(
            maxlen=self.settings.hmm.flicker_window
        )
        self._last_state: RegimeState | None = None
        self._last_state_timestamp: datetime | None = None
        self.current_size_multiplier = 1.0

    def reset_filter(self) -> None:
        """Forget cached forward probabilities after a data/model change."""
        self._cached_features = None
        self._cached_index = None
        self._cached_probabilities = None
        self._cached_log_alpha = None

    def _reset_after_fit(self) -> None:
        self._reset_prediction_state()

    def _training_data(
        self,
        features: pd.DataFrame,
        raw_returns: pd.Series | np.ndarray,
        product: str,
        timeframe: str,
    ) -> tuple[np.ndarray, np.ndarray]:
        expected_timeframe = "1d" if product == "DELIVERY" else "5m"
        if product not in ("DELIVERY", "INTRADAY") or timeframe != expected_timeframe:
            raise ValueError("HMM_PRODUCT_TIMEFRAME_MISMATCH")
        minimum_bars = (
            self.settings.hmm.min_train_bars
            if product == "DELIVERY"
            else self.settings.hmm.min_intraday_train_bars
        )
        if not isinstance(features, pd.DataFrame):
            raise TypeError("HMM_FEATURES_MUST_BE_A_DATAFRAME")
        if tuple(features.columns) != FEATURE_COLUMNS:
            raise ValueError("HMM_FEATURE_COLUMNS_DO_NOT_MATCH_FEATURE_PIPELINE")
        if features.empty or not features.index.is_unique:
            raise ValueError("HMM_FEATURE_INDEX_MUST_BE_NONEMPTY_AND_UNIQUE")
        if not features.index.is_monotonic_increasing:
            raise ValueError("HMM_FEATURES_MUST_BE_TIME_ORDERED")
        matrix = features.to_numpy(dtype=float)
        if not np.isfinite(matrix).all():
            raise ValueError("HMM_FEATURES_MUST_BE_FINITE")
        if len(matrix) < minimum_bars:
            raise ValueError(
                f"INSUFFICIENT_{product}_TRAINING_BARS:"
                f"expected_at_least_{minimum_bars}_got_{len(matrix)}"
            )
        if isinstance(raw_returns, pd.Series):
            if not raw_returns.index.equals(features.index):
                raise ValueError("HMM_RAW_RETURNS_INDEX_MISMATCH")
            returns = raw_returns.to_numpy(dtype=float)
        else:
            returns = np.asarray(raw_returns, dtype=float)
        if returns.ndim != 1 or len(returns) != len(matrix):
            raise ValueError("HMM_RAW_RETURNS_LENGTH_MISMATCH")
        if not np.isfinite(returns).all():
            raise ValueError("HMM_RAW_RETURNS_MUST_BE_FINITE")
        return matrix, returns

    def fit(
        self,
        features: pd.DataFrame,
        raw_returns: pd.Series | np.ndarray,
        product: Literal["DELIVERY", "INTRADAY"] | None = None,
        timeframe: Literal["1d", "5m"] | None = None,
    ) -> HMMRegimeEngine:
        """Train 10 initializations for each configured 3–7 state candidate."""
        selected_product = product or self.settings.broker.product
        selected_timeframe = timeframe or (
            "1d" if selected_product == "DELIVERY" else "5m"
        )
        observations, returns = self._training_data(
            features,
            raw_returns,
            selected_product,
            selected_timeframe,
        )

        trials: list[dict] = []
        candidates: list[tuple[float, GaussianHMM, dict, np.ndarray]] = []
        max_state_count = min(7, 2 + self.settings.hmm.n_candidates)
        for state_count in range(3, max_state_count + 1):
            for initialization in range(self.settings.hmm.n_init):
                report: dict | None = None
                candidate = GaussianHMM(
                    n_components=state_count,
                    covariance_type="full",
                    n_iter=self.settings.hmm.max_iter,
                    tol=1e-3,
                    min_covar=self.settings.hmm.min_covar,
                    random_state=42 + initialization,
                )
                try:
                    candidate.fit(observations)
                    converged = _candidate_converged(candidate)
                    log_likelihood = float(candidate.score(observations))
                    parameter_count = _parameter_count(
                        state_count,
                        observations.shape[1],
                    )
                    bic = float(
                        -2 * log_likelihood
                        + parameter_count * np.log(len(observations))
                    )
                    report = {
                        "state_count": state_count,
                        "initialization": initialization,
                        "log_likelihood": log_likelihood,
                        "bic": bic,
                        "converged": converged,
                        "parameter_count": parameter_count,
                        "bars_per_state": [],
                        "valid": False,
                    }
                    if not np.isfinite(log_likelihood) or not np.isfinite(bic):
                        report["reason"] = "NONFINITE_SCORE"
                        trials.append(report)
                        log.warning(
                            "HMM candidate states=%d init=%d "
                            "log_likelihood=%s bic=%s converged=%s valid=false",
                            state_count,
                            initialization,
                            log_likelihood,
                            bic,
                            converged,
                        )
                        continue
                    if not converged:
                        report["reason"] = "NOT_CONVERGED"
                        trials.append(report)
                        log.info(
                            "HMM candidate states=%d init=%d "
                            "log_likelihood=%.6f bic=%.6f converged=false",
                            state_count,
                            initialization,
                            log_likelihood,
                            bic,
                        )
                        continue
                    for covariance in np.asarray(candidate.covars_):
                        np.linalg.cholesky(covariance)
                    probabilities, _ = _filter_rows(candidate, observations)
                    hard_states = probabilities.argmax(axis=1)
                    occupancy = np.bincount(
                        hard_states,
                        minlength=state_count,
                    )
                    report["bars_per_state"] = occupancy.astype(int).tolist()
                    if (occupancy < self.settings.hmm.min_bars_per_state).any():
                        report["reason"] = "STATE_HAS_TOO_FEW_BARS"
                        trials.append(report)
                        log.info(
                            "HMM candidate states=%d init=%d "
                            "log_likelihood=%.6f bic=%.6f converged=true "
                            "parameters=%d bars_per_state=%s valid=false",
                            state_count,
                            initialization,
                            log_likelihood,
                            bic,
                            parameter_count,
                            report["bars_per_state"],
                        )
                        continue
                    report["valid"] = True
                    trials.append(report)
                    candidates.append((bic, candidate, report, probabilities))
                    log.info(
                        "HMM candidate states=%d init=%d "
                        "log_likelihood=%.6f bic=%.6f converged=true "
                        "parameters=%d bars_per_state=%s valid=true",
                        state_count,
                        initialization,
                        log_likelihood,
                        bic,
                        parameter_count,
                        report["bars_per_state"],
                    )
                except (ValueError, np.linalg.LinAlgError, FloatingPointError) as exc:
                    if report is None:
                        report = {
                            "state_count": state_count,
                            "initialization": initialization,
                            "log_likelihood": None,
                            "bic": None,
                            "converged": False,
                            "parameter_count": _parameter_count(
                                state_count,
                                observations.shape[1],
                            ),
                            "bars_per_state": [],
                            "valid": False,
                        }
                    report["reason"] = type(exc).__name__
                    trials.append(report)
                    log.warning(
                        "HMM candidate states=%d init=%d "
                        "log_likelihood=%s bic=%s converged=%s "
                        "parameters=%d failed=%s",
                        state_count,
                        initialization,
                        report["log_likelihood"],
                        report["bic"],
                        report["converged"],
                        report["parameter_count"],
                        type(exc).__name__,
                    )

        if not candidates:
            raise NoValidHMMCandidateError(
                "No HMM candidate converged with positive-definite covariance "
                "and at least "
                f"{self.settings.hmm.min_bars_per_state} assigned bars per state."
            )

        best_bic, best_model, best_report, probabilities = min(
            candidates,
            key=lambda item: item[0],
        )
        self.model = best_model
        self.product = selected_product
        self.timeframe = selected_timeframe
        self.trained_at = datetime.now(timezone.utc)
        self._label_by_state, self.regime_infos = self._build_regime_infos(
            probabilities,
            returns,
        )
        model_digest = hashlib.sha256()
        model_digest.update(selected_product.encode("ascii"))
        model_digest.update(selected_timeframe.encode("ascii"))
        for parameters in (
            best_model.startprob_,
            best_model.transmat_,
            best_model.means_,
            best_model.covars_,
        ):
            model_digest.update(np.ascontiguousarray(parameters).tobytes())
        self.training_metadata = {
            "product": selected_product,
            "timeframe": selected_timeframe,
            "model_version": model_digest.hexdigest(),
            "trained_at": self.trained_at.isoformat(),
            "state_count": int(best_model.n_components),
            "feature_columns": list(FEATURE_COLUMNS),
            "log_likelihood": float(best_report["log_likelihood"]),
            "bic": float(best_bic),
            "converged": bool(best_report["converged"]),
            "parameter_count": int(best_report["parameter_count"]),
            "bars_per_state": list(best_report["bars_per_state"]),
            "label_by_state": {
                str(state_id): label
                for state_id, label in self._label_by_state.items()
            },
            "regime_infos": [
                info.__dict__ for info in self.regime_infos
            ],
            "candidate_trials": trials,
        }
        self._reset_after_fit()
        self.update_regime_infos(self.regime_infos)
        return self

    def _build_regime_infos(
        self,
        probabilities: np.ndarray,
        raw_returns: np.ndarray,
    ) -> tuple[dict[int, str], list[RegimeInfo]]:
        state_count = probabilities.shape[1]
        expected_returns: dict[int, float] = {}
        expected_volatility: dict[int, float] = {}
        for state_id in range(state_count):
            weights = probabilities[:, state_id]
            total_weight = float(weights.sum())
            if total_weight <= 0:
                raise ValueError("HMM_STATE_HAS_ZERO_FILTERED_WEIGHT")
            mean = float(np.average(raw_returns, weights=weights))
            variance = float(
                np.average(np.square(raw_returns - mean), weights=weights)
            )
            expected_returns[state_id] = mean
            expected_volatility[state_id] = float(np.sqrt(max(variance, 0)))

        ordered_by_return = sorted(
            range(state_count),
            key=lambda state: expected_returns[state],
        )
        labels = STATE_LABELS[state_count]
        label_by_state = {
            state_id: labels[rank]
            for rank, state_id in enumerate(ordered_by_return)
        }
        ordered_by_volatility = sorted(
            range(state_count),
            key=lambda state: expected_volatility[state],
        )
        infos: list[RegimeInfo] = []
        for volatility_rank, state_id in enumerate(ordered_by_volatility):
            relative_rank = volatility_rank / max(state_count - 1, 1)
            if relative_rank <= 1 / 3:
                strategy_type = "LowVolBullStrategy"
                size = self.settings.strategy.low_vol_allocation
                leverage = (
                    self.settings.strategy.low_vol_leverage
                    if self.settings.strategy.allow_low_vol_leverage
                    else 1.0
                )
            elif relative_rank >= 2 / 3:
                strategy_type = "HighVolDefensiveStrategy"
                size = self.settings.strategy.high_vol_allocation
                leverage = 1.0
            else:
                strategy_type = "MidVolCautiousStrategy"
                size = self.settings.strategy.mid_vol_allocation_no_trend
                leverage = 1.0
            infos.append(
                RegimeInfo(
                    regime_id=state_id,
                    regime_name=label_by_state[state_id],
                    expected_return=expected_returns[state_id],
                    expected_volatility=expected_volatility[state_id],
                    recommended_strategy_type=strategy_type,
                    max_leverage_allowed=float(
                        min(leverage, self.settings.risk.max_leverage)
                    ),
                    max_position_size_pct=float(size),
                    min_confidence_to_act=self.settings.hmm.min_confidence,
                )
            )
        return label_by_state, infos

    def update_regime_infos(self, infos: list[RegimeInfo]) -> None:
        """Replace the public state metadata following each model retraining."""
        self.regime_infos = list(infos)

    def _validated_inference_features(
        self,
        features: pd.DataFrame | np.ndarray,
    ) -> tuple[np.ndarray, pd.Index | None]:
        if self.model is None:
            raise ValueError("HMM_MODEL_NOT_FITTED")
        if isinstance(features, pd.DataFrame):
            if tuple(features.columns) != tuple(
                self.training_metadata.get("feature_columns", FEATURE_COLUMNS)
            ):
                raise ValueError("HMM_FEATURE_COLUMNS_DO_NOT_MATCH_MODEL")
            if not features.index.is_unique or not features.index.is_monotonic_increasing:
                raise ValueError("HMM_FEATURE_INDEX_MUST_BE_TIME_ORDERED")
            index: pd.Index | None = features.index.copy()
            observations = features.to_numpy(dtype=float)
        else:
            index = None
            observations = np.asarray(features, dtype=float)
        if (
            observations.ndim != 2
            or observations.shape[1] != self.model.means_.shape[1]
            or len(observations) == 0
        ):
            raise ValueError("HMM_INFERENCE_FEATURE_SHAPE_INVALID")
        if not np.isfinite(observations).all():
            raise ValueError("HMM_INFERENCE_FEATURES_MUST_BE_FINITE")
        return observations, index

    def predict_regime_proba(
        self,
        features_up_to_now: pd.DataFrame | np.ndarray,
    ) -> np.ndarray:
        """Return filtered posteriors for all supplied bars; cache append-only data."""
        observations, index = self._validated_inference_features(features_up_to_now)
        can_reuse = (
            index is not None
            and self._cached_index is not None
            and self._cached_features is not None
            and self._cached_probabilities is not None
            and self._cached_log_alpha is not None
            and len(index) >= len(self._cached_index)
            and index[: len(self._cached_index)].equals(self._cached_index)
            and np.array_equal(
                observations[: len(self._cached_features)],
                self._cached_features,
            )
        )
        if can_reuse:
            prefix_length = len(self._cached_features)
            if prefix_length == len(observations):
                return self._cached_probabilities.copy()
            probabilities, final_alpha = _filter_rows(
                self.model,
                observations[prefix_length:],
                self._cached_log_alpha,
            )
            all_probabilities = np.vstack(
                [self._cached_probabilities, probabilities]
            )
        else:
            all_probabilities, final_alpha = _filter_rows(
                self.model,
                observations,
            )
        if index is not None:
            self._cached_features = observations.copy()
            self._cached_index = index
            self._cached_probabilities = all_probabilities.copy()
            self._cached_log_alpha = final_alpha.copy()
        return all_probabilities

    def predict_regime_filtered(
        self,
        features_up_to_now: pd.DataFrame | np.ndarray,
    ) -> np.ndarray:
        """Return only the latest forward-filtered regime probability vector."""
        return self.predict_regime_proba(features_up_to_now)[-1].copy()

    def predict_state(
        self,
        features_up_to_now: pd.DataFrame,
    ) -> RegimeState:
        """Filter completed bars and update the stability state machine."""
        probabilities = self.predict_regime_filtered(features_up_to_now)
        timestamp = features_up_to_now.index[-1]
        if isinstance(timestamp, pd.Timestamp):
            timestamp = timestamp.to_pydatetime()
        if not isinstance(timestamp, datetime):
            raise ValueError("HMM_STATE_REQUIRES_DATETIME_INDEX")
        return self.update_regime_state(probabilities, timestamp)

    def update_regime_state(
        self,
        probabilities: np.ndarray,
        timestamp: datetime | None = None,
    ) -> RegimeState:
        """Apply three-bar confirmation and the configured flicker safety gate."""
        values = np.asarray(probabilities, dtype=float)
        if self.model is None:
            raise ValueError("HMM_MODEL_NOT_FITTED")
        if (
            values.shape != (self.model.n_components,)
            or not np.isfinite(values).all()
            or (values < 0).any()
            or not np.isclose(values.sum(), 1.0, atol=1e-6)
        ):
            raise ValueError("HMM_STATE_PROBABILITIES_INVALID")
        observed_at = timestamp or datetime.now(timezone.utc)
        if observed_at.tzinfo is None or observed_at.utcoffset() is None:
            raise ValueError("HMM_STATE_TIMESTAMP_MUST_BE_TIMEZONE_AWARE")
        observed_at = observed_at.astimezone(timezone.utc)
        if self._last_state_timestamp == observed_at and self._last_state is not None:
            return self._last_state
        if (
            self._last_state_timestamp is not None
            and observed_at < self._last_state_timestamp
        ):
            raise ValueError("HMM_STATE_TIMESTAMP_MUST_INCREASE")

        candidate_id = int(values.argmax())
        self._state_history.append(candidate_id)
        if self._confirmed_state_id is None:
            self._confirmed_state_id = candidate_id
            self._confirmed_bars = 1
            is_confirmed = True
            consecutive_bars = 1
        elif candidate_id == self._confirmed_state_id:
            self._pending_state_id = None
            self._pending_bars = 0
            self._confirmed_bars += 1
            is_confirmed = True
            consecutive_bars = self._confirmed_bars
        else:
            if candidate_id == self._pending_state_id:
                self._pending_bars += 1
            else:
                self._pending_state_id = candidate_id
                self._pending_bars = 1
                log.warning(
                    "HMM regime change detected from state %d to %d",
                    self._confirmed_state_id,
                    candidate_id,
                )
            if self._pending_bars >= self.settings.hmm.stability_bars:
                self._confirmed_state_id = candidate_id
                self._confirmed_bars = self._pending_bars
                self._pending_state_id = None
                self._pending_bars = 0
                is_confirmed = True
                consecutive_bars = self._confirmed_bars
                log.info("HMM regime state %d confirmed", candidate_id)
            else:
                is_confirmed = False
                consecutive_bars = self._pending_bars

        flickering = self.is_flickering()
        if flickering:
            is_confirmed = False
            self.current_size_multiplier = (
                self.settings.strategy.uncertainty_size_mult
            )
            label = "UNCERTAIN"
        elif not is_confirmed:
            self.current_size_multiplier = 0.75
            label = self._label_by_state[candidate_id]
        else:
            self.current_size_multiplier = 1.0
            label = self._label_by_state[candidate_id]
        state_probabilities = {
            self._label_by_state[state_id]: float(values[state_id])
            for state_id in range(len(values))
        }
        self._last_state = RegimeState(
            label=label,
            state_id=candidate_id,
            probability=float(values[candidate_id]),
            state_probabilities=state_probabilities,
            timestamp=observed_at,
            is_confirmed=is_confirmed,
            consecutive_bars=consecutive_bars,
        )
        self._last_state_timestamp = observed_at
        return self._last_state

    def get_regime_stability(self) -> float:
        """Return the current confirmation fraction, or zero if unavailable."""
        if self._last_state is None:
            return 0.0
        if self.is_flickering():
            return 0.0
        if self._last_state.is_confirmed:
            return 1.0
        return min(
            self._pending_bars / self.settings.hmm.stability_bars,
            1.0,
        )

    def get_transition_matrix(self) -> np.ndarray:
        """Return a defensive copy of the fitted Markov transition matrix."""
        if self.model is None:
            raise ValueError("HMM_MODEL_NOT_FITTED")
        return self.model.transmat_.copy()

    def detect_regime_change(self) -> bool:
        """Report whether a new state is awaiting multi-bar confirmation."""
        return self._pending_state_id is not None

    def get_regime_flicker_rate(self) -> float:
        """Return state transitions per observed bar in the rolling window."""
        if len(self._state_history) < 2:
            return 0.0
        changes = sum(
            previous != current
            for previous, current in zip(
                self._state_history,
                list(self._state_history)[1:],
            )
        )
        return changes / (len(self._state_history) - 1)

    def is_flickering(self) -> bool:
        """Force uncertainty when state switches exceed the rolling threshold."""
        if len(self._state_history) < 2:
            return False
        changes = sum(
            previous != current
            for previous, current in zip(
                self._state_history,
                list(self._state_history)[1:],
            )
        )
        return changes > self.settings.hmm.flicker_threshold

    def should_retrain(self, now: datetime | None = None) -> bool:
        """Retrain when no model exists or it is more than seven days old."""
        if self.model is None or self.trained_at is None:
            return True
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None or current_time.utcoffset() is None:
            raise ValueError("HMM_RETRAIN_CLOCK_MUST_BE_TIMEZONE_AWARE")
        return (
            current_time.astimezone(timezone.utc) - self.trained_at
            > timedelta(days=7)
        )

    def save_model(self, path: str | Path) -> Path:
        """Atomically save the fitted model and metadata to a trusted local file."""
        if self.model is None or not self.training_metadata:
            raise ValueError("HMM_MODEL_NOT_FITTED")
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{target.name}.",
            suffix=".tmp",
            dir=target.parent,
        )
        os.close(file_descriptor)
        try:
            joblib.dump(
                {
                    "model": self.model,
                    "metadata": self.training_metadata,
                },
                temporary_name,
                compress=3,
            )
            os.replace(temporary_name, target)
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)
        return target

    @classmethod
    def load_model(
        cls,
        path: str | Path,
        settings: TradingSettings | None = None,
    ) -> HMMRegimeEngine:
        """Load a trusted model artifact; never deserialize untrusted pickle files."""
        payload = joblib.load(path)
        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("model"), GaussianHMM)
            or not isinstance(payload.get("metadata"), dict)
        ):
            raise ValueError("HMM_MODEL_ARTIFACT_INVALID")
        metadata = payload["metadata"]
        required_metadata = {
            "product",
            "timeframe",
            "trained_at",
            "state_count",
            "feature_columns",
            "label_by_state",
            "regime_infos",
        }
        if not required_metadata.issubset(metadata):
            raise ValueError("HMM_MODEL_METADATA_INCOMPLETE")
        engine = cls(settings=settings)
        engine.model = payload["model"]
        engine.product = metadata["product"]
        engine.timeframe = metadata["timeframe"]
        engine.trained_at = datetime.fromisoformat(metadata["trained_at"])
        engine.training_metadata = metadata
        engine._label_by_state = {
            int(state_id): label
            for state_id, label in metadata["label_by_state"].items()
        }
        engine.update_regime_infos(
            [RegimeInfo(**info) for info in metadata["regime_infos"]]
        )
        return engine
