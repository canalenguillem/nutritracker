"""Say whether a workout's calories include resting, and whether a day is complete.

Revision ID: 20261113_10
Revises: 20261112_09
Create Date: 2026-11-13 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261113_10"
down_revision: str | Sequence[str] | None = "20261112_09"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "exercises",
        sa.Column(
            "calories_kind",
            sa.Enum(
                "TOTAL", "ACTIVE", name="calories_kind", native_enum=False, create_constraint=True
            ),
            nullable=False,
            server_default="TOTAL",
        ),
    )
    op.add_column("daily_logs", sa.Column("complete", sa.Boolean(), nullable=True))
    op.add_column("daily_logs", sa.Column("status_note", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("daily_logs", "status_note")
    op.drop_column("daily_logs", "complete")
    op.drop_constraint("ck_exercises_calories_kind", "exercises", type_="check")
    op.drop_column("exercises", "calories_kind")
