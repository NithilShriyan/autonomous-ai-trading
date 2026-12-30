from dataclasses import dataclass
from math import isfinite

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models import (
    StrategyVersion,
    StrategyExperiment,
    BacktestResult,
)


@dataclass(frozen=True)
class PersistedValidationResult:
    approved: bool
    reason: str


class PersistedResearchValidator:
    """
    Verify strategy research against stored database records.

    PAPER TRADING ONLY.
    """

    def __init__(self, session: Session):
        self.session = session

    def validate(
        self,
        strategy_id: int,
        strategy_version: int,
    ) -> PersistedValidationResult:

        def reject(reason: str):
            return PersistedValidationResult(
                approved=False,
                reason=reason,
            )

        if strategy_id <= 0 or strategy_version < 1:
            return reject("INVALID_STRATEGY_REFERENCE")

        version = self.session.scalar(
            select(StrategyVersion).where(
                StrategyVersion.strategy_id == strategy_id,
                StrategyVersion.version == strategy_version,
            )
        )

        if version is None:
            return reject("STRATEGY_VERSION_NOT_FOUND")

        if (
            not isinstance(version.parameters, dict)
            or version.parameters.get("execution_authorized") is not True
        ):
            return reject("STRATEGY_EXECUTION_NOT_AUTHORIZED")

        experiments = list(
            self.session.scalars(
                select(StrategyExperiment).where(
                    StrategyExperiment.strategy_version_id
                    == version.id
                )
            ).all()
        )

        if not experiments:
            return reject("NO_RESEARCH_EXPERIMENTS")

        completed = [
            experiment
            for experiment in experiments
            if experiment.status == "COMPLETED"
        ]

        if not completed:
            return reject("NO_COMPLETED_EXPERIMENTS")

        results = []

        for experiment in completed:
            backtest = self.session.scalar(
                select(BacktestResult).where(
                    BacktestResult.experiment_id == experiment.id
                )
            )

            if backtest is not None:
                results.append((experiment, backtest))

        if not results:
            return reject("NO_BACKTEST_RESULTS")

        out_of_sample_results = [
            (experiment, backtest)
            for experiment, backtest in results
            if (
                experiment.experiment_type == "OUT_OF_SAMPLE"
                and isinstance(experiment.metrics, dict)
                and experiment.metrics.get("eligible") is True
            )
        ]

        if not out_of_sample_results:
            return reject("NO_OUT_OF_SAMPLE_VALIDATION")

        for _, result in out_of_sample_results:

            if result.total_trades < 10:
                continue

            if not isfinite(result.max_drawdown):
                continue

            if result.max_drawdown > 0.20:
                continue

            if (
                result.sharpe_ratio is None
                or not isfinite(result.sharpe_ratio)
                or result.sharpe_ratio < 0.5
            ):
                continue

            return PersistedValidationResult(
                approved=True,
                reason="PERSISTED_RESEARCH_VALIDATED",
            )

        return reject("OUT_OF_SAMPLE_METRICS_FAILED")