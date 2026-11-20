"""Keep what the watch recorded about a workout, apart from what counts.

Revision ID: 20261120_13
Revises: 20261120_12
Create Date: 2026-11-20 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261120_13"
down_revision: str | Sequence[str] | None = "20261120_12"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS: tuple[tuple[str, sa.types.TypeEngine[object]], ...] = (
    ("hr_avg", sa.Integer()),
    ("hr_max", sa.Integer()),
    ("zone_light_s", sa.Integer()),
    ("zone_intensive_s", sa.Integer()),
    ("zone_aerobic_s", sa.Integer()),
    ("zone_anaerobic_s", sa.Integer()),
    ("zone_vo2max_s", sa.Integer()),
    ("aerobic_te", sa.Numeric(precision=3, scale=1)),
    ("anaerobic_te", sa.Numeric(precision=3, scale=1)),
    ("training_load", sa.Integer()),
    ("recovery_hours", sa.Integer()),
    ("device_start", sa.DateTime()),
    ("device_duration_s", sa.Integer()),
    ("device_kcal_active", sa.Integer()),
    ("device_kcal_total", sa.Integer()),
    ("distance_km", sa.Numeric(precision=6, scale=2)),
    ("adjusted", sa.Boolean()),
    ("adjust_reason", sa.String(length=200)),
)


def upgrade() -> None:
    for name, kind in _COLUMNS:
        op.add_column("exercises", sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    for name, _ in reversed(_COLUMNS):
        op.drop_column("exercises", name)
