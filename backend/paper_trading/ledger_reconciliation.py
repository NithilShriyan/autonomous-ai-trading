from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperOrderRecord,
    PaperPositionRecord,
    PaperTradeRecord,
    PaperTradingLockRecord,
)

from backend.paper_trading.execution_ledger_models import (
    PaperExecutionLedgerRecord,
)


MONEY_TOLERANCE = Decimal("0.0001")


@dataclass
class ReconciliationResult:
    account_id: int
    passed: bool
    expected_cash: Decimal
    actual_cash: Decimal
    errors: list[str] = field(default_factory=list)


class PaperLedgerReconciliation:
    """
    Validate persistent paper-trading accounting records.

    If reconciliation fails, persistently lock the account.

    Reconciliation does not automatically unlock an account.
    """

    def __init__(self, session: Session):
        self.session = session

    def reconcile(self, account_id: int) -> ReconciliationResult:

        account = self.session.get(
            PaperAccountRecord,
            account_id,
        )

        if account is None:
            raise ValueError("Paper account not found.")

        errors = []

        # --------------------------------------------------
        # 1. Load ledger entries
        # --------------------------------------------------

        ledger_entries = list(
            self.session.scalars(
                select(PaperExecutionLedgerRecord).where(
                    PaperExecutionLedgerRecord.account_id == account_id
                )
            ).all()
        )

        # --------------------------------------------------
        # 2. Recalculate cash
        # --------------------------------------------------

        expected_cash = Decimal(str(account.initial_capital))

        for entry in ledger_entries:
            expected_cash += Decimal(str(entry.cash_change))

        actual_cash = Decimal(str(account.cash))

        if abs(expected_cash - actual_cash) > MONEY_TOLERANCE:
            errors.append("CASH_BALANCE_MISMATCH")

        # --------------------------------------------------
        # 3. Validate ledger arithmetic
        # --------------------------------------------------

        for entry in ledger_entries:

            trade_value = (
                Decimal(str(entry.fill_price))
                * entry.quantity
            )

            recorded_value = Decimal(str(entry.trade_value))
            trading_cost = Decimal(str(entry.trading_cost))
            cash_change = Decimal(str(entry.cash_change))

            if entry.quantity <= 0:
                errors.append(
                    f"INVALID_QUANTITY:{entry.client_order_id}"
                )

            if abs(trade_value - recorded_value) > MONEY_TOLERANCE:
                errors.append(
                    f"TRADE_VALUE_MISMATCH:{entry.client_order_id}"
                )

            if trading_cost < 0:
                errors.append(
                    f"NEGATIVE_TRADING_COST:{entry.client_order_id}"
                )

            if entry.side == "BUY":
                expected_change = -(recorded_value + trading_cost)

            elif entry.side == "SELL":
                expected_change = recorded_value - trading_cost

            else:
                errors.append(
                    f"INVALID_SIDE:{entry.client_order_id}"
                )
                continue

            if abs(expected_change - cash_change) > MONEY_TOLERANCE:
                errors.append(
                    f"CASH_MOVEMENT_MISMATCH:{entry.client_order_id}"
                )

        # --------------------------------------------------
        # 4. Verify filled orders have ledger entries
        # --------------------------------------------------

        orders = list(
            self.session.scalars(
                select(PaperOrderRecord).where(
                    PaperOrderRecord.account_id == account_id,
                    PaperOrderRecord.status == "FILLED",
                )
            ).all()
        )

        ledger_by_order = {
            entry.client_order_id: entry
            for entry in ledger_entries
        }

        for order in orders:

            entry = ledger_by_order.get(
                order.client_order_id
            )

            if entry is None:
                errors.append(
                    f"MISSING_LEDGER:{order.client_order_id}"
                )
                continue

            if (
                entry.symbol != order.symbol
                or entry.side != order.side
                or entry.quantity != order.quantity
            ):
                errors.append(
                    f"ORDER_LEDGER_MISMATCH:{order.client_order_id}"
                )

        # --------------------------------------------------
        # 5. Verify ledger entries have filled orders
        # --------------------------------------------------

        order_ids = {
            order.client_order_id
            for order in orders
        }

        for entry in ledger_entries:
            if entry.client_order_id not in order_ids:
                errors.append(
                    f"ORPHAN_LEDGER:{entry.client_order_id}"
                )

        # --------------------------------------------------
        # 6. Validate open positions
        # --------------------------------------------------

        positions = list(
            self.session.scalars(
                select(PaperPositionRecord).where(
                    PaperPositionRecord.account_id == account_id
                )
            ).all()
        )

        for position in positions:

            if position.quantity <= 0:
                errors.append(
                    f"INVALID_POSITION_QUANTITY:{position.symbol}"
                )

            if position.entry_price <= 0:
                errors.append(
                    f"INVALID_ENTRY_PRICE:{position.symbol}"
                )

            if position.entry_cost < 0:
                errors.append(
                    f"INVALID_ENTRY_COST:{position.symbol}"
                )

        # --------------------------------------------------
        # 7. Validate completed trade P&L
        # --------------------------------------------------

        trades = list(
            self.session.scalars(
                select(PaperTradeRecord).where(
                    PaperTradeRecord.account_id == account_id
                )
            ).all()
        )

        for trade in trades:

            expected_gross = (
                (trade.exit_price - trade.entry_price)
                * trade.quantity
            )

            expected_net = (
                expected_gross
                - trade.entry_cost
                - trade.exit_cost
            )

            if (
                abs(expected_gross - trade.gross_pnl)
                > MONEY_TOLERANCE
            ):
                errors.append(
                    f"GROSS_PNL_MISMATCH:{trade.id}"
                )

            if (
                abs(expected_net - trade.net_pnl)
                > MONEY_TOLERANCE
            ):
                errors.append(
                    f"NET_PNL_MISMATCH:{trade.id}"
                )

        # --------------------------------------------------
        # 8. Lock account if reconciliation fails
        # --------------------------------------------------

        lock_record = self.session.scalar(
            select(PaperTradingLockRecord).where(
                PaperTradingLockRecord.account_id == account_id
            )
        )

        if lock_record is None:
            errors.append("MISSING_SAFETY_LOCK")

        passed = len(errors) == 0

        if not passed and lock_record is not None:
            lock_record.locked = True
            lock_record.reason = "LEDGER_RECONCILIATION_FAILED"

        return ReconciliationResult(
            account_id=account_id,
            passed=passed,
            expected_cash=expected_cash,
            actual_cash=actual_cash,
            errors=errors,
        )