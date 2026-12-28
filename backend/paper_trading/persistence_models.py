from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class PaperAccountRecord(Base):
    __tablename__ = "paper_accounts"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    initial_capital: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
    )

    cash: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
    )

    emergency_stopped: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )


class PaperOrderRecord(Base):
    __tablename__ = "paper_orders"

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

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="PENDING",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )


class PaperPositionRecord(Base):
    __tablename__ = "paper_positions"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    
    )
    entry_cost: Mapped[Decimal] = mapped_column(
    Numeric(18, 4),
    nullable=False,
    default=Decimal("0"),
    )

    entry_time: Mapped[datetime] = mapped_column(
    DateTime(timezone=True),
    default=utc_now,
    nullable=False,
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("paper_accounts.id"),
        nullable=False,
        index=True,
    )

    symbol: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    entry_price: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "symbol",
            name="uq_paper_account_symbol",
        ),
    )


class PaperTradeRecord(Base):
    __tablename__ = "paper_trades"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )
    entry_price: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
        default=Decimal("0"),
    )

    exit_price: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
        default=Decimal("0"),
    )

    entry_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
        default=Decimal("0"),
    )

    exit_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
        default=Decimal("0"),
    )

    gross_pnl: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
        default=Decimal("0"),
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("paper_accounts.id"),
        nullable=False,
        index=True,
    )

    symbol: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    net_pnl: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        nullable=False,
    )

    closed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
class PaperTradingLockRecord(Base):
    __tablename__ = "paper_trading_locks"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    account_id: Mapped[int] = mapped_column(
        ForeignKey("paper_accounts.id"),
        nullable=False,
        unique=True,
    )

    locked: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
    )

    reason: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
        default="INITIAL_LOCK",
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )   