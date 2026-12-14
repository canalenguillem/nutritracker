"""Remember which request saved a meal or a workout, so a retry is told apart.

Revision ID: 20261214_20
Revises: 20261129_19
Create Date: 2026-12-14 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261214_20"
down_revision: str | Sequence[str] | None = "20261129_19"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("meals", "exercises")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(table, sa.Column("request_id", sa.String(length=100), nullable=True))
        # Rows without a request_id are all NULL, which a unique index lets repeat.
        op.create_index(
            f"uq_{table}_user_id_request_id", table, ["user_id", "request_id"], unique=True
        )


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.drop_index(f"uq_{table}_user_id_request_id", table_name=table)
        op.drop_column(table, "request_id")
