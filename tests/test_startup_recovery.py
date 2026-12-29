from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db import models

from backend.paper_trading import persistence_models
from backend.paper_trading import execution_ledger_models

from backend.paper_trading.repository import PaperTradingRepository
from backend.paper_trading.startup_recovery import PaperStartupRecovery
from backend.paper_trading.persistence_models import (
    PaperTradingLockRecord,
)


def test_startup_recovery_keeps_account_locked():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    try:
        with Session(engine) as session:
            account = PaperTradingRepository(
                session
            ).create_account()

            account_id = account.id

        recovery = PaperStartupRecovery(
            session_factory=lambda: Session(engine)
        )

        result = recovery.run(
            account_id=account_id,
            market_prices={},
        )

        assert result.safe

        with Session(engine) as session:
            lock_record = session.query(
                PaperTradingLockRecord
            ).filter_by(
                account_id=account_id
            ).one()

            assert lock_record.locked

    finally:
        engine.dispose()