"""Keep what a bioimpedance scale says beside the weight.

Revision ID: 20261120_16
Revises: 20261120_15
Create Date: 2026-11-20 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261120_16"
down_revision: str | Sequence[str] | None = "20261120_15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS: tuple[tuple[str, sa.types.TypeEngine[object]], ...] = (
    ("body_fat_pct", sa.Numeric(precision=4, scale=1)),
    ("muscle_kg", sa.Numeric(precision=5, scale=2)),
    ("water_pct", sa.Numeric(precision=4, scale=1)),
    ("visceral_fat", sa.Numeric(precision=4, scale=1)),
    ("bmr_kcal", sa.Integer()),
    ("source", sa.String(length=60)),
)


def upgrade() -> None:
    for name, kind in _COLUMNS:
        op.add_column("weight_entries", sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    for name, _ in reversed(_COLUMNS):
        op.drop_column("weight_entries", name)
