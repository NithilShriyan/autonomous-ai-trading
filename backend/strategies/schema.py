from typing import Annotated

from pydantic import BaseModel, Field, model_validator

from backend.strategies.rules import (
    ComparisonOperator,
    LogicalOperator,
    TradingStyle,
)


class RuleCondition(BaseModel):
    left: str
    operator: ComparisonOperator
    right: str | float


class RuleGroup(BaseModel):
    operator: LogicalOperator = LogicalOperator.AND
    conditions: list[RuleCondition] = Field(min_length=1)


class RiskParameters(BaseModel):
    stop_loss_percent: float = Field(gt=0, le=20)
    take_profit_percent: float = Field(gt=0, le=50)
    trailing_stop_percent: float | None = Field(
        default=None,
        gt=0,
        le=20,
    )


class StrategyDefinition(BaseModel):
    name: str = Field(min_length=3, max_length=150)
    version: int = Field(default=1, ge=1)

    trading_style: TradingStyle

    entry_rules: RuleGroup
    exit_rules: RuleGroup

    risk: RiskParameters

    parameters: dict[str, float | int] = Field(
        default_factory=dict
    )

    @model_validator(mode="after")
    def validate_strategy(self):
        if self.risk.take_profit_percent <= 0:
            raise ValueError("Take profit must be positive.")

        return self