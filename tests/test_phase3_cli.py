import json

import pandas as pd

from backend.backtesting.portfolio import PortfolioBacktestResult
from backend.backtesting.portfolio_cli import run_portfolio_backtest_cli
from backend.core.trading_settings import TradingSettings
from backend.market_data.models import Timeframe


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


def _result():
    return PortfolioBacktestResult(
        product="DELIVERY",
        initial_capital=50000,
        final_equity=50000,
        equity_curve=[50000],
        equity_timestamps=["2025-01-02T03:45:00+00:00"],
        trades=[],
        rebalance_events=[],
        risk_events=[],
        regime_history=[],
        allocation_history=[],
        metrics={"total_return": 0.0, "number_of_trades": 0},
        benchmark_comparison={"seed_count": 2},
        model_metadata={"model_version": "fixture-model"},
        approval_ready=False,
        readiness_blockers=["STARTING_CAPITAL_NOT_CONFIRMED"],
    )


def test_portfolio_cli_writes_non_live_shared_portfolio_reports(tmp_path):
    settings = TradingSettings.model_validate(
        {
            "watchlist": [
                {"symbol": "AAA", "exchange": "NSE", "active": True},
                {"symbol": "BBB", "exchange": "NSE", "active": True},
            ],
            "backtest": {
                "initial_capital": 50000,
                "random_benchmark_seeds": 2,
            },
        }
    )
    loaded = {}

    def data_loader(**kwargs):
        loaded.update(kwargs)
        frame = _bars()
        return (
            {"AAA": frame, "BBB": frame},
            frame,
            None,
            False,
            None,
        )

    class FixedBacktester:
        def __init__(self, configured):
            assert configured is settings

        def run(self, bars_by_symbol, **kwargs):
            assert set(bars_by_symbol) == {"AAA", "BBB"}
            assert kwargs["product"] == "DELIVERY"
            return _result()

    exit_code = run_portfolio_backtest_cli(
        [
            "--start",
            "2025-01-02",
            "--end",
            "2025-01-02",
            "--data-source",
            "synthetic",
            "--output-dir",
            str(tmp_path),
        ],
        settings_loader=lambda: settings,
        backtester_factory=FixedBacktester,
        persistence_fn=lambda *args, **kwargs: "test-backtest-id",
        data_loader=data_loader,
    )

    assert exit_code == 0
    assert loaded["symbols"] == ["AAA", "BBB"]
    assert loaded["timeframe"] == Timeframe.DAY_1
    for filename in (
        "walk_forward_report.json",
        "equity_curve.csv",
        "trade_log.csv",
        "rebalance_events.csv",
        "circuit_breaker_events.csv",
        "regime_history.csv",
        "allocation_history.csv",
        "benchmark_comparison.csv",
    ):
        assert (tmp_path / filename).is_file()
    report = json.loads(
        (tmp_path / "walk_forward_report.json").read_text(encoding="utf-8")
    )
    assert report["backtest_id"] == "test-backtest-id"
    assert report["data_provenance"]["symbols"] == ["AAA", "BBB"]
    assert report["live_execution"] is False
    assert report["approval_ready"] is False
    assert report["readiness_blockers"] == [
        "STARTING_CAPITAL_NOT_CONFIRMED"
    ]


def test_portfolio_cli_rejects_empty_watchlist(tmp_path):
    settings = TradingSettings.model_validate({})

    try:
        run_portfolio_backtest_cli(
            ["--output-dir", str(tmp_path)],
            settings_loader=lambda: settings,
            persistence_fn=lambda *args, **kwargs: "unused",
        )
    except SystemExit as error:
        assert error.code == 2
    else:
        raise AssertionError("Expected the CLI to reject an empty watchlist")
