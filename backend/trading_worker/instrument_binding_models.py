from datetime import datetime, timezone

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)

from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class StrategyInstrumentBindingRecord(Base):
    """
    Persist one instrument binding per strategy version.

    PAPER TRADING ONLY.
    """

    __tablename__ = "strategy_instrument_bindings"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    strategy_version_id: Mapped[int] = mapped_column(
        ForeignKey("strategy_versions.id"),
        nullable=False,
    )

    symbol: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    instrument_key: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    exchange: Mapped[str] = mapped_column(
        String(20),
        default="NSE",
        nullable=False,
    )

    segment: Mapped[str] = mapped_column(
        String(20),
        default="NSE_EQ",
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "strategy_version_id",
            name="uq_strategy_version_instrument_binding",
        ),
    )