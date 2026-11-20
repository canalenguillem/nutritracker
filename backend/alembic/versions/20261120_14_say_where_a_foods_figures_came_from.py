"""Say where a food's figures came from, and keep the packets read.

Revision ID: 20261120_14
Revises: 20261120_13
Create Date: 2026-11-20 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261120_14"
down_revision: str | Sequence[str] | None = "20261120_13"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "meal_items",
        sa.Column(
            "source",
            sa.Enum(
                "LABEL",
                "WEIGHED",
                "ESTIMATED",
                "RECIPE",
                name="food_source",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=True,
        ),
    )
    op.add_column("meal_items", sa.Column("brand", sa.String(length=120), nullable=True))
    op.add_column(
        "meal_items", sa.Column("kcal_per_100g", sa.Numeric(precision=7, scale=2), nullable=True)
    )

    op.create_table(
        "products",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("name_key", sa.String(length=180), nullable=False),
        sa.Column("brand", sa.String(length=120), nullable=True),
        sa.Column("brand_key", sa.String(length=120), nullable=False),
        sa.Column("unit", sa.String(length=8), nullable=False),
        sa.Column("kcal", sa.Numeric(precision=7, scale=2), nullable=False),
        sa.Column("protein_g", sa.Numeric(precision=7, scale=2), nullable=False),
        sa.Column("fat_g", sa.Numeric(precision=7, scale=2), nullable=False),
        sa.Column("carbohydrates_g", sa.Numeric(precision=7, scale=2), nullable=False),
        sa.Column("alcohol_g", sa.Numeric(precision=7, scale=2), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_products_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_products")),
    )
    op.create_index(op.f("ix_products_user_id"), "products", ["user_id"])
    op.create_index(
        "uq_products_user_id_name_key_brand_key",
        "products",
        ["user_id", "name_key", "brand_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_table("products")
    op.drop_column("meal_items", "kcal_per_100g")
    op.drop_column("meal_items", "brand")
    op.drop_constraint("ck_meal_items_food_source", "meal_items", type_="check")
    op.drop_column("meal_items", "source")
