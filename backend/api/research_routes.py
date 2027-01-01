from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
import pandas as pd

from backend.api.angelone_routes import (
    _require_admin,
    angelone,
)
from backend.brokers.angelone import AngelOneError
from backend.backtesting.engine import BacktestingEngine
from backend.core.config import get_settings
from backend.db.session import get_db
from backend.discovery.generator import AutonomousStrategyGenerator
from backend.discovery.research_persistence import (
    ResearchCandidateRecord,
    ResearchPersistence,
)
from backend.market_data.models import Timeframe
from backend.market_data.validator import (
    MarketDataValidationError,
    validate_ohlcv,
)
from backend.optimization.scoring import evaluate_strategy
from backend.optimization.optimizer import StrategyOptimizer
from backend.optimization.tournament import StrategyTournament
from backend.live_trading.broker import AngelOneLiveBroker
from backend.live_trading.config import LiveRunnerConfig


router = APIRouter(
    prefix="/api/research",
    tags=["Strategy Research"],
    dependencies=[Depends(_require_admin)],
)


class StrategyResearchRequest(BaseModel):
    symbol: str = Field(
        min_length=1,
        max_length=30,
        pattern=r"^[A-Za-z0-9.&_-]+$",
    )
    timeframe: Timeframe
    start_date: date
    end_date: date
    candidate_count: int = Field(default=16, ge=1, le=30)
    optimization_trials: int = Field(default=5, ge=1, le=30)


def _get_historical_data(
    symbol: str,
    timeframe: Timeframe,
    start: datetime,
    end: datetime,
) -> tuple[pd.DataFrame, str]:
    settings = get_settings()
    resolved = AngelOneLiveBroker(
        angelone,
        settings,
    ).resolve_instruments(
        [symbol],
        Path(LiveRunnerConfig().state_dir),
        datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
    )[symbol]
    interval = {
        Timeframe.MINUTE_5: "FIVE_MINUTE",
        Timeframe.MINUTE_15: "FIFTEEN_MINUTE",
        Timeframe.HOUR_1: "ONE_HOUR",
        Timeframe.DAY_1: "ONE_DAY",
    }[timeframe]
    candles = angelone.get_candles(
        exchange="NSE",
        symbol_token=resolved.token,
        interval=interval,
        from_date=start.strftime("%Y-%m-%d %H:%M"),
        to_date=end.strftime("%Y-%m-%d %H:%M"),
    )
    data = pd.DataFrame(
        candles,
        columns=[
            "timestamp",
            "open",
            "high",
            "low",
            "close",
            "volume",
        ],
    )
    return validate_ohlcv(data), resolved.token


@router.post("/strategies")
def research_strategies(
    request: StrategyResearchRequest,
    session: Session = Depends(get_db),
):
    if not angelone.connected and angelone.automatic_login_configured:
        try:
            angelone.login_from_settings()
        except AngelOneError as exc:
            raise HTTPException(
                status_code=502,
                detail=str(exc),
            ) from exc
    if not angelone.connected:
        raise HTTPException(
            status_code=409,
            detail="ANGELONE_NOT_CONNECTED",
        )
    if request.start_date >= request.end_date:
        raise HTTPException(
            status_code=422,
            detail="INVALID_HISTORICAL_DATE_RANGE",
        )
    if request.end_date >= datetime.now(
        ZoneInfo("Asia/Kolkata")
    ).date():
        raise HTTPException(
            status_code=422,
            detail="END_DATE_MUST_BE_BEFORE_TODAY",
        )

    start = datetime.combine(
        request.start_date,
        time.min,
        tzinfo=ZoneInfo("Asia/Kolkata"),
    )
    end = datetime.combine(
        request.end_date,
        time.max,
        tzinfo=ZoneInfo("Asia/Kolkata"),
    )

    try:
        historical_data, instrument_token = _get_historical_data(
            request.symbol.strip().upper(),
            request.timeframe,
            start,
            end,
        )
    except AngelOneError as exc:
        error_code = str(exc)
        status_code = 422 if error_code.endswith("_INVALID") else 502
        raise HTTPException(status_code=status_code, detail=error_code) from exc
    except (MarketDataValidationError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=502,
            detail="ANGELONE_HISTORICAL_DATA_INVALID",
        ) from exc

    minimum_candles = 300
    if len(historical_data) < minimum_candles:
        raise HTTPException(
            status_code=422,
            detail=(
                f"INSUFFICIENT_HISTORICAL_CANDLES:"
                f"{len(historical_data)}_FOUND_{minimum_candles}_REQUIRED"
            ),
        )

    split_index = int(len(historical_data) * 0.7)
    if split_index < 2 or split_index >= len(historical_data):
        raise HTTPException(
            status_code=422,
            detail="INSUFFICIENT_CANDLES_FOR_CHRONOLOGICAL_SPLIT",
        )

    strategies = AutonomousStrategyGenerator(seed=42).generate(
        request.candidate_count
    )
    settings = get_settings()
    engine = BacktestingEngine(
        initial_capital=settings.initial_capital,
        risk_per_trade=settings.risk_per_trade_percent / 100,
    )

    ranked_candidates = []
    strategies_by_name = {}
    persisted_candidates = []
    for strategy in strategies:
        training_report = engine.run(
            strategy,
            historical_data.iloc[:split_index].reset_index(drop=True),
        )
        score, eligible, reason = evaluate_strategy(
            training_report.metrics
        )
        strategies_by_name[strategy.name] = strategy
        persisted_candidates.append(
            ResearchCandidateRecord(
                strategy=strategy,
                score=score,
                eligible=eligible,
                reason=reason,
                metrics=training_report.metrics,
            )
        )
        ranked_candidates.append(
            {
                "strategy_name": strategy.name,
                "score": score,
                "eligible": eligible,
                "reason": reason,
                "metrics": training_report.metrics,
            }
        )

    ranking = StrategyTournament().rank(
        [
            {
                "strategy_name": candidate["strategy_name"],
                "metrics": candidate["metrics"],
            }
            for candidate in ranked_candidates
        ]
    )
    selected = ranking[0]
    selected_strategy = strategies_by_name[selected["strategy_name"]]
    optimization = {
        "attempted": False,
        "reason": "NO_TRAINING_ELIGIBLE_STRATEGY",
        "trials": 0,
        "validation_eligible": False,
    }

    training_data = historical_data.iloc[:split_index].reset_index(
        drop=True
    )
    if selected["eligible"] and len(training_data) >= 300:
        optimized = StrategyOptimizer(
            initial_capital=settings.initial_capital,
            seed=42,
        ).optimize(
            selected_strategy,
            training_data,
            trials=request.optimization_trials,
        )
        selected_strategy.risk.stop_loss_percent = (
            optimized["best_parameters"]["stop_loss_percent"]
        )
        selected_strategy.risk.take_profit_percent = (
            optimized["best_parameters"]["take_profit_percent"]
        )
        optimized_training_report = engine.run(
            selected_strategy,
            training_data,
        )
        optimized_training_score, optimized_training_eligible, (
            optimized_training_reason
        ) = evaluate_strategy(optimized_training_report.metrics)
        optimization = {
            "attempted": True,
            "reason": optimized["validation_reason"],
            "trials": request.optimization_trials,
            "validation_eligible": optimized["validation_eligible"],
            "validation_score": optimized["validation_score"],
            "validation_metrics": optimized["validation_metrics"],
            "best_parameters": optimized["best_parameters"],
        }
        selected["score"] = optimized_training_score
        selected["eligible"] = (
            optimized_training_eligible
            and optimized["validation_eligible"]
        )
        selected["reason"] = (
            optimized_training_reason
            if optimized["validation_eligible"]
            else "OPTIMIZER_VALIDATION_FAILED"
        )
        selected["metrics"] = optimized_training_report.metrics
        for candidate in ranked_candidates:
            if candidate["strategy_name"] == selected["strategy_name"]:
                candidate.update(selected)
                break
        for index, candidate in enumerate(persisted_candidates):
            if candidate.strategy.name == selected_strategy.name:
                persisted_candidates[index] = ResearchCandidateRecord(
                    strategy=selected_strategy,
                    score=selected["score"],
                    eligible=selected["eligible"],
                    reason=selected["reason"],
                    metrics=selected["metrics"],
                )
                break
    elif selected["eligible"]:
        optimization["reason"] = "INSUFFICIENT_TRAINING_CANDLES"

    holdout_report = engine.run(
        selected_strategy,
        historical_data.reset_index(drop=True),
        start_index=split_index,
    )
    holdout_score, holdout_eligible, holdout_reason = evaluate_strategy(
        holdout_report.metrics
    )
    holdout_eligible = (
        holdout_eligible and optimization["validation_eligible"]
    )
    if not optimization["validation_eligible"]:
        holdout_reason = (
            "OPTIMIZER_VALIDATION_REQUIRED:"
            + optimization["reason"]
        )

    training_start = historical_data.iloc[0]["timestamp"]
    training_end = historical_data.iloc[split_index - 1]["timestamp"]
    holdout_start = historical_data.iloc[split_index]["timestamp"]
    holdout_end = historical_data.iloc[-1]["timestamp"]
    research_run_id = ResearchPersistence(session).persist_run(
        symbol=request.symbol.strip().upper(),
        instrument_token=instrument_token,
        timeframe=request.timeframe.value,
        start=training_start.isoformat(),
        end=holdout_end.isoformat(),
        candle_count=len(historical_data),
        candidates=persisted_candidates,
        selected_strategy_name=selected_strategy.name,
        holdout_score=holdout_score,
        holdout_eligible=holdout_eligible,
        holdout_reason=holdout_reason,
        holdout_metrics=holdout_report.metrics,
        optimization=optimization,
    )

    return {
        "research_run_id": research_run_id,
        "data_source": "ANGELONE_HISTORICAL",
        "symbol": request.symbol.upper(),
        "instrument_token": instrument_token,
        "timeframe": request.timeframe.value,
        "candles_count": len(historical_data),
        "candidate_count": len(strategies),
        "selection_method": (
            "Candidates are ranked using the first 70% of the candles. "
            "Only the top training candidate is then evaluated on the "
            "chronologically later 30% holdout."
        ),
        "training_range": {
            "start": training_start.isoformat(),
            "end": training_end.isoformat(),
            "candles": split_index,
        },
        "holdout_range": {
            "start": holdout_start.isoformat(),
            "end": holdout_end.isoformat(),
            "candles": len(historical_data) - split_index,
        },
        "selected_strategy": {
            "definition": selected_strategy.model_dump(mode="json"),
            "training_score": selected["score"],
            "training_eligible": selected["eligible"],
            "training_reason": selected["reason"],
            "training_metrics": selected["metrics"],
            "holdout_score": holdout_score,
            "holdout_eligible": holdout_eligible,
            "holdout_reason": holdout_reason,
            "holdout_metrics": holdout_report.metrics,
            "optimization": optimization,
            "holdout_equity_curve": _sample_curve(
                holdout_report.equity_curve
            ),
        },
        "training_alternatives": ranking[1:6],
        "disclaimer": (
            "Historical research only. No strategy is approved for "
            "execution; automated and live orders are not placed."
        ),
    }


def _sample_curve(values: list[float], limit: int = 300) -> list[float]:
    if len(values) <= limit:
        return values
    indices = [
        round(index * (len(values) - 1) / (limit - 1))
        for index in range(limit)
    ]
    return [values[index] for index in indices]
