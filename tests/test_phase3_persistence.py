import pandas as pd
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.backtesting.persistence import (
    fingerprint_frame,
    persist_portfolio_backtest,
)
from backend.backtesting.portfolio import PortfolioBacktestResult
from backend.core.trading_settings import TradingSettings
from backend.db.base import Base
from backend.db.models import BacktestEvent, BacktestRun


def _bars():
    return pd.DataFrame(
        {
            "timestamp": pd.to_datetime(["2025-01-02T03:45:00Z"]),
            "open": [100.0],
            "high": [101.0],
            "low": [99.0],
            "close": [100.0],
            "volume": [1000.0],
        }
    )


def test_fingerprint_detects_market_data_changes():
    frame = _bars()
    unchanged = fingerprint_frame(frame.copy())
    changed = frame.copy()
    changed.loc[0, "close"] = 100.5

    assert fingerprint_frame(frame) == unchanged
    assert fingerprint_frame(changed)["sha256"] != unchanged["sha256"]


def test_backtest_persistence_saves_configuration_data_and_audit_events(
    tmp_path,
):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[
        BacktestRun.__table__,
        BacktestEvent.__table__,
    ])
    settings = TradingSettings.model_validate(
        {"backtest": {"initial_capital": 12345}}
    )
    timestamp = "2025-01-02T03:45:00+00:00"
    result = PortfolioBacktestResult(
        product="DELIVERY",
        initial_capital=12345,
        final_equity=12345,
        equity_curve=[12345],
        equity_timestamps=[timestamp],
        trades=[
            {
                "symbol": "AAA",
                "entry_time": timestamp,
                "exit_time": timestamp,
                "holding_bars": 1,
                "net_pnl": 0,
                "trading_costs": 0,
            }
        ],
        rebalance_events=[],
        risk_events=[
            {
                "timestamp": timestamp,
                "reason": "DAILY_DRAWDOWN_HALT",
                "daily_pnl": -100,
                "weekly_pnl": -100,
            }
        ],
        regime_history=[
            {
                "timestamp": timestamp,
                "regime": "LOW",
                "state_probabilities": {"LOW": 0.9},
            }
        ],
        allocation_history=[],
        metrics={"total_return": 0},
        benchmark_comparison={"seed_count": 2},
        model_metadata={"model_version": "fixture"},
        approval_ready=False,
        readiness_blockers=["OWNER_CONFIRMATION_REQUIRED"],
    )

    with Session(engine, expire_on_commit=False) as session:
        run_id = persist_portfolio_backtest(
            session,
            result,
            settings,
            data_source="CSV",
            bars_by_symbol={"AAA": _bars()},
            market_proxy_bars=_bars(),
            dataset_snapshot_dir=tmp_path / "datasets",
        )
        run = session.get(BacktestRun, run_id)
        events = session.scalars(
            select(BacktestEvent).where(
                BacktestEvent.backtest_run_id == run_id
            )
        ).all()

    assert run is not None
    assert run.strategy_id == "hmm-volatility-tier-basket"
    assert run.strategy_version == "hmm-tier-strategy-v1"
    assert run.config_snapshot["backtest"]["initial_capital"] == 12345
    assert run.dataset_references["symbols"]["AAA"]["rows"] == 1
    symbol_snapshot = (
        tmp_path
        / "datasets"
        / run.dataset_references["symbols"]["AAA"]["snapshot_file"]
    )
    assert symbol_snapshot.is_file()
    assert run.dataset_references["snapshot_directory"] == str(
        symbol_snapshot.parent.resolve()
    )
    assert run.hmm_model_version == "fixture"
    assert {event.event_type for event in events} == {
        "trade",
        "risk",
        "regime",
        "equity",
        "benchmark",
    }
    risk_event = next(event for event in events if event.event_type == "risk")
    assert risk_event.payload["daily_pnl"] == -100
    assert risk_event.payload["weekly_pnl"] == -100
    equity_event = next(
        event for event in events if event.event_type == "equity"
    )
    assert equity_event.payload["daily_pnl"] == 0
    assert equity_event.payload["weekly_pnl"] == 0
