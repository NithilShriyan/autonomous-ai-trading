from sqlalchemy.orm import Session

from backend.db.models import StrategyExperiment


class OptimizationRepository:
    """Store optimization experiment results in SQLite."""

    def __init__(self, session: Session):
        self.session = session

    def save_result(
        self,
        strategy_version_id: int,
        result: dict,
    ) -> StrategyExperiment:

        experiment = StrategyExperiment(
            strategy_version_id=strategy_version_id,
            experiment_type="OPTUNA",
            status="COMPLETED",
            metrics=result,
        )

        self.session.add(experiment)
        self.session.commit()
        self.session.refresh(experiment)

        return experiment
