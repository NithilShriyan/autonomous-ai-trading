from sqlalchemy.orm import Session

from backend.db.models import (
    GeneratedStrategy,
    StrategyVersion,
)
from backend.strategies.schema import StrategyDefinition


class StrategyRepository:
    """Store generated strategy candidates in the database."""

    def __init__(self, session: Session):
        self.session = session

    def save(
        self,
        strategy: StrategyDefinition,
    ) -> GeneratedStrategy:

        record = GeneratedStrategy(
            name=strategy.name,
            status="CANDIDATE",
        )

        record.versions.append(
            StrategyVersion(
                version=strategy.version,
                rules={
                    "trading_style": strategy.trading_style.value,
                    "entry": strategy.entry_rules.model_dump(
                        mode="json"
                    ),
                    "exit": strategy.exit_rules.model_dump(
                        mode="json"
                    ),
                    "risk": strategy.risk.model_dump(
                        mode="json"
                    ),
                },
                parameters=strategy.parameters,
            )
        )

        self.session.add(record)
        self.session.commit()
        self.session.refresh(record)

        return record