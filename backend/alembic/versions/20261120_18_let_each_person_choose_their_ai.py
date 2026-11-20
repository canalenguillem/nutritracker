"""Let each person choose their AI provider, with keys of their own.

Revision ID: 20261120_18
Revises: 20261120_17
Create Date: 2026-11-20 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261120_18"
down_revision: str | Sequence[str] | None = "20261120_17"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_ai_settings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("default_provider", sa.String(length=16), nullable=True),
        sa.Column("openai_key", sa.Text(), nullable=True),
        sa.Column("anthropic_key", sa.Text(), nullable=True),
        sa.Column("xai_key", sa.Text(), nullable=True),
        sa.Column("openai_model", sa.String(length=80), nullable=True),
        sa.Column("anthropic_model", sa.String(length=80), nullable=True),
        sa.Column("xai_model", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_ai_settings_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_ai_settings")),
    )
    op.create_index(
        op.f("ix_user_ai_settings_user_id"), "user_ai_settings", ["user_id"], unique=True
    )


def downgrade() -> None:
    op.drop_table("user_ai_settings")
