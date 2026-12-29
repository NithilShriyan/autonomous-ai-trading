from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db import models

from backend.paper_trading import persistence_models
from backend.paper_trading import execution_ledger_models

from backend.paper_trading.repository import (
    PaperTradingRepository,
)

from backend.paper_trading.safety_lock import (
    PaperTradingSafetyLock,
)

from backend.paper_trading.recovery import (
    PaperAccountRecovery,
)


def test_clean_account_recovery():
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

            # Ensure the required persistent safety-lock
            # record exists before reconciliation.
            PaperTradingSafetyLock(
                session
            ).get_or_create(account_id)

        with Session(engine) as session:
            report = PaperAccountRecovery(
                session
            ).recover(
                account_id=account_id,
                market_prices={},
            )

            assert report.valid, report.issues
            assert report.open_positions == 0
            assert report.equity == Decimal("5000")

    finally:
        engine.dispose()