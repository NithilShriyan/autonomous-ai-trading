from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperTradingLockRecord,
)
from backend.paper_trading.recovery import PaperAccountRecovery


class TradingLockedError(Exception):
    """Raised when trading is blocked by a persistent safety lock."""


class PaperTradingSafetyLock:
    """Manage persistent paper-trading safety locks."""

    def __init__(self, session: Session):
        self.session = session

    def get_or_create(self, account_id: int) -> PaperTradingLockRecord:
        account = self.session.get(
            PaperAccountRecord,
            account_id,
        )

        if account is None:
            raise ValueError("Account not found.")

        record = self.session.scalar(
            select(PaperTradingLockRecord).where(
                PaperTradingLockRecord.account_id == account_id
            )
        )

        if record is None:
            record = PaperTradingLockRecord(
                account_id=account_id,
                locked=True,
                reason="INITIAL_LOCK",
            )

            self.session.add(record)
            self.session.commit()
            self.session.refresh(record)

        return record

    def lock(
        self,
        account_id: int,
        reason: str,
    ) -> None:
        record = self.get_or_create(account_id)

        record.locked = True
        record.reason = reason

        self.session.commit()

    def assert_unlocked(self, account_id: int) -> None:
        record = self.get_or_create(account_id)

        if record.locked:
            raise TradingLockedError(
                f"Trading locked: {record.reason}"
            )

    def reconcile_and_unlock(
        self,
        account_id: int,
        market_prices: dict,
    ) -> bool:
        report = PaperAccountRecovery(
            self.session
        ).recover(
            account_id,
            market_prices,
        )

        record = self.get_or_create(account_id)

        if not report.valid:
            record.locked = True
            record.reason = "RECONCILIATION_FAILED"
            self.session.commit()
            return False

        record.locked = False
        record.reason = "RECONCILIATION_PASSED"

        self.session.commit()
        return True