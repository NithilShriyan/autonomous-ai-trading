from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from backend.backtesting.engine import BacktestingEngine
from backend.backtesting.metrics import calculate_metrics
from backend.backtesting.models import BacktestReport
from backend.discovery.generator import AutonomousStrategyGenerator


def create_market_data(count=300):
    timestamps = [
        datetime(2026, 1, 1, tzinfo=timezone.utc)
        + timedelta(minutes=5 * i)
        for i in range(count)
    ]

    close = np.linspace(100, 150, count)

    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": close - 0.2,
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": np.full(count, 1000),
        }
    )


def test_backtesting_engine_runs():
    strategy = AutonomousStrategyGenerator().generate(1)[0]

    engine = BacktestingEngine()

    report = engine.run(
        strategy,
        create_market_data(),
    )

    assert report.initial_capital == 5000
    assert report.final_equity >= 0
    assert isinstance(report.metrics, dict)


def test_no_leverage():
    strategy = AutonomousStrategyGenerator().generate(1)[0]

    report = BacktestingEngine().run(
        strategy,
        create_market_data(),
    )

    for trade in report.trades:
        assert trade.quantity > 0
        assert trade.entry_price * trade.quantity <= 5000


def test_empty_trade_metrics():
    report = BacktestReport(
        initial_capital=5000,
        final_equity=5000,
        equity_curve=[5000, 5000],
    )

    metrics = calculate_metrics(report)

    assert metrics["number_of_trades"] == 0
    assert metrics["win_rate"] == 0


def test_invalid_capital():
    try:
        BacktestingEngine(initial_capital=-5000)
        assert False
    except ValueError:
        assert True