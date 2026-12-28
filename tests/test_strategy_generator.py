from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db.models import GeneratedStrategy
from backend.discovery.generator import AutonomousStrategyGenerator
from backend.discovery.repository import StrategyRepository


def test_generator_creates_candidates():
    generator = AutonomousStrategyGenerator(seed=42)

    strategies = generator.generate(count=10)

    assert len(strategies) == 10


def test_generator_is_reproducible():
    first = AutonomousStrategyGenerator(seed=42).generate(10)
    second = AutonomousStrategyGenerator(seed=42).generate(10)

    assert [
        item.model_dump(mode="json")
        for item in first
    ] == [
        item.model_dump(mode="json")
        for item in second
    ]


def test_generator_rejects_invalid_count():
    generator = AutonomousStrategyGenerator()

    try:
        generator.generate(0)
        assert False
    except ValueError:
        assert True


def test_generated_strategies_are_unique():
    generator = AutonomousStrategyGenerator(seed=42)

    strategies = generator.generate(20)

    fingerprints = [
        generator._fingerprint(strategy)
        for strategy in strategies
    ]

    assert len(fingerprints) == len(set(fingerprints))


def test_strategy_database_storage():
    engine = create_engine("sqlite+pysqlite:///:memory:")

    Base.metadata.create_all(engine)

    strategy = AutonomousStrategyGenerator().generate(1)[0]

    with Session(engine) as session:
        repository = StrategyRepository(session)

        saved = repository.save(strategy)

        assert saved.id is not None
        assert saved.status == "CANDIDATE"

        stored = session.get(GeneratedStrategy, saved.id)

        assert stored is not None
        assert len(stored.versions) == 1

    engine.dispose()