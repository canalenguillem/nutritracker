"""Connect an AI assistant over MCP and record the steps of a day.

Revision ID: 20261112_08
Revises: 20260823_07
Create Date: 2026-11-12 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261112_08"
down_revision: str | Sequence[str] | None = "20260823_07"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("daily_logs", sa.Column("steps", sa.Integer(), nullable=True))
    op.add_column(
        "daily_logs", sa.Column("distance_km", sa.Numeric(precision=6, scale=2), nullable=True)
    )
    op.add_column(
        "daily_logs", sa.Column("device_kcal", sa.Numeric(precision=8, scale=2), nullable=True)
    )

    op.create_table(
        "oauth_clients",
        sa.Column("client_id", sa.String(length=64), nullable=False),
        sa.Column("info", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("client_id", name=op.f("pk_oauth_clients")),
    )

    op.create_table(
        "oauth_grants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("client_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
        sa.Column("family", sa.String(length=32), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_oauth_grants_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_oauth_grants")),
    )
    op.create_index(op.f("ix_oauth_grants_token_hash"), "oauth_grants", ["token_hash"], unique=True)
    op.create_index(op.f("ix_oauth_grants_client_id"), "oauth_grants", ["client_id"])
    op.create_index(op.f("ix_oauth_grants_user_id"), "oauth_grants", ["user_id"])
    op.create_index(op.f("ix_oauth_grants_family"), "oauth_grants", ["family"])


def downgrade() -> None:
    op.drop_table("oauth_grants")
    op.drop_table("oauth_clients")
    op.drop_column("daily_logs", "device_kcal")
    op.drop_column("daily_logs", "distance_km")
    op.drop_column("daily_logs", "steps")
