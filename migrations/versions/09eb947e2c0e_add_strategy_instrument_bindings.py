"""add strategy instrument bindings

Revision ID: 09eb947e2c0e
Revises: f77e6e175f84
Create Date: 2026-12-29 18:52:05.283927

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '09eb947e2c0e'
down_revision: Union[str, Sequence[str], None] = 'f77e6e175f84'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
