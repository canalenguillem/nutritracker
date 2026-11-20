"""Keep what the watch measured about a night in its own columns.

Revision ID: 20261120_12
Revises: 20261113_11
Create Date: 2026-11-20 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261120_12"
down_revision: str | Sequence[str] | None = "20261113_11"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NUMBERS = (
    "asleep_minutes",
    "light_minutes",
    "deep_minutes",
    "rem_minutes",
    "awake_count",
    "awake_minutes",
    "hr_avg",
    "regularity_offset_min",
)


def upgrade() -> None:
    for name in _NUMBERS:
        op.add_column("sleep_entries", sa.Column(name, sa.Integer(), nullable=True))
    op.add_column("sleep_entries", sa.Column("device_label", sa.String(length=40), nullable=True))
    op.add_column("sleep_entries", sa.Column("source", sa.String(length=60), nullable=True))


def downgrade() -> None:
    op.drop_column("sleep_entries", "source")
    op.drop_column("sleep_entries", "device_label")
    for name in reversed(_NUMBERS):
        op.drop_column("sleep_entries", name)
