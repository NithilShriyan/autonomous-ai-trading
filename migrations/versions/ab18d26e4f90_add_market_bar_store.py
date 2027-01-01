"""Add persistent OHLCV market bars.

Revision ID: ab18d26e4f90
Revises: 8f62ac91de03
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "ab18d26e4f90"
down_revision: Union[str, Sequence[str], None] = "8f62ac91de03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create the OHLCV market bar table."""
    op.create_table(
        "market_bars",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(length=50), nullable=False),
        sa.Column("timeframe", sa.String(length=10), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Float(), nullable=False),
        sa.Column("high", sa.Float(), nullable=False),
        sa.Column("low", sa.Float(), nullable=False),
        sa.Column("close", sa.Float(), nullable=False),
        sa.Column("volume", sa.Float(), nullable=False),
        sa.CheckConstraint(
            "open > 0 AND high > 0 AND low > 0 AND close > 0",
            name="ck_market_bars_prices_positive",
        ),
        sa.CheckConstraint(
            "volume >= 0",
            name="ck_market_bars_volume_nonnegative",
        ),
        sa.CheckConstraint(
            "high >= low",
            name="ck_market_bars_high_gte_low",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "symbol",
            "timeframe",
            "timestamp",
            name="uq_market_bar_symbol_timeframe_timestamp",
        ),
    )


def downgrade() -> None:
    """Keep collected market history when rolling application code back."""
    pass
