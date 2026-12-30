"""Add persistent lease state for paper trading cycles.

Revision ID: c92a6f41b7e0
Revises: 2d72ac11f344
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c92a6f41b7e0"
down_revision: Union[str, Sequence[str], None] = "2d72ac11f344"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "trading_cycle_state" in inspector.get_table_names():
        existing_columns = {
            column["name"]
            for column in inspector.get_columns("trading_cycle_state")
        }
        required_columns = {
            "id",
            "owner_token",
            "lease_until",
            "status",
            "started_at",
            "last_completed_at",
            "last_error",
            "updated_at",
        }
        if not required_columns.issubset(existing_columns):
            raise RuntimeError(
                "Existing trading_cycle_state table has an incompatible schema."
            )
        return

    op.create_table(
        "trading_cycle_state",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_token", sa.String(length=64), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "last_completed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("last_error", sa.String(length=100), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
    )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "trading_cycle_state" not in inspector.get_table_names():
        return

    has_state = op.get_bind().execute(
        sa.text("SELECT 1 FROM trading_cycle_state LIMIT 1")
    ).first()
    if has_state is None:
        op.drop_table("trading_cycle_state")
