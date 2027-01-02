from backend.backtesting.cli import run_backtest_cli


def test_synthetic_backtest_cli_writes_reports(tmp_path):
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
