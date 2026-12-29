from dataclasses import dataclass
from decimal import Decimal
from typing import Callable

from sqlalchemy.orm import Session

from backend.paper_trading.recovery import PaperAccountRecovery
from backend.paper_trading.ledger_reconciliation import (
    PaperLedgerReconciliation,
)
from backend.paper_trading.safety_lock import PaperTradingSafetyLock


@dataclass(frozen=True)
class StartupRecoveryResult:
    account_id: int
    safe: bool
    reasons: list[str]


class PaperStartupRecovery:
    """
    Validate persistent paper-trading state after restart.

    Never automatically unlock trading.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session],
    ):
        self.session_factory = session_factory

    def run(
        self,
        account_id: int,
        market_prices: dict[str, Decimal],
    ) -> StartupRecoveryResult:

        reasons: list[str] = []

        with self.session_factory() as session:
            safety_lock = PaperTradingSafetyLock(session)

            # Lock trading before performing recovery.
            safety_lock.lock(
                account_id,
                "STARTUP_RECOVERY_IN_PROGRESS",
            )

            account_report = PaperAccountRecovery(
                session
            ).recover(
                account_id,
                market_prices,
            )

            if not account_report.valid:
                reasons.extend(account_report.issues)

            ledger_report = PaperLedgerReconciliation(
                session
            ).reconcile(account_id)

            if not ledger_report.passed:
                reasons.extend(ledger_report.errors)

            if reasons:
                safety_lock.lock(
                    account_id,
                    "STARTUP_RECOVERY_FAILED",
                )

            return StartupRecoveryResult(
                account_id=account_id,
                safe=len(reasons) == 0,
                reasons=reasons,
            )