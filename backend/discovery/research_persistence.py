import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.db.models import (
    BacktestResult,
    GeneratedStrategy,
    StrategyExperiment,
    StrategyVersion,
)
from backend.strategies.schema import StrategyDefinition


@dataclass(frozen=True)
class ResearchCandidateRecord:
    strategy: StrategyDefinition
    score: float
    eligible: bool
    reason: str
    metrics: dict[str, Any]


class ResearchPersistence:
    """Persist reproducible strategy research without authorizing execution."""

    def __init__(self, session: Session):
        self.session = session

    def persist_run(
        self,
        *,
        symbol: str,
        instrument_token: str,
        timeframe: str,
        start: str,
        end: str,
        candle_count: int,
        candidates: list[ResearchCandidateRecord],
        selected_strategy_name: str,
        holdout_score: float,
        holdout_eligible: bool,
        holdout_reason: str,
        holdout_metrics: dict[str, Any],
        optimization: dict[str, Any],
    ) -> str:
        run_id = uuid.uuid4().hex
        selected = next(
            (
                candidate
                for candidate in candidates
                if candidate.strategy.name == selected_strategy_name
            ),
            None,
        )
        if selected is None:
            raise ValueError("Selected research candidate not found.")

        provenance = {
            "research_run_id": run_id,
            "source": "ANGELONE_HISTORICAL",
            "symbol": symbol,
            "instrument_token": instrument_token,
            "timeframe": timeframe,
            "start": start,
            "end": end,
            "candle_count": candle_count,
            "optimization": optimization,
        }

        for candidate in candidates:
            version = self._persist_candidate(
                candidate=candidate,
                provenance=provenance,
            )
            self._persist_experiment(
                version=version,
                experiment_type="TRAINING",
                metrics={
                    **candidate.metrics,
                    "score": candidate.score,
                    "eligible": candidate.eligible,
                    "reason": candidate.reason,
                    "provenance": provenance,
                },
            )

            if candidate.strategy.name == selected_strategy_name:
                self._persist_experiment(
                    version=version,
                    experiment_type="OUT_OF_SAMPLE",
                    metrics={
                        **holdout_metrics,
                        "score": holdout_score,
                        "eligible": holdout_eligible,
                        "reason": holdout_reason,
                        "provenance": provenance,
                    },
                )

        self.session.commit()
        return run_id

    def _persist_candidate(
        self,
        *,
        candidate: ResearchCandidateRecord,
        provenance: dict[str, Any],
    ) -> StrategyVersion:
        definition = candidate.strategy.model_dump(
            mode="json",
            exclude={"name", "version"},
        )
        fingerprint = hashlib.sha256(
            json.dumps(
                definition,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        strategy_name = (
            f"{candidate.strategy.name}_{provenance['symbol']}_"
            f"{provenance['timeframe']}_{fingerprint[:12]}"
        )
        strategy = self.session.scalar(
            select(GeneratedStrategy).where(
                GeneratedStrategy.name == strategy_name
            )
        )
        if strategy is None:
            strategy = GeneratedStrategy(
                name=strategy_name,
                status="CANDIDATE",
            )
            self.session.add(strategy)
            self.session.flush()

        latest_version = self.session.scalar(
            select(func.max(StrategyVersion.version)).where(
                StrategyVersion.strategy_id == strategy.id
            )
        )
        version = StrategyVersion(
            strategy_id=strategy.id,
            version=(latest_version or 0) + 1,
            rules=candidate.strategy.model_dump(mode="json"),
            parameters={
                "research_fingerprint": fingerprint,
                "research_provenance": provenance,
                "execution_authorized": False,
            },
        )
        self.session.add(version)
        self.session.flush()
        return version

    def _persist_experiment(
        self,
        *,
        version: StrategyVersion,
        experiment_type: str,
        metrics: dict[str, Any],
    ) -> None:
        experiment = StrategyExperiment(
            strategy_version_id=version.id,
            experiment_type=experiment_type,
            status="COMPLETED",
            metrics=metrics,
        )
        self.session.add(experiment)
        self.session.flush()
        self.session.add(
            BacktestResult(
                experiment_id=experiment.id,
                net_profit=float(metrics["net_profit"]),
                win_rate=float(metrics["win_rate"]),
                profit_factor=(
                    float(metrics["profit_factor"])
                    if metrics.get("profit_factor") is not None
                    else None
                ),
                max_drawdown=float(metrics["max_drawdown"]),
                sharpe_ratio=(
                    float(metrics["sharpe_ratio_unannualized"])
                    if metrics.get("sharpe_ratio_unannualized") is not None
                    else None
                ),
                total_trades=int(metrics["number_of_trades"]),
            )
        )
