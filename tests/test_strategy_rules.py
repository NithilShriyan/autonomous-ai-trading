import pandas as pd
import pytest

from backend.strategies.evaluator import StrategyRuleEvaluator
from backend.strategies.rules import (
    ComparisonOperator,
    LogicalOperator,
    SignalType,
    TradingStyle,
)
from backend.strategies.schema import (
    RiskParameters,
    RuleCondition,
    RuleGroup,
    StrategyDefinition,
)


@pytest.fixture
def indicator_data():
    return pd.DataFrame(
        {
            "ema_9": [98, 99, 102, 105],
            "ema_21": [100, 100, 100, 101],
            "rsi_14": [40, 45, 55, 65],
        }
    )


@pytest.fixture
def sample_strategy():
    return StrategyDefinition(
        name="EMA RSI Strategy",
        trading_style=TradingStyle.SWING,
        entry_rules=RuleGroup(
            operator=LogicalOperator.AND,
            conditions=[
                RuleCondition(
                    left="ema_9",
                    operator=ComparisonOperator.CROSS_ABOVE,
                    right="ema_21",
                ),
                RuleCondition(
                    left="rsi_14",
                    operator=ComparisonOperator.GREATER_THAN,
                    right=50,
                ),
            ],
        ),
        exit_rules=RuleGroup(
            conditions=[
                RuleCondition(
                    left="ema_9",
                    operator=ComparisonOperator.CROSS_BELOW,
                    right="ema_21",
                )
            ],
        ),
        risk=RiskParameters(
            stop_loss_percent=1.0,
            take_profit_percent=2.0,
        ),
    )


def test_greater_than(indicator_data):
    evaluator = StrategyRuleEvaluator()

    condition = RuleCondition(
        left="rsi_14",
        operator=ComparisonOperator.GREATER_THAN,
        right=50,
    )

    assert evaluator.evaluate_condition(
        condition,
        indicator_data,
        2,
    )


def test_cross_above(indicator_data):
    evaluator = StrategyRuleEvaluator()

    condition = RuleCondition(
        left="ema_9",
        operator=ComparisonOperator.CROSS_ABOVE,
        right="ema_21",
    )

    assert evaluator.evaluate_condition(
        condition,
        indicator_data,
        2,
    )


def test_no_cross_on_first_candle(indicator_data):
    evaluator = StrategyRuleEvaluator()

    condition = RuleCondition(
        left="ema_9",
        operator=ComparisonOperator.CROSS_ABOVE,
        right="ema_21",
    )

    assert not evaluator.evaluate_condition(
        condition,
        indicator_data,
        0,
    )


def test_strategy_buy_signal(indicator_data, sample_strategy):
    evaluator = StrategyRuleEvaluator()

    signal = evaluator.generate_signal(
        sample_strategy,
        indicator_data,
        2,
    )

    assert signal == SignalType.BUY


def test_strategy_hold_signal(indicator_data, sample_strategy):
    evaluator = StrategyRuleEvaluator()

    signal = evaluator.generate_signal(
        sample_strategy,
        indicator_data,
        3,
    )

    assert signal == SignalType.HOLD


def test_invalid_indicator(indicator_data):
    evaluator = StrategyRuleEvaluator()

    condition = RuleCondition(
        left="unknown_indicator",
        operator=ComparisonOperator.GREATER_THAN,
        right=50,
    )

    with pytest.raises(ValueError):
        evaluator.evaluate_condition(
            condition,
            indicator_data,
            2,
        )


def test_invalid_risk():
    with pytest.raises(ValueError):
        RiskParameters(
            stop_loss_percent=-1,
            take_profit_percent=2,
        )


def test_strategy_serialization(sample_strategy):
    serialized = sample_strategy.model_dump_json()

    restored = StrategyDefinition.model_validate_json(
        serialized
    )

    assert restored.name == sample_strategy.name
    assert restored.version == 1