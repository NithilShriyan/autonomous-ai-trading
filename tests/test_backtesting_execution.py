import pandas as pd
import pytest

from backend.backtesting.engine import BacktestingEngine
from backend.backtesting.models import BacktestReport
from backend.backtesting.metrics import calculate_metrics
from backend.discovery.generator import AutonomousStrategyGenerator
from backend.strategies.rules import (
    ComparisonOperator,
    LogicalOperator,
    TradingStyle,
)
from backend.strategies.schema import (
    RiskParameters,
    RuleCondition,
    RuleGroup,
    StrategyDefinition,
)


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


def test_holdout_backtest_uses_prior_candles_only_for_indicator_warmup():
    always_true = RuleGroup(
        operator=LogicalOperator.AND,
        conditions=[
            RuleCondition(
                left="close",
                operator=ComparisonOperator.GREATER_THAN,
                right=0,
            )
        ],
    )
    exit_after_entry = RuleGroup(
        operator=LogicalOperator.AND,
        conditions=[
            RuleCondition(
                left="close",
                operator=ComparisonOperator.GREATER_THAN,
                right=122,
            )
        ],
    )
    strategy = StrategyDefinition(
        name="Holdout test strategy",
        trading_style=TradingStyle.SWING,
        entry_rules=always_true,
        exit_rules=exit_after_entry,
        risk=RiskParameters(
            stop_loss_percent=20,
            take_profit_percent=50,
        ),
    )
    data = make_data()
    split_index = 200

    report = BacktestingEngine().run(
        strategy,
        data,
        start_index=split_index,
    )

    assert len(report.trades) == 1
    assert report.trades[0].entry_time == data.iloc[split_index]["timestamp"]
    assert report.equity_curve[0] == report.initial_capital


def test_backtest_applies_slippage_and_squares_off_each_session():
    always_true = RuleGroup(
        operator=LogicalOperator.AND,
        conditions=[
            RuleCondition(
                left="close",
                operator=ComparisonOperator.GREATER_THAN,
                right=0,
            )
        ],
    )
    never_true = RuleGroup(
        operator=LogicalOperator.AND,
        conditions=[
            RuleCondition(
                left="close",
                operator=ComparisonOperator.LESS_THAN,
                right=0,
            )
        ],
    )
    strategy = StrategyDefinition(
        name="Intraday square-off test",
        trading_style=TradingStyle.INTRADAY,
        entry_rules=always_true,
        exit_rules=never_true,
        risk=RiskParameters(
            stop_loss_percent=20,
            take_profit_percent=50,
        ),
    )
    data = make_data()

    report = BacktestingEngine().run(strategy, data)

    assert len(report.trades) == 2
    for trade in report.trades:
        assert trade.exit_reason == "END_OF_DAY"
        assert trade.entry_price > data.loc[
            data["timestamp"] == trade.entry_time, "open"
        ].iloc[0]
        assert trade.exit_price < data.loc[
            data["timestamp"] == trade.exit_time, "close"
        ].iloc[0]
        assert trade.trading_costs > 0
        assert trade.net_pnl == pytest.approx(
            trade.gross_pnl - trade.trading_costs
        )
        assert (
            pd.Timestamp(trade.entry_time).tz_convert("Asia/Kolkata").date()
            == pd.Timestamp(trade.exit_time).tz_convert("Asia/Kolkata").date()
        )
    assert report.final_equity == pytest.approx(
        report.initial_capital + sum(trade.net_pnl for trade in report.trades)
    )