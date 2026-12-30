from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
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

from backend.risk_management.engine import RiskManagementEngine
from backend.risk_management.models import RiskSettings, TradeRequest
from backend.risk_management.configuration import (
    configured_risk_settings,
)


class AtomicExecutionError(Exception):
    """Raised when a simulated BUY cannot be executed."""


class AtomicPaperExecution:
    """
    Execute risk-authorized paper BUY orders.

    Features:
    - Persistent emergency-stop protection
    - Persistent safety-lock validation
    - Duplicate order prevention
    - One-position limit
    - Daily realized P&L validation
    - Risk-based position sizing
    - Simulated slippage and trading costs
    - Persistent execution ledger
    - Transaction rollback protection

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        session: Session,
        externally_managed: bool = False,
        risk_settings: RiskSettings | None = None,
    ):
        self.session = session
        self.costs = TradingCostCalculator()
        self.externally_managed = externally_managed
        self.risk_engine = RiskManagementEngine(
            risk_settings or configured_risk_settings()
        )

    def get_daily_realized_pnl(
        self,
        account_id: int,
    ) -> Decimal:
        """
        Calculate today's realized P&L.

        Trading timezone: Asia/Kolkata.
        Database timestamps: UTC.
        """
        india_tz = ZoneInfo("Asia/Kolkata")
        today = datetime.now(india_tz).date()

        start_ist = datetime.combine(
            today,
            time.min,
            tzinfo=india_tz,
        )

        end_ist = start_ist + timedelta(days=1)

        start_utc = start_ist.astimezone(timezone.utc)
        end_utc = end_ist.astimezone(timezone.utc)

        if self.session.get_bind().dialect.name == "sqlite":
            start_utc = start_utc.replace(tzinfo=None)
            end_utc = end_utc.replace(tzinfo=None)

        result = self.session.scalar(
            select(func.sum(PaperTradeRecord.net_pnl)).where(
                PaperTradeRecord.account_id == account_id,
                PaperTradeRecord.closed_at >= start_utc,
                PaperTradeRecord.closed_at < end_utc,
            )
        )

        if result is None:
            return Decimal("0")

        return Decimal(str(result))

    def buy(
        self,
        account_id: int,
        order_id: str,
        symbol: str,
        market_price: Decimal,
        stop_loss: Decimal,
        market_prices: dict[str, Decimal] | None = None,
    ) -> PaperOrderRecord:
        """
        Execute a simulated BUY.

        When externally_managed=True, the caller controls
        transaction commit and rollback.

        The caller must acquire the required database write
        reservation before invoking this method concurrently.
        """

        if not isinstance(market_price, Decimal):
            raise AtomicExecutionError(
                "INVALID_MARKET_PRICE_TYPE"
            )

        if not market_price.is_finite() or market_price <= 0:
            raise AtomicExecutionError(
                "INVALID_MARKET_PRICE"
            )

        if not isinstance(stop_loss, Decimal):
            raise AtomicExecutionError(
                "INVALID_STOP_LOSS_TYPE"
            )

        if not stop_loss.is_finite():
            raise AtomicExecutionError(
                "INVALID_STOP_LOSS"
            )

        if stop_loss <= 0 or stop_loss >= market_price:
            raise AtomicExecutionError(
                "INVALID_STOP_LOSS_RANGE"
            )

        if not isinstance(order_id, str) or not order_id.strip():
            raise AtomicExecutionError(
                "ORDER_ID_REQUIRED"
            )

        if not isinstance(symbol, str) or not symbol.strip():
            raise AtomicExecutionError(
                "SYMBOL_REQUIRED"
            )

        prices = market_prices if market_prices is not None else {}

        try:
            # 1. Load account.
            account = self.session.get(
                PaperAccountRecord,
                account_id,
            )

            if account is None:
                raise AtomicExecutionError(
                    "ACCOUNT_NOT_FOUND"
                )

            # 2. Emergency stop.
            if account.emergency_stopped:
                raise AtomicExecutionError(
                    "EMERGENCY_STOP_ACTIVE"
                )

            # 3. Persistent safety lock.
            lock_record = self.session.scalar(
                select(PaperTradingLockRecord).where(
                    PaperTradingLockRecord.account_id == account_id
                )
            )

            if lock_record is None or lock_record.locked:
                raise AtomicExecutionError(
                    "PERSISTENT_SAFETY_LOCK_ACTIVE"
                )

            # 4. Duplicate order check.
            existing_order = self.session.scalar(
                select(PaperOrderRecord).where(
                    PaperOrderRecord.client_order_id == order_id
                )
            )

            if existing_order is not None:
                raise AtomicExecutionError(
                    "DUPLICATE_ORDER_ID"
                )

            # 5. Load open positions.
            positions = list(
                self.session.scalars(
                    select(PaperPositionRecord).where(
                        PaperPositionRecord.account_id == account_id
                    )
                ).all()
            )

            if len(positions) >= self.risk_engine.settings.max_open_positions:
                raise AtomicExecutionError(
                    "OPEN_POSITION_LIMIT_REACHED"
                )

            # 6. Calculate account equity.
            cash = Decimal(str(account.cash))

            if not cash.is_finite() or cash <= 0:
                raise AtomicExecutionError(
                    "INSUFFICIENT_ACCOUNT_CASH"
                )

            exposure = sum(
                (
                    Decimal(str(position.entry_price))
                    * position.quantity
                    for position in positions
                ),
                Decimal("0"),
            )
            equity = cash + exposure

            # 7. Daily realized P&L.
            daily_pnl = self.get_daily_realized_pnl(
                account_id
            )

            # 8. Build risk request.
            request = TradeRequest(
                order_id=order_id,
                symbol=symbol,
                entry_price=market_price,
                stop_loss=stop_loss,
                available_cash=cash,
                account_equity=equity,
                daily_realized_pnl=daily_pnl,
                open_positions=len(positions),
                current_exposure=exposure,
            )

            # 9. Independent risk validation.
            decision = self.risk_engine.evaluate(request)

            if not decision.approved:
                raise AtomicExecutionError(
                    decision.reason
                )

            # 10. Simulated BUY slippage.
            fill_price = Decimal(
                str(
                    self.costs.apply_slippage(
                        float(market_price),
                        "BUY",
                    )
                )
            )

            if not fill_price.is_finite() or fill_price <= 0:
                raise AtomicExecutionError(
                    "INVALID_SIMULATED_FILL_PRICE"
                )

            # 11. Determine quantity.
            quantity = int(decision.quantity)

            if quantity <= 0:
                raise AtomicExecutionError(
                    "INVALID_ORDER_QUANTITY"
                )

            trade_value = fill_price * quantity

            entry_cost = Decimal(
                str(
                    self.costs.buy_cost(
                        float(trade_value)
                    )
                )
            )

            # 12. Adjust quantity for trading costs.
            while (
                quantity > 0
                and trade_value + entry_cost > cash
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
                    "INSUFFICIENT_CASH_AFTER_COSTS"
                )

            if not entry_cost.is_finite() or entry_cost < 0:
                raise AtomicExecutionError(
                    "INVALID_TRADING_COST"
                )

            # 13. Calculate cash movement.
            cash_change = -(trade_value + entry_cost)

            remaining_cash = cash + cash_change

            if remaining_cash < 0:
                raise AtomicExecutionError(
                    "NEGATIVE_CASH_PREVENTED"
                )

            # 14. Create order.
            order = PaperOrderRecord(
                account_id=account_id,
                client_order_id=order_id,
                symbol=symbol,
                side="BUY",
                quantity=quantity,
                status="FILLED",
            )

            # 15. Create position.
            position = PaperPositionRecord(
                account_id=account_id,
                symbol=symbol,
                quantity=quantity,
                entry_price=fill_price,
                entry_cost=entry_cost,
            )

            # 16. Create ledger entry.
            ledger = PaperExecutionLedgerRecord(
                account_id=account_id,
                client_order_id=order_id,
                symbol=symbol,
                side="BUY",
                quantity=quantity,
                fill_price=fill_price,
                trade_value=trade_value,
                trading_cost=entry_cost,
                cash_change=cash_change,
            )

            # 17. Update account.
            account.cash = remaining_cash

            # 18. Stage database changes.
            self.session.add_all([
                order,
                position,
                ledger,
            ])

            # 19. Transaction handling.
            if self.externally_managed:
                self.session.flush()
            else:
                self.session.commit()
                self.session.refresh(order)

            return order

        except Exception:
            if not self.externally_managed:
                self.session.rollback()

            raise