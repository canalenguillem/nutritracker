from decimal import Decimal
from uuid import UUID

from sqlalchemy import ForeignKey, Index, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Recipe(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A dish made often enough to be worth working out once."""

    __tablename__ = "recipes"
    __table_args__ = (Index("uq_recipes_user_id_name_key", "user_id", "name_key", unique=True),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(180))
    #: The name folded for lookup: lower case and without accents.
    name_key: Mapped[str] = mapped_column(String(180))
    servings: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    #: What the finished dish weighs. Ingredients are weighed raw, and cooking
    #: adds or drives off water, so only this makes a portion in grams possible.
    cooked_weight_g: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text(), nullable=True)

    ingredients: Mapped[list["RecipeIngredient"]] = relationship(
        back_populates="recipe",
        cascade="all, delete-orphan",
        order_by="RecipeIngredient.position",
        lazy="selectin",
    )


class RecipeIngredient(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "recipe_ingredients"

    recipe_id: Mapped[UUID] = mapped_column(
        ForeignKey("recipes.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column()
    name: Mapped[str] = mapped_column(String(180))
    quantity: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    unit: Mapped[str] = mapped_column(String(32))
    kcal: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    protein_g: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    fat_g: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    carbohydrates_g: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    alcohol_g: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0"))

    recipe: Mapped[Recipe] = relationship(back_populates="ingredients")
