import json

from backend.backtesting.cli import run_backtest_cli
from backend.core.trading_settings import TradingSettings
from backend.backtesting.walk_forward import (
    WalkForwardBacktester,
    WalkForwardResult,
)


def test_synthetic_backtest_cli_writes_portfolio_reports(tmp_path, monkeypatch):
    settings = TradingSettings.model_validate(
        {
            "hmm": {"n_candidates": 3, "n_init": 1, "max_iter": 50},
        }
    )
    monkeypatch.setattr(
        "backend.backtesting.cli.load_trading_settings",
        lambda: settings,
    )
    exit_code = run_backtest_cli(
        [
            "--symbols",
            "SBIN-EQ",
            "--start",
            "2016-01-01",
            "--end",
            "2022-01-01",
            "--product",
            "delivery",
            "--data-source",
            "synthetic",
            "--output-dir",
            str(tmp_path),
        ]
    )

    assert exit_code == 0
    assert (tmp_path / "walk_forward_report.json").is_file()
    assert (tmp_path / "SBIN-EQ_SMA50_equity_curve.csv").is_file()
    assert (tmp_path / "SBIN-EQ_EMA_RSI_trade_log.csv").is_file()
    assert (tmp_path / "SBIN-EQ_SMA50_regime_history.csv").is_file()
    assert (tmp_path / "SBIN-EQ_SMA50_exposure_history.csv").is_file()
    assert (tmp_path / "SBIN-EQ_SMA50_stress_report.json").is_file()
    report = json.loads(
        (tmp_path / "walk_forward_report.json").read_text(encoding="utf-8")
    )
    assert report["comparison"]["automatically_selected"] is None
    assert report["live_execution"] is False
    assert (tmp_path / "portfolio_SMA50_equity_curve.csv").is_file()
    assert (tmp_path / "portfolio_SMA50_benchmark_comparison.csv").is_file()


def test_multi_symbol_cli_aggregates_segregated_risk_subaccounts(
    tmp_path,
    monkeypatch,
):
    settings = TradingSettings.model_validate(
        {
            "risk": {
                "max_concurrent": 3,
                "max_daily_trades": 12,
                "max_single_position": 0.15,
                "max_risk_per_trade": 0.01,
            },
            "backtest": {"initial_capital": 5000},
        }
    )
    monkeypatch.setattr(
        "backend.backtesting.cli.load_trading_settings",
        lambda: settings,
    )
    observed_settings = []

    class FixedBacktester:
        def __init__(self, configured):
            self.settings = configured
            observed_settings.append(configured)

        def run(self, bars, *, symbol, strategy_name, **kwargs):
            return WalkForwardResult(
                strategy_name=strategy_name,
                product="DELIVERY",
                data_source="SYNTHETIC",
                data_verified=False,
                initial_capital=2500,
                final_equity=2525,
                equity_curve=[2500, 2525],
                trades=[],
                metrics={
                    "total_return": 0.01,
                    "cagr": 0.01,
                    "max_drawdown": 0.0,
                    "sharpe_ratio_annualized": 1.0,
                },
                benchmark_comparison={
                    "buy_and_hold": 0.01,
                    "random_entry_mean": 0.0,
                },
                equity_timestamps=[
                    "2021-01-01T00:00:00+00:00",
                    "2021-01-02T00:00:00+00:00",
                ],
                regime_history=[
                    {"timestamp": "2021-01-01", "regime": "BULL"},
                    {"timestamp": "2021-01-02", "regime": "BULL"},
                ],
                exposure_history=[
                    {
                        "timestamp": "2021-01-01T00:00:00+00:00",
                        "symbol": symbol,
                        "actual_exposure_pct": 0.15,
                        "raw_target_pct": 0.95,
                        "capped_target_pct": 0.15,
                    },
                    {
                        "timestamp": "2021-01-02T00:00:00+00:00",
                        "symbol": symbol,
                        "actual_exposure_pct": 0.15,
                        "raw_target_pct": 0.95,
                        "capped_target_pct": 0.15,
                    },
                ],
                stress_report={"observed_risk_halts": []},
            )

        def _stress_report(self, initial, equity, trades, halts, regimes, exposure):
            return {"observed_risk_halts": halts}

        @staticmethod
        def _metrics(*args):
            return WalkForwardBacktester._metrics(*args)

    monkeypatch.setattr(
        "backend.backtesting.cli.WalkForwardBacktester",
        FixedBacktester,
    )
    run_backtest_cli(
        [
            "--symbols",
            "SBIN-EQ",
            "TCS-EQ",
            "--start",
            "2020-01-01",
            "--end",
            "2021-01-01",
            "--data-source",
            "synthetic",
            "--output-dir",
            str(tmp_path),
        ]
    )

    assert observed_settings
    assert all(
        configured.backtest.initial_capital == 2500
        and configured.risk.max_single_position == 0.15
        and configured.risk.max_risk_per_trade == 0.01
        and configured.risk.max_daily_trades == 6
        for configured in observed_settings
    )
    report = json.loads(
        (tmp_path / "walk_forward_report.json").read_text(encoding="utf-8")
    )
    portfolio = report["strategy_portfolios"]["SMA50"]
    assert portfolio["final_equity"] == 5050
    assert portfolio["risk_realization"]["max_actual_exposure_pct"] == 0.15
    assert abs(
        portfolio["risk_realization"]["max_single_name_exposure_pct"] - 0.075
    ) < 1e-9
