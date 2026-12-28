from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperOrderRecord,
)


class PaperTradingRepository:
    """Database operations for persistent paper trading."""

    def __init__(self, session: Session):
        self.session = session

    def create_account(
        self,
        initial_capital: Decimal = Decimal("5000"),
    ) -> PaperAccountRecord:

        if initial_capital <= 0:
            raise ValueError("Initial capital must be positive.")

        account = PaperAccountRecord(
            initial_capital=initial_capital,
            cash=initial_capital,
            emergency_stopped=False,
        )

        self.session.add(account)
        self.session.commit()
        self.session.refresh(account)

        return account

    def get_account(
        self,
        account_id: int,
    ) -> PaperAccountRecord | None:

        return self.session.get(
            PaperAccountRecord,
            account_id,
        )

    def set_emergency_stop(
        self,
        account_id: int,
        stopped: bool,
    ) -> None:

        account = self.get_account(account_id)

        if account is None:
            raise ValueError("Account not found.")

        account.emergency_stopped = stopped
        self.session.commit()

    def create_order(
        self,
        account_id: int,
        client_order_id: str,
        symbol: str,
        side: str,
        quantity: int,
    ) -> PaperOrderRecord:

        if quantity <= 0:
            raise ValueError("Quantity must be positive.")

        if side not in {"BUY", "SELL"}:
            raise ValueError("Invalid order side.")

        account = self.get_account(account_id)

        if account is None:
            raise ValueError("Account not found.")

        if account.emergency_stopped:
            raise ValueError("Emergency stop is active.")

        existing = self.session.scalar(
            select(PaperOrderRecord).where(
                PaperOrderRecord.client_order_id
                == client_order_id
            )
        )

        if existing is not None:
            raise ValueError("Duplicate order ID.")

        order = PaperOrderRecord(
            account_id=account_id,
            client_order_id=client_order_id,
            symbol=symbol,
            side=side,
            quantity=quantity,
            status="PENDING",
        )

        self.session.add(order)
        self.session.commit()
        self.session.refresh(order)

        return order