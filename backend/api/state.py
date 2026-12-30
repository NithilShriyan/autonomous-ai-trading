from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.paper_trading.ledger_reconciliation import (
    PaperLedgerReconciliation,
)
from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperTradingLockRecord,
)
from backend.paper_trading.repository import PaperTradingRepository


def get_or_create_paper_account(
    session: Session,
) -> PaperAccountRecord:
    account = session.scalar(
        select(PaperAccountRecord).order_by(PaperAccountRecord.id)
    )
    if account is not None:
        return account

    account = PaperTradingRepository(session).create_account(
        Decimal(str(get_settings().initial_capital))
    )
    lock = PaperTradingLockRecord(
        account_id=account.id,
        locked=True,
        reason="INITIAL_RECONCILIATION",
    )
    session.add(lock)
    session.flush()

    reconciliation = PaperLedgerReconciliation(session).reconcile(
        account.id
    )
    if reconciliation.passed:
        lock.locked = False
        lock.reason = "INITIAL_ACCOUNT_RECONCILED"

    session.commit()
    session.refresh(account)
    return account
