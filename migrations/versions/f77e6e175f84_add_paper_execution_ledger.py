"""Add persistent paper execution ledger.

Revision ID: f77e6e175f84
Revises: 32341872db6e
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f77e6e175f84"

down_revision: Union[str, Sequence[str], None] = (
    "32341872db6e"
)

branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create the paper execution ledger."""

    op.create_table(
        "paper_execution_ledger",

        sa.Column(
            "id",
            sa.Integer(),
            primary_key=True,
        ),

        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("paper_accounts.id"),
            nullable=False,
        ),

        sa.Column(
            "client_order_id",
            sa.String(length=100),
            nullable=False,
            unique=True,
        ),

        sa.Column(
            "symbol",
            sa.String(length=50),
            nullable=False,
        ),

        sa.Column(
            "side",
            sa.String(length=10),
            nullable=False,
        ),

        sa.Column(
            "quantity",
            sa.Integer(),
            nullable=False,
        ),

        sa.Column(
            "fill_price",
            sa.Numeric(18, 4),
            nullable=False,
        ),

        sa.Column(
            "trade_value",
            sa.Numeric(18, 4),
            nullable=False,
        ),

        sa.Column(
            "trading_cost",
            sa.Numeric(18, 4),
            nullable=False,
        ),

        sa.Column(
            "cash_change",
            sa.Numeric(18, 4),
            nullable=False,
        ),

        sa.Column(
            "executed_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),

        sa.CheckConstraint(
            "quantity > 0",
            name="ck_ledger_positive_quantity",
        ),

        sa.CheckConstraint(
            "fill_price > 0",
            name="ck_ledger_positive_price",
        ),

        sa.CheckConstraint(
            "side IN ('BUY', 'SELL')",
            name="ck_ledger_valid_side",
        ),
    )

    op.create_index(
        "ix_paper_execution_ledger_account_id",
        "paper_execution_ledger",
        ["account_id"],
    )


def downgrade() -> None:
    """Remove the paper execution ledger."""

    op.drop_index(
        "ix_paper_execution_ledger_account_id",
        table_name="paper_execution_ledger",
    )

    op.drop_table("paper_execution_ledger")