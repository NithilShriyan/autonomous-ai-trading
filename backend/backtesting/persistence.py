"""Persistence for reproducible, auditable portfolio backtest runs."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session
from zoneinfo import ZoneInfo

from backend.backtesting.portfolio import PortfolioBacktestResult
from backend.core.trading_settings import TradingSettings
from backend.db.models import BacktestEvent, BacktestRun


def _json_safe(value):
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (datetime, date, pd.Timestamp)):
        return value.isoformat()
    if isinstance(value, np.generic):
        return value.item()
    return value


def fingerprint_frame(frame: pd.DataFrame) -> dict:
    validated = frame.copy()
    content_hash = hashlib.sha256()
    content_hash.update(
        "|".join(str(column) for column in validated.columns).encode("utf-8")
    )
    content_hash.update(
        pd.util.hash_pandas_object(validated, index=True).to_numpy().tobytes()
    )
    return {
        "sha256": content_hash.hexdigest(),
        "rows": len(validated),
        "first_timestamp": (
            pd.Timestamp(validated["timestamp"].iloc[0]).isoformat()
            if len(validated) else None
        ),
        "last_timestamp": (
            pd.Timestamp(validated["timestamp"].iloc[-1]).isoformat()
            if len(validated) else None
        ),
    }


def persist_portfolio_backtest(
    session: Session,
    result: PortfolioBacktestResult,
    settings: TradingSettings,
    *,
    data_source: str,
    bars_by_symbol: dict[str, pd.DataFrame],
    market_proxy_bars: pd.DataFrame,
    market_proxy_volume_bars: pd.DataFrame | None = None,
    dataset_snapshot_dir: Path | None = None,
) -> str:
    run_id = str(uuid4())
    datasets = {
        "symbols": {
            symbol: fingerprint_frame(frame)
            for symbol, frame in bars_by_symbol.items()
        },
        "market_proxy": fingerprint_frame(market_proxy_bars),
        "market_proxy_volume": (
            fingerprint_frame(market_proxy_volume_bars)
            if market_proxy_volume_bars is not None else None
        ),
    }
    if dataset_snapshot_dir is not None:
        snapshot_root = Path(dataset_snapshot_dir)
        snapshot_root.mkdir(parents=True, exist_ok=True)

        def save_snapshot(name: str, frame: pd.DataFrame) -> str:
            filename = f"{hashlib.sha256(name.encode('utf-8')).hexdigest()[:16]}.csv.gz"
            path = snapshot_root / filename
            frame.to_csv(path, index=False, compression="gzip")
            return filename

        datasets["snapshot_directory"] = str(snapshot_root.resolve())
        for symbol, frame in bars_by_symbol.items():
            datasets["symbols"][symbol]["snapshot_file"] = save_snapshot(
                f"symbol:{symbol}",
                frame,
            )
        datasets["market_proxy"]["snapshot_file"] = save_snapshot(
            "market_proxy",
            market_proxy_bars,
        )
        if market_proxy_volume_bars is not None:
            datasets["market_proxy_volume"]["snapshot_file"] = save_snapshot(
                "market_proxy_volume",
                market_proxy_volume_bars,
            )
    result_payload = _json_safe(
        {
            "initial_capital": result.initial_capital,
            "final_equity": result.final_equity,
            "metrics": result.metrics,
            "benchmark_comparison": result.benchmark_comparison,
            "approval_ready": result.approval_ready,
            "readiness_blockers": result.readiness_blockers,
            "model_metadata": result.model_metadata,
        }
    )
    run = BacktestRun(
        id=run_id,
        created_at=datetime.now(timezone.utc),
        product=result.product,
        data_source=data_source,
        strategy_id="hmm-volatility-tier-basket",
        strategy_version="hmm-tier-strategy-v1",
        hmm_model_version=result.model_metadata.get("model_version"),
        approval_ready=result.approval_ready,
        config_snapshot=_json_safe(settings.model_dump(mode="json")),
        dataset_references=datasets,
        results=result_payload,
    )

    events: list[BacktestEvent] = []

    def add_events(event_type: str, rows: list[dict]) -> None:
        for row in rows:
            timestamp_value = (
                row.get("timestamp")
                or row.get("exit_time")
                or row.get("entry_time")
            )
            if timestamp_value is None:
                occurred_at = datetime.now(timezone.utc)
            else:
                occurred_at = pd.Timestamp(timestamp_value).to_pydatetime()
                if occurred_at.tzinfo is None:
                    occurred_at = occurred_at.replace(tzinfo=timezone.utc)
            events.append(
                BacktestEvent(
                    backtest_run_id=run_id,
                    occurred_at=occurred_at,
                    event_type=event_type,
                    payload=_json_safe(row),
                )
            )

    add_events("trade", result.trades)
    add_events("rebalance", result.rebalance_events)
    add_events("risk", result.risk_events)
    add_events("regime", result.regime_history)
    add_events("allocation", result.allocation_history)
    ist = ZoneInfo("Asia/Kolkata")
    equity_events = []
    prior_equity = result.initial_capital
    daily_start = result.initial_capital
    weekly_start = result.initial_capital
    prior_day = None
    prior_week = None
    for timestamp, equity in zip(
        result.equity_timestamps,
        result.equity_curve,
    ):
        local_timestamp = pd.Timestamp(timestamp).tz_convert(ist)
        current_day = local_timestamp.date()
        current_week = (
            local_timestamp.isocalendar().year,
            local_timestamp.isocalendar().week,
        )
        if current_day != prior_day:
            daily_start = prior_equity
            prior_day = current_day
        if current_week != prior_week:
            weekly_start = prior_equity
            prior_week = current_week
        equity_events.append(
            {
                "timestamp": timestamp,
                "equity": equity,
                "daily_pnl": equity - daily_start,
                "weekly_pnl": equity - weekly_start,
                "daily_drawdown": max(
                    0.0,
                    1 - equity / max(daily_start, 1e-9),
                ),
                "weekly_drawdown": max(
                    0.0,
                    1 - equity / max(weekly_start, 1e-9),
                ),
            }
        )
        prior_equity = equity
    add_events("equity", equity_events)
    add_events("benchmark", [result.benchmark_comparison])

    session.add(run)
    session.add_all(events)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    return run_id
