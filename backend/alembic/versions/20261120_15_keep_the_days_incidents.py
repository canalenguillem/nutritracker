"""Keep the day's incidents: cramps, wakings in the night, pains.

Revision ID: 20261120_15
Revises: 20261120_14
Create Date: 2026-11-20 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261120_15"
down_revision: str | Sequence[str] | None = "20261120_14"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "day_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("log_date", sa.Date(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=True),
        sa.Column(
            "type",
            sa.Enum(
                "CALAMBRE",
                "DESPERTAR_NOCTURNO",
                "DOLOR",
                "SINTOMA",
                "OTRO",
                name="event_type",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("severity", sa.Integer(), nullable=True),
        sa.Column("body_part", sa.String(length=80), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_day_events_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_day_events")),
    )
    op.create_index(op.f("ix_day_events_user_id"), "day_events", ["user_id"])
    op.create_index("ix_day_events_user_id_log_date", "day_events", ["user_id", "log_date"])


def downgrade() -> None:
    op.drop_table("day_events")
