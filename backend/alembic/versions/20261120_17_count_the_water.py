"""Count the water drunk.

Revision ID: 20261120_17
Revises: 20261120_16
Create Date: 2026-11-20 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261120_17"
down_revision: str | Sequence[str] | None = "20261120_16"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "water_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("drunk_at", sa.DateTime(), nullable=False),
        sa.Column("ml", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_water_entries_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_water_entries")),
    )
    op.create_index(op.f("ix_water_entries_user_id"), "water_entries", ["user_id"])
    op.create_index("ix_water_entries_user_id_drunk_at", "water_entries", ["user_id", "drunk_at"])


def downgrade() -> None:
    op.drop_table("water_entries")
