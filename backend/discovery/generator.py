import hashlib
import itertools
import json
import random

from backend.discovery.registry import (
    ENTRY_TEMPLATES,
    EXIT_TEMPLATES,
    IndicatorRuleTemplate,
)
from backend.strategies.rules import (
    LogicalOperator,
    TradingStyle,
)
from backend.strategies.schema import (
    RiskParameters,
    RuleCondition,
    RuleGroup,
    StrategyDefinition,
)


class AutonomousStrategyGenerator:
    """
    Generate reproducible strategy candidates
    from approved indicator-rule templates.
    """

    def __init__(self, seed: int = 42):
        self.random = random.Random(seed)

    def _to_condition(
        self,
        template: IndicatorRuleTemplate,
    ) -> RuleCondition:
        return RuleCondition(
            left=template.left,
            operator=template.operator,
            right=template.right,
        )

    def _fingerprint(
        self,
        strategy: StrategyDefinition,
    ) -> str:
        payload = strategy.model_dump(
            mode="json",
            exclude={"name", "version"},
        )

        encoded = json.dumps(
            payload,
            sort_keys=True,
        ).encode("utf-8")

        return hashlib.sha256(encoded).hexdigest()

    def generate(
        self,
        count: int = 20,
    ) -> list[StrategyDefinition]:
        """
        Generate unique candidate strategies.

        Strategies are not backtested or approved here.
        """

        if count < 1:
            raise ValueError("Count must be positive.")

        candidates = []
        fingerprints = set()

        combinations = []

        for size in (1, 2, 3):
            combinations.extend(
                itertools.combinations(
                    ENTRY_TEMPLATES,
                    size,
                )
            )

        self.random.shuffle(combinations)

        for combination in combinations:
            if len(candidates) >= count:
                break

            exit_template = self.random.choice(
                EXIT_TEMPLATES
            )

            trading_style = self.random.choice(
                list(TradingStyle)
            )

            stop_loss = self.random.choice(
                [0.5, 1.0, 1.5, 2.0]
            )

            take_profit = self.random.choice(
                [1.0, 2.0, 3.0, 4.0]
            )

            strategy = StrategyDefinition(
                name="Autonomous Candidate",
                version=1,
                trading_style=trading_style,
                entry_rules=RuleGroup(
                    operator=LogicalOperator.AND,
                    conditions=[
                        self._to_condition(template)
                        for template in combination
                    ],
                ),
                exit_rules=RuleGroup(
                    operator=LogicalOperator.AND,
                    conditions=[
                        self._to_condition(exit_template)
                    ],
                ),
                risk=RiskParameters(
                    stop_loss_percent=stop_loss,
                    take_profit_percent=take_profit,
                ),
                parameters={},
            )

            fingerprint = self._fingerprint(strategy)

            if fingerprint in fingerprints:
                continue

            fingerprints.add(fingerprint)

            strategy.name = (
                f"AUTO_{len(candidates) + 1:04d}_"
                f"{fingerprint[:8]}"
            )

            candidates.append(strategy)

        return candidates