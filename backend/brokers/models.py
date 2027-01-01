from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


class LiveOrderApprovalRecord(Base):
    __tablename__ = "live_order_approvals"

    id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
    )

    symbol: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    instrument_key: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    side: Mapped[str] = mapped_column(
        String(4),
        nullable=False,
    )

    quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    limit_price: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
    )

    quote_price: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
    )

    quote_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="PENDING_APPROVAL",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Keep the legacy field so existing order-approval data remains mapped.
    upstox_order_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    broker_status: Mapped[str | None] = mapped_column(
        String(40),
        nullable=True,
    )

    filled_quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    pending_quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    average_price: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4),
        nullable=True,
    )

    status_message: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    error_code: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
