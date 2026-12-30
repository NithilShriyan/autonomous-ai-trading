"""Add broker order status and fill reconciliation fields.

Revision ID: 7d81a2c60f4e
Revises: c92a6f41b7e0
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "7d81a2c60f4e"
down_revision: Union[str, Sequence[str], None] = "c92a6f41b7e0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "live_order_approvals",
        sa.Column("broker_status", sa.String(length=40), nullable=True),
    )
    op.add_column(
        "live_order_approvals",
        sa.Column(
            "filled_quantity",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "live_order_approvals",
        sa.Column(
            "pending_quantity",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "live_order_approvals",
        sa.Column("average_price", sa.Numeric(18, 4), nullable=True),
    )
    op.add_column(
        "live_order_approvals",
        sa.Column("status_message", sa.String(length=500), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("live_order_approvals", "status_message")
    op.drop_column("live_order_approvals", "average_price")
    op.drop_column("live_order_approvals", "pending_quantity")
    op.drop_column("live_order_approvals", "filled_quantity")
    op.drop_column("live_order_approvals", "broker_status")
