from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from backend.paper_trading.atomic_execution import (
    AtomicPaperExecution,
)
from backend.paper_trading.atomic_sell_execution import (
    AtomicPaperSellExecution,
)
from backend.paper_trading.ledger_reconciliation import (
    PaperLedgerReconciliation,
)
from backend.paper_trading.persistence_models import (
    PaperTradingLockRecord,
)
from backend.paper_trading.market_data_validator import (
    MarketDataValidator,
    MarketPriceSnapshot,
    MarketDataValidationError,
)
from backend.risk_management.configuration import (
    configured_risk_settings,
)
from backend.risk_management.models import RiskSettings


class SafeExecutionError(Exception):
    """Raised when coordinated paper execution is rejected."""


class SafePaperExecution:
    """
    Coordinate SQLite-backed paper execution.

    Features:
    - SQLite write reservation
    - Ledger reconciliation before BUY and SELL
    - Persistent safety locks
    - Market-data freshness validation
    - Atomic paper BUY and SELL execution

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        session: Session,
        market_validator: MarketDataValidator | None = None,
        risk_settings: RiskSettings | None = None,
    ):
        self.session = session
        self.market_validator = (
            market_validator or MarketDataValidator()
        )
        self.risk_settings = (
            risk_settings or configured_risk_settings()
        )

    def _begin(self):
        """
        Reserve the SQLite write transaction.
        """
        if self.session.in_transaction():
            raise SafeExecutionError(
                "Session already has an active transaction."
            )

        if self.session.get_bind().dialect.name != "sqlite":
            raise SafeExecutionError(
                "Only SQLite is supported."
            )

        self.session.execute(text("BEGIN IMMEDIATE"))

    def _persist_reconciliation_lock(
        self,
        account_id: int,
    ):
        """
        Persist a safety lock after a failed reconciliation.

        Must be called after rolling back the failed
        execution transaction.
        """
        lock_record = self.session.scalar(
            select(PaperTradingLockRecord).where(
                PaperTradingLockRecord.account_id == account_id
            )
        )

        if lock_record is None:
            lock_record = PaperTradingLockRecord(
                account_id=account_id,
                locked=True,
                reason="LEDGER_RECONCILIATION_FAILED",
            )
            self.session.add(lock_record)
        else:
            lock_record.locked = True
            lock_record.reason = "LEDGER_RECONCILIATION_FAILED"

        self.session.commit()

    def _validate_market_snapshot(
        self,
        snapshot: MarketPriceSnapshot,
        expected_symbol: str,
    ) -> Decimal:
        if snapshot.symbol != expected_symbol:
            raise SafeExecutionError(
                "MARKET_SYMBOL_MISMATCH"
            )

        try:
            return self.market_validator.validate(snapshot)
        except MarketDataValidationError as exc:
            raise SafeExecutionError(str(exc)) from exc

    def _reconcile_or_lock(
        self,
        account_id: int,
    ):
        """
        Verify ledger consistency.

        If reconciliation fails:
        1. Roll back the execution transaction.
        2. Persist the safety lock.
        3. Reject execution.
        """
        reconciliation = PaperLedgerReconciliation(
            self.session
        ).reconcile(account_id)

        if reconciliation.passed:
            return

        errors = ", ".join(reconciliation.errors)

        self.session.rollback()

        try:
            self._persist_reconciliation_lock(account_id)
        except Exception as exc:
            self.session.rollback()
            raise SafeExecutionError(
                "LEDGER_LOCK_PERSISTENCE_FAILED"
            ) from exc

        raise SafeExecutionError(
            "LEDGER_RECONCILIATION_FAILED: " + errors
        )

    def buy(
        self,
        account_id: int,
        order_id: str,
        symbol: str,
        market_snapshot: MarketPriceSnapshot,
        stop_loss: Decimal,
        market_prices: dict[str, Decimal] | None = None,
    ):
        market_price = self._validate_market_snapshot(
            market_snapshot,
            symbol,
        )

        try:
            self._begin()

            self._reconcile_or_lock(account_id)

            order = AtomicPaperExecution(
                self.session,
                externally_managed=True,
                risk_settings=self.risk_settings,
            ).buy(
                account_id=account_id,
                order_id=order_id,
                symbol=symbol,
                market_price=market_price,
                stop_loss=stop_loss,
                market_prices=market_prices,
            )

            self.session.commit()
            self.session.refresh(order)

            return order

        except Exception:
            self.session.rollback()
            raise

    def sell(
        self,
        account_id: int,
        order_id: str,
        symbol: str,
        market_snapshot: MarketPriceSnapshot,
    ):
        market_price = self._validate_market_snapshot(
            market_snapshot,
            symbol,
        )

        try:
            self._begin()

            self._reconcile_or_lock(account_id)

            trade = AtomicPaperSellExecution(
                self.session,
                externally_managed=True,
            ).sell(
                account_id=account_id,
                order_id=order_id,
                symbol=symbol,
                market_price=market_price,
            )

            self.session.commit()
            self.session.refresh(trade)

            return trade

        except Exception:
            self.session.rollback()
            raise