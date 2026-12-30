"""Add review-gated live order approvals.

Revision ID: 2d72ac11f344
Revises: 7685f190c0e8
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "2d72ac11f344"
down_revision: Union[str, Sequence[str], None] = "7685f190c0e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "live_order_approvals",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("symbol", sa.String(length=30), nullable=False),
        sa.Column("instrument_key", sa.String(length=100), nullable=False),
        sa.Column("side", sa.String(length=4), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("limit_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("quote_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("quote_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=30),
            nullable=False,
            server_default="PENDING_APPROVAL",
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("upstox_order_id", sa.String(length=100), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("live_order_approvals")
