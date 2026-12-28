from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.backtesting.costs import TradingCostCalculator
from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperOrderRecord,
    PaperPositionRecord,
    PaperTradeRecord,
)


class PaperExecutionError(Exception):
    """Raised when simulated order execution is rejected."""


class PaperExecutionService:
    """
    Execute simulated trades using one database transaction.

    This service never communicates with a real broker.
    """

    def __init__(self, session: Session):
        self.session = session
        self.costs = TradingCostCalculator()

    def execute_buy(
        self,
        account_id: int,
        order_id: str,
        symbol: str,
        quantity: int,
        market_price: Decimal,
    ) -> PaperOrderRecord:

        if quantity <= 0 or market_price <= 0:
            raise PaperExecutionError(
                "Invalid quantity or market price."
            )

        try:
            account = self.session.get(
                PaperAccountRecord,
                account_id,
            )

            if account is None:
                raise PaperExecutionError("Account not found.")

            if account.emergency_stopped:
                raise PaperExecutionError(
                    "Emergency stop is active."
                )

            existing = self.session.scalar(
                select(PaperOrderRecord).where(
                    PaperOrderRecord.client_order_id == order_id
                )
            )

            if existing is not None:
                raise PaperExecutionError(
                    "Duplicate order ID."
                )

            existing_position = self.session.scalar(
                select(PaperPositionRecord).where(
                    PaperPositionRecord.account_id == account_id,
                    PaperPositionRecord.symbol == symbol,
                )
            )

            if existing_position is not None:
                raise PaperExecutionError(
                    "Position already exists."
                )

            fill_price = Decimal(
                str(
                    self.costs.apply_slippage(
                        float(market_price),
                        "BUY",
                    )
                )
            )

            trade_value = fill_price * quantity

            entry_cost = Decimal(
                str(self.costs.buy_cost(float(trade_value)))
            )

            total_required = trade_value + entry_cost

            if total_required > account.cash:
                raise PaperExecutionError(
                    "Insufficient available cash."
                )

            order = PaperOrderRecord(
                account_id=account_id,
                client_order_id=order_id,
                symbol=symbol,
                side="BUY",
                quantity=quantity,
                status="FILLED",
            )

            position = PaperPositionRecord(
                account_id=account_id,
                symbol=symbol,
                quantity=quantity,
                entry_price=fill_price,
                entry_cost=entry_cost,
            )

            account.cash -= total_required

            self.session.add(order)
            self.session.add(position)

            self.session.commit()
            self.session.refresh(order)

            return order

        except Exception:
            self.session.rollback()
            raise

    def execute_sell(
        self,
        account_id: int,
        order_id: str,
        symbol: str,
        market_price: Decimal,
    ) -> PaperOrderRecord:

        if market_price <= 0:
            raise PaperExecutionError(
                "Market price must be positive."
            )

        try:
            account = self.session.get(
                PaperAccountRecord,
                account_id,
            )

            if account is None:
                raise PaperExecutionError("Account not found.")

            existing_order = self.session.scalar(
                select(PaperOrderRecord).where(
                    PaperOrderRecord.client_order_id == order_id
                )
            )

            if existing_order is not None:
                raise PaperExecutionError(
                    "Duplicate order ID."
                )

            position = self.session.scalar(
                select(PaperPositionRecord).where(
                    PaperPositionRecord.account_id == account_id,
                    PaperPositionRecord.symbol == symbol,
                )
            )

            if position is None:
                raise PaperExecutionError(
                    "No open position."
                )

            fill_price = Decimal(
                str(
                    self.costs.apply_slippage(
                        float(market_price),
                        "SELL",
                    )
                )
            )

            sell_value = fill_price * position.quantity

            exit_cost = Decimal(
                str(self.costs.sell_cost(float(sell_value)))
            )

            gross_pnl = (
                fill_price - position.entry_price
            ) * position.quantity

            # Entry fees must be stored per position in a
            # later schema revision for complete net P&L.
            net_pnl = (
                gross_pnl
                - position.entry_cost
                - exit_cost
            )

            account.cash += sell_value - exit_cost

            order = PaperOrderRecord(
                account_id=account_id,
                client_order_id=order_id,
                symbol=symbol,
                side="SELL",
                quantity=position.quantity,
                status="FILLED",
            )

            trade = PaperTradeRecord(
                account_id=account_id,
                symbol=symbol,
                quantity=position.quantity,
                entry_price=position.entry_price,
                exit_price=fill_price,
                entry_cost=position.entry_cost,
                exit_cost=exit_cost,
                gross_pnl=gross_pnl,
                net_pnl=net_pnl,
            )

            self.session.add(order)
            self.session.add(trade)
            self.session.delete(position)

            self.session.commit()
            self.session.refresh(order)

            return order

        except Exception:
            self.session.rollback()
            raise