"""Keep the steps taken during a workout, to take them off daily living.

Revision ID: 20261113_11
Revises: 20261113_10
Create Date: 2026-11-13 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261113_11"
down_revision: str | Sequence[str] | None = "20261113_10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("exercises", sa.Column("steps", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("exercises", "steps")
