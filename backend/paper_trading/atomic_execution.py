from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.backtesting.costs import TradingCostCalculator
from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperOrderRecord,
    PaperPositionRecord,
)
from backend.risk_management.engine import RiskManagementEngine
from backend.risk_management.models import TradeRequest
from backend.paper_trading.persistence_models import (
    PaperTradingLockRecord,
)


class AtomicExecutionError(Exception):
    """Raised when a paper order cannot be executed."""


class AtomicPaperExecution:
    """
    Execute a simulated BUY with risk validation
    and database changes in one transaction.

    This implementation is paper-only.
    """

    def __init__(self, session: Session):
        self.session = session
        self.costs = TradingCostCalculator()

    def buy(
        self,
        account_id: int,
        order_id: str,
        symbol: str,
        market_price: Decimal,
        stop_loss: Decimal,
        market_prices: dict[str, Decimal] | None = None,
    ) -> PaperOrderRecord:

        if market_price <= 0:
            raise AtomicExecutionError(
                "Market price must be positive."
            )

        if not order_id.strip() or not symbol.strip():
            raise AtomicExecutionError(
                "Order ID and symbol are required."
            )

        prices = market_prices or {}

        try:
            account = self.session.get(
                PaperAccountRecord,
                account_id,
            )

            if account is None:
                raise AtomicExecutionError(
                    "Account not found."
                )

            if account.emergency_stopped:
                raise AtomicExecutionError(
                    "Emergency stop is active."
                )
            # Persistent safety lock must be explicitly cleared.
            lock_record = self.session.scalar(
                select(PaperTradingLockRecord).where(
                    PaperTradingLockRecord.account_id == account_id
                )
            )

            if lock_record is None or lock_record.locked:
                raise AtomicExecutionError(
                    "Persistent trading safety lock is active."
                )

            existing = self.session.scalar(
                select(PaperOrderRecord).where(
                    PaperOrderRecord.client_order_id == order_id
                )
            )

            if existing is not None:
                raise AtomicExecutionError(
                    "Duplicate order ID."
                )

            positions = list(
                self.session.scalars(
                    select(PaperPositionRecord).where(
                        PaperPositionRecord.account_id == account_id
                    )
                ).all()
            )

            exposure = Decimal("0")

            for position in positions:
                if position.symbol not in prices:
                    raise AtomicExecutionError(
                        f"Missing market price for {position.symbol}"
                    )

                exposure += (
                    prices[position.symbol]
                    * position.quantity
                )

            equity = account.cash + exposure

            request = TradeRequest(
                order_id=order_id,
                symbol=symbol,
                entry_price=market_price,
                stop_loss=stop_loss,
                available_cash=account.cash,
                account_equity=equity,
                daily_realized_pnl=Decimal("0"),
                open_positions=len(positions),
                current_exposure=exposure,
            )

            risk_engine = RiskManagementEngine()
            decision = risk_engine.evaluate(request)

            if not decision.approved:
                raise AtomicExecutionError(
                    decision.reason
                )

            fill_price = Decimal(
                str(
                    self.costs.apply_slippage(
                        float(market_price),
                        "BUY",
                    )
                )
            )

            quantity = decision.quantity
            trade_value = fill_price * quantity

            entry_cost = Decimal(
                str(
                    self.costs.buy_cost(
                        float(trade_value)
                    )
                )
            )

            while (
                quantity > 0
                and trade_value + entry_cost > account.cash
            ):
                quantity -= 1
                trade_value = fill_price * quantity
                entry_cost = Decimal(
                    str(
                        self.costs.buy_cost(
                            float(trade_value)
                        )
                    )
                )

            if quantity <= 0:
                raise AtomicExecutionError(
                    "Insufficient cash after costs."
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

            account.cash -= trade_value + entry_cost

            self.session.add(order)
            self.session.add(position)

            self.session.commit()
            self.session.refresh(order)

            return order

        except Exception:
            self.session.rollback()
            raise