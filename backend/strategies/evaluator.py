import operator

import pandas as pd

from backend.strategies.rules import (
    ComparisonOperator,
    LogicalOperator,
    SignalType,
)
from backend.strategies.schema import (
    RuleCondition,
    RuleGroup,
    StrategyDefinition,
)


OPERATORS = {
    ComparisonOperator.GREATER_THAN: operator.gt,
    ComparisonOperator.LESS_THAN: operator.lt,
    ComparisonOperator.GREATER_EQUAL: operator.ge,
    ComparisonOperator.LESS_EQUAL: operator.le,
    ComparisonOperator.EQUAL: operator.eq,
}


class StrategyRuleEvaluator:
    """Evaluate validated trading rules against indicator data."""

    def _resolve_value(
        self,
        value: str | float,
        row: pd.Series,
    ) -> float:

        if isinstance(value, (int, float)):
            return float(value)

        if value not in row.index:
            raise ValueError(
                f"Unknown indicator: {value}"
            )

        return float(row[value])

    def evaluate_condition(
        self,
        condition: RuleCondition,
        data: pd.DataFrame,
        index: int,
    ) -> bool:

        if index < 0 or index >= len(data):
            raise IndexError("Candle index is out of range.")

        current = data.iloc[index]

        left = self._resolve_value(
            condition.left,
            current,
        )

        right = self._resolve_value(
            condition.right,
            current,
        )

        if pd.isna(left) or pd.isna(right):
            return False

        if condition.operator == ComparisonOperator.CROSS_ABOVE:
            if index == 0:
                return False

            previous = data.iloc[index - 1]

            previous_left = self._resolve_value(
                condition.left,
                previous,
            )

            previous_right = self._resolve_value(
                condition.right,
                previous,
            )

            return (
                previous_left <= previous_right
                and left > right
            )

        if condition.operator == ComparisonOperator.CROSS_BELOW:
            if index == 0:
                return False

            previous = data.iloc[index - 1]

            previous_left = self._resolve_value(
                condition.left,
                previous,
            )

            previous_right = self._resolve_value(
                condition.right,
                previous,
            )

            return (
                previous_left >= previous_right
                and left < right
            )

        operation = OPERATORS[condition.operator]

        return bool(operation(left, right))

    def evaluate_group(
        self,
        group: RuleGroup,
        data: pd.DataFrame,
        index: int,
    ) -> bool:

        results = [
            self.evaluate_condition(condition, data, index)
            for condition in group.conditions
        ]

        if group.operator == LogicalOperator.AND:
            return all(results)

        return any(results)

    def generate_signal(
        self,
        strategy: StrategyDefinition,
        data: pd.DataFrame,
        index: int,
    ) -> SignalType:

        if self.evaluate_group(
            strategy.exit_rules,
            data,
            index,
        ):
            return SignalType.SELL

        if self.evaluate_group(
            strategy.entry_rules,
            data,
            index,
        ):
            return SignalType.BUY

        return SignalType.HOLD