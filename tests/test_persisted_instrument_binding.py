from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db import models

from backend.trading_worker import instrument_binding_models

from backend.trading_worker.persisted_instrument_binding import (
    PersistedInstrumentBindingValidator,
)


def test_missing_research_rejects_binding():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    try:
        with Session(engine) as session:
            result = PersistedInstrumentBindingValidator(
                session
            ).validate(
                strategy_id=999,
                strategy_version=1,
                expected_symbol="TEST",
            )

            assert not result.approved

    finally:
        engine.dispose()