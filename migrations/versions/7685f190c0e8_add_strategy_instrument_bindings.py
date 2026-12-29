"""add strategy instrument bindings

Revision ID: 7685f190c0e8
Revises: 09eb947e2c0e
Create Date: 2026-12-29 18:55:06.072291

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7685f190c0e8'
down_revision: Union[str, Sequence[str], None] = '09eb947e2c0e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
