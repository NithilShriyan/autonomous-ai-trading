"""Add reproducible portfolio backtest records and events.

Revision ID: c40e6dc3c6a1
Revises: ab18d26e4f90
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c40e6dc3c6a1"
down_revision: Union[str, Sequence[str], None] = "ab18d26e4f90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "backtest_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column("product", sa.String(length=20), nullable=False),
        sa.Column("data_source", sa.String(length=40), nullable=False),
        sa.Column("strategy_id", sa.String(length=100), nullable=False),
        sa.Column("strategy_version", sa.String(length=100), nullable=False),
        sa.Column("hmm_model_version", sa.String(length=64), nullable=True),
        sa.Column("approval_ready", sa.Boolean(), nullable=False),
        sa.Column("config_snapshot", sa.JSON(), nullable=False),
        sa.Column("dataset_references", sa.JSON(), nullable=False),
        sa.Column("results", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "backtest_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("backtest_run_id", sa.String(length=36), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["backtest_run_id"],
            ["backtest_runs.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_backtest_events_backtest_run_id",
        "backtest_events",
        ["backtest_run_id"],
    )
    op.create_index(
        "ix_backtest_events_occurred_at",
        "backtest_events",
        ["occurred_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_backtest_events_occurred_at",
        table_name="backtest_events",
    )
    op.drop_index(
        "ix_backtest_events_backtest_run_id",
        table_name="backtest_events",
    )
    op.drop_table("backtest_events")
    op.drop_table("backtest_runs")
