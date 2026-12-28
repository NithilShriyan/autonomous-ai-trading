from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperOrderRecord,
    PaperPositionRecord,
)


@dataclass(frozen=True)
class RecoveryReport:
    account_id: int
    cash: Decimal
    equity: Decimal
    open_positions: int
    total_orders: int
    valid: bool
    issues: list[str]


class PaperAccountRecovery:
    """Restore and validate persistent paper-account state."""

    def __init__(self, session: Session):
        self.session = session

    def recover(
        self,
        account_id: int,
        market_prices: dict[str, Decimal],
    ) -> RecoveryReport:

        account = self.session.get(
            PaperAccountRecord,
            account_id,
        )

        if account is None:
            raise ValueError("Account not found.")

        positions = list(
            self.session.scalars(
                select(PaperPositionRecord).where(
                    PaperPositionRecord.account_id == account_id
                )
            ).all()
        )

        orders = list(
            self.session.scalars(
                select(PaperOrderRecord).where(
                    PaperOrderRecord.account_id == account_id
                )
            ).all()
        )

        issues = []

        if account.cash < 0:
            issues.append("NEGATIVE_CASH_BALANCE")

        if account.initial_capital <= 0:
            issues.append("INVALID_INITIAL_CAPITAL")

        exposure = Decimal("0")

        for position in positions:
            if position.quantity <= 0:
                issues.append(
                    f"INVALID_POSITION_QUANTITY:{position.symbol}"
                )
                continue

            if position.entry_price <= 0:
                issues.append(
                    f"INVALID_ENTRY_PRICE:{position.symbol}"
                )

            price = market_prices.get(position.symbol)

            if price is None or price <= 0:
                issues.append(
                    f"MISSING_OR_INVALID_PRICE:{position.symbol}"
                )
                continue

            exposure += price * position.quantity

        seen_order_ids = set()

        for order in orders:
            if order.client_order_id in seen_order_ids:
                issues.append(
                    f"DUPLICATE_ORDER:{order.client_order_id}"
                )

            seen_order_ids.add(order.client_order_id)

            if order.quantity <= 0:
                issues.append(
                    f"INVALID_ORDER_QUANTITY:{order.client_order_id}"
                )

        equity = account.cash + exposure

        if equity < 0:
            issues.append("NEGATIVE_ACCOUNT_EQUITY")

        return RecoveryReport(
            account_id=account_id,
            cash=account.cash,
            equity=equity,
            open_positions=len(positions),
            total_orders=len(orders),
            valid=len(issues) == 0,
            issues=issues,
        )