from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.backtesting.costs import TradingCostCalculator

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


class AtomicSellExecutionError(Exception):
    """Raised when a simulated SELL cannot be executed."""


class AtomicPaperSellExecution:
    """
    Atomic paper SELL execution.

    Supports standalone and externally managed transactions.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        session: Session,
        externally_managed: bool = False,
    ):
        self.session = session
        self.costs = TradingCostCalculator()
        self.externally_managed = externally_managed

    def sell(
        self,
        account_id: int,
        order_id: str,
        symbol: str,
        market_price: Decimal,
    ) -> PaperTradeRecord:

        if not order_id.strip() or not symbol.strip():
            raise AtomicSellExecutionError(
                "Order ID and symbol are required."
            )

        if not market_price.is_finite() or market_price <= 0:
            raise AtomicSellExecutionError(
                "Market price must be positive and finite."
            )

        try:
            # 1. Load account
            account = self.session.get(
                PaperAccountRecord,
                account_id,
            )

            if account is None:
                raise AtomicSellExecutionError(
                    "Account not found."
                )

            # 2. Verify persistent safety-lock record
            lock_record = self.session.scalar(
                select(PaperTradingLockRecord).where(
                    PaperTradingLockRecord.account_id == account_id
                )
            )

            if lock_record is None:
                raise AtomicSellExecutionError(
                    "Persistent safety-lock record missing."
                )

            # Closing an existing position is permitted
            # while locked to reduce paper exposure.

            # 3. Duplicate order protection
            existing = self.session.scalar(
                select(PaperOrderRecord).where(
                    PaperOrderRecord.client_order_id == order_id
                )
            )

            if existing is not None:
                raise AtomicSellExecutionError(
                    "Duplicate order ID."
                )

            # 4. Locate existing position
            position = self.session.scalar(
                select(PaperPositionRecord).where(
                    PaperPositionRecord.account_id == account_id,
                    PaperPositionRecord.symbol == symbol,
                )
            )

            if position is None:
                raise AtomicSellExecutionError(
                    "No open position found."
                )

            quantity = position.quantity

            if quantity <= 0:
                raise AtomicSellExecutionError(
                    "Invalid position quantity."
                )

            # 5. Apply simulated SELL slippage
            fill_price = Decimal(
                str(
                    self.costs.apply_slippage(
                        float(market_price),
                        "SELL",
                    )
                )
            )

            if not fill_price.is_finite() or fill_price <= 0:
                raise AtomicSellExecutionError(
                    "Invalid simulated fill price."
                )

            # 6. Calculate trading costs and P&L
            trade_value = fill_price * quantity

            exit_cost = Decimal(
                str(
                    self.costs.sell_cost(
                        float(trade_value)
                    )
                )
            )

            if not exit_cost.is_finite() or exit_cost < 0:
                raise AtomicSellExecutionError(
                    "Invalid exit cost."
                )

            entry_value = position.entry_price * quantity

            gross_pnl = trade_value - entry_value

            net_pnl = (
                gross_pnl
                - position.entry_cost
                - exit_cost
            )

            cash_change = trade_value - exit_cost

            if cash_change < 0:
                raise AtomicSellExecutionError(
                    "Exit costs exceed sale proceeds."
                )

            # 7. Create SELL order
            order = PaperOrderRecord(
                account_id=account_id,
                client_order_id=order_id,
                symbol=symbol,
                side="SELL",
                quantity=quantity,
                status="FILLED",
            )

            # 8. Record completed trade
            trade = PaperTradeRecord(
                account_id=account_id,
                symbol=symbol,
                quantity=quantity,
                entry_price=position.entry_price,
                exit_price=fill_price,
                entry_cost=position.entry_cost,
                exit_cost=exit_cost,
                gross_pnl=gross_pnl,
                net_pnl=net_pnl,
            )

            # 9. Create persistent ledger entry
            ledger = PaperExecutionLedgerRecord(
                account_id=account_id,
                client_order_id=order_id,
                symbol=symbol,
                side="SELL",
                quantity=quantity,
                fill_price=fill_price,
                trade_value=trade_value,
                trading_cost=exit_cost,
                cash_change=cash_change,
            )

            # 10. Update account cash
            account.cash += cash_change

            # 11. Stage all database changes
            self.session.add_all([
                order,
                trade,
                ledger,
            ])

            self.session.delete(position)

            # 12. Commit or flush
            if self.externally_managed:
                self.session.flush()
            else:
                self.session.commit()
                self.session.refresh(trade)

            return trade

        except Exception:
            if not self.externally_managed:
                self.session.rollback()

            raise