"""Record the alcohol in a meal and widen the weekly review.

Revision ID: 20260823_07
Revises: 20260822_06
Create Date: 2026-08-23 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260823_07"
down_revision: str | Sequence[str] | None = "20260822_06"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Existing food carries no alcohol as far as anyone recorded, so zero is
    # the only honest backfill.
    for table in ("meals", "meal_items"):
        op.add_column(
            table,
            sa.Column(
                "alcohol_g",
                sa.Numeric(precision=8, scale=2),
                nullable=False,
                server_default="0",
            ),
        )

    op.add_column(
        "weekly_summaries",
        sa.Column("total_alcohol_g", sa.Numeric(precision=8, scale=2), nullable=True),
    )
    op.add_column("weekly_summaries", sa.Column("days_with_alcohol", sa.Integer(), nullable=True))
    op.add_column("weekly_summaries", sa.Column("weight_note", sa.Text(), nullable=True))
    op.add_column("weekly_summaries", sa.Column("alcohol_note", sa.Text(), nullable=True))
    op.add_column("weekly_summaries", sa.Column("improve_json", sa.Text(), nullable=True))


def downgrade() -> None:
    for column in (
        "improve_json",
        "alcohol_note",
        "weight_note",
        "days_with_alcohol",
        "total_alcohol_g",
    ):
        op.drop_column("weekly_summaries", column)

    op.drop_column("meal_items", "alcohol_g")
    op.drop_column("meals", "alcohol_g")
