from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
)

from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class PaperExecutionLedgerRecord(Base):
    """
    Persistent record of a simulated execution.

    Each completed paper order must have exactly one
    corresponding ledger entry.

    PAPER TRADING ONLY.
    """

    __tablename__ = "paper_execution_ledger"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    account_id: Mapped[int] = mapped_column(
        ForeignKey("paper_accounts.id"),
        nullable=False,
        index=True,
    )

    client_order_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        unique=True,
    )

    symbol: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    side: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
    )

    quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    fill_price: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
    )

    trade_value: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
    )

    trading_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
    )

    cash_change: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
    )

    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "quantity > 0",
            name="ck_ledger_positive_quantity",
        ),
        CheckConstraint(
            "fill_price > 0",
            name="ck_ledger_positive_price",
        ),
        CheckConstraint(
            "side IN ('BUY', 'SELL')",
            name="ck_ledger_valid_side",
        ),
    )