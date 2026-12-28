import pandas as pd
import pytest

from backend.backtesting.engine import BacktestingEngine
from backend.backtesting.models import BacktestReport
from backend.backtesting.metrics import calculate_metrics
from backend.discovery.generator import AutonomousStrategyGenerator
from backend.strategies.rules import TradingStyle


def make_data(count=300):
    timestamps = pd.date_range(
        start="2026-01-01",
        periods=count,
        freq="5min",
        tz="UTC",
    )

    close = pd.Series(
        [100 + i * 0.1 for i in range(count)]
    )

    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": close,
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": 1000,
        }
    )


def make_strategy(style=TradingStyle.SWING):
    strategy = AutonomousStrategyGenerator(
        seed=42
    ).generate(1)[0]

    strategy.trading_style = style

    return strategy


def test_engine_returns_report():
    engine = BacktestingEngine()

    report = engine.run(
        make_strategy(),
        make_data(),
    )

    assert isinstance(report, BacktestReport)
    assert report.initial_capital == 5000


def test_equity_curve_contains_values():
    report = BacktestingEngine().run(
        make_strategy(),
        make_data(),
    )

    assert len(report.equity_curve) == 299
    assert all(value >= 0 for value in report.equity_curve)


def test_no_negative_quantity():
    report = BacktestingEngine().run(
        make_strategy(),
        make_data(),
    )

    for trade in report.trades:
        assert trade.quantity > 0


def test_trade_costs_are_non_negative():
    report = BacktestingEngine().run(
        make_strategy(),
        make_data(),
    )

    for trade in report.trades:
        assert trade.trading_costs >= 0


def test_trade_net_pnl_reconciles():
    report = BacktestingEngine().run(
        make_strategy(),
        make_data(),
    )

    for trade in report.trades:
        assert trade.net_pnl == pytest.approx(
            trade.gross_pnl - trade.trading_costs
        )


def test_final_equity_matches_curve():
    report = BacktestingEngine().run(
        make_strategy(),
        make_data(),
    )

    assert report.final_equity == pytest.approx(
        report.equity_curve[-1]
    )


def test_intraday_mode_runs():
    report = BacktestingEngine().run(
        make_strategy(TradingStyle.INTRADAY),
        make_data(),
    )

    assert report.final_equity >= 0


def test_invalid_capital_rejected():
    with pytest.raises(ValueError):
        BacktestingEngine(initial_capital=-100)


def test_invalid_risk_rejected():
    with pytest.raises(ValueError):
        BacktestingEngine(risk_per_trade=0)


def test_metrics_reconcile():
    report = BacktestingEngine().run(
        make_strategy(),
        make_data(),
    )

    metrics = calculate_metrics(report)

    assert metrics["net_profit"] == pytest.approx(
        report.final_equity - report.initial_capital
    )