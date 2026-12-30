import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db import models
from backend.db.models import (
    BacktestResult,
    GeneratedStrategy,
    StrategyExperiment,
    StrategyVersion,
)

from backend.trading_worker.persisted_research_validation import (
    PersistedResearchValidator,
)


@pytest.fixture
def database_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    yield engine
    engine.dispose()


def test_invalid_strategy_reference(database_engine):
    with Session(database_engine) as session:
        result = PersistedResearchValidator(session).validate(
            strategy_id=0,
            strategy_version=1,
        )

        assert not result.approved
        assert result.reason == "INVALID_STRATEGY_REFERENCE"


def test_missing_strategy_version(database_engine):
    with Session(database_engine) as session:
        result = PersistedResearchValidator(session).validate(
            strategy_id=9999,
            strategy_version=1,
        )

        assert not result.approved
        assert result.reason == "STRATEGY_VERSION_NOT_FOUND"


def test_execution_requires_explicit_persisted_authorization(database_engine):
    with Session(database_engine) as session:
        strategy = GeneratedStrategy(
            name="Unapproved research candidate",
            status="CANDIDATE",
        )
        session.add(strategy)
        session.flush()
        session.add(
            StrategyVersion(
                strategy_id=strategy.id,
                version=1,
                rules={},
                parameters={"execution_authorized": False},
            )
        )
        session.commit()

        result = PersistedResearchValidator(session).validate(
            strategy_id=strategy.id,
            strategy_version=1,
        )

        assert not result.approved
        assert result.reason == "STRATEGY_EXECUTION_NOT_AUTHORIZED"


@pytest.mark.parametrize(
    ("max_drawdown", "approved"),
    [(0.20, True), (0.201, False)],
)
def test_out_of_sample_drawdown_uses_fractional_limit(
    database_engine,
    max_drawdown,
    approved,
):
    with Session(database_engine) as session:
        strategy = GeneratedStrategy(
            name="Research candidate",
            status="CANDIDATE",
        )
        session.add(strategy)
        session.flush()
        version = StrategyVersion(
            strategy_id=strategy.id,
            version=1,
            rules={},
            parameters={"execution_authorized": True},
        )
        session.add(version)
        session.flush()
        experiment = StrategyExperiment(
            strategy_version_id=version.id,
            experiment_type="OUT_OF_SAMPLE",
            status="COMPLETED",
            metrics={"eligible": True},
        )
        session.add(experiment)
        session.flush()
        session.add(
            BacktestResult(
                experiment_id=experiment.id,
                net_profit=100,
                win_rate=0.6,
                profit_factor=1.5,
                max_drawdown=max_drawdown,
                sharpe_ratio=0.8,
                total_trades=10,
            )
        )
        session.commit()

        result = PersistedResearchValidator(session).validate(
            strategy_id=strategy.id,
            strategy_version=1,
        )

        assert result.approved is approved