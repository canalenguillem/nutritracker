"""Keep everything the Fitdays scale shows, and the mode it measured in.

Revision ID: 20261129_19
Revises: 20261120_18
Create Date: 2026-11-29 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261129_19"
down_revision: str | Sequence[str] | None = "20261120_18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS: tuple[tuple[str, sa.types.TypeEngine[object]], ...] = (
    ("bmi", sa.Numeric(precision=4, scale=1)),
    ("fat_mass_kg", sa.Numeric(precision=5, scale=2)),
    ("fat_free_mass_kg", sa.Numeric(precision=5, scale=2)),
    ("muscle_pct", sa.Numeric(precision=4, scale=1)),
    ("skeletal_muscle_pct", sa.Numeric(precision=4, scale=1)),
    ("bone_mass_kg", sa.Numeric(precision=5, scale=2)),
    ("protein_pct", sa.Numeric(precision=4, scale=1)),
    ("protein_mass_kg", sa.Numeric(precision=5, scale=2)),
    ("water_mass_kg", sa.Numeric(precision=5, scale=2)),
    ("subcutaneous_fat_pct", sa.Numeric(precision=4, scale=1)),
    ("body_age", sa.Integer()),
    ("recommended_weight_kg", sa.Numeric(precision=5, scale=2)),
    (
        "scale_mode",
        sa.Enum("NORMAL", "ATHLETE", name="scale_mode", native_enum=False, create_constraint=True),
    ),
)


def upgrade() -> None:
    for name, kind in _COLUMNS:
        op.add_column("weight_entries", sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    # MariaDB drops the enum's check with its column, and has no DROP CHECK.
    for name, _ in reversed(_COLUMNS):
        op.drop_column("weight_entries", name)
