import pytest

from backend.backtesting.costs import TradingCostCalculator
from backend.backtesting.engine import BacktestingEngine
from backend.backtesting.models import BacktestReport
from backend.backtesting.metrics import calculate_metrics


def test_buy_cost_is_positive():
    costs = TradingCostCalculator()

    assert costs.buy_cost(1000) > 0


def test_sell_cost_is_positive():
    costs = TradingCostCalculator()

    assert costs.sell_cost(1000) > 0


def test_slippage_buy_increases_price():
    costs = TradingCostCalculator()

    assert costs.apply_slippage(100, "BUY") > 100


def test_slippage_sell_decreases_price():
    costs = TradingCostCalculator()

    assert costs.apply_slippage(100, "SELL") < 100


def test_invalid_slippage_side():
    costs = TradingCostCalculator()

    with pytest.raises(ValueError):
        costs.apply_slippage(100, "INVALID")


def test_invalid_capital():
    with pytest.raises(ValueError):
        BacktestingEngine(initial_capital=0)


def test_empty_report_metrics():
    report = BacktestReport(
        initial_capital=5000,
        final_equity=5000,
        equity_curve=[5000, 5000],
    )

    metrics = calculate_metrics(report)

    assert metrics["number_of_trades"] == 0
    assert metrics["total_trading_costs"] == 0