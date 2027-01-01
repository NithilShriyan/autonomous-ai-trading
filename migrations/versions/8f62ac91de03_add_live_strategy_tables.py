"""Create strategy bindings and live strategy storage tables.

Revision ID: 8f62ac91de03
Revises: 7d81a2c60f4e
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "8f62ac91de03"
down_revision: Union[str, Sequence[str], None] = "7d81a2c60f4e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    existing_tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "strategy_instrument_bindings" not in existing_tables:
        op.create_table(
            "strategy_instrument_bindings",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("strategy_version_id", sa.Integer(), nullable=False),
            sa.Column("symbol", sa.String(length=50), nullable=False),
            sa.Column("instrument_key", sa.String(length=150), nullable=False),
            sa.Column("exchange", sa.String(length=20), nullable=False),
            sa.Column("segment", sa.String(length=20), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(
                ["strategy_version_id"],
                ["strategy_versions.id"],
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "strategy_version_id",
                name="uq_strategy_version_instrument_binding",
            ),
        )
    if "auto_strategies" not in existing_tables:
        op.create_table(
            "auto_strategies",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("source", sa.String(length=10), nullable=False),
            sa.Column("config", sa.JSON(), nullable=False),
            sa.Column("metrics", sa.JSON(), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
    if "auto_trades" not in existing_tables:
        op.create_table(
            "auto_trades",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("data", sa.JSON(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )


def downgrade() -> None:
    # Tables may predate this migration and may contain account history.
    # Keep them intact rather than risk deleting existing data.
    pass
