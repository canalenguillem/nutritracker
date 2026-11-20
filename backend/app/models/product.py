from decimal import Decimal
from uuid import UUID

from sqlalchemy import ForeignKey, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Product(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A packet read once, so its label does not have to be read again.

    Filled in by itself whenever a food comes from a label; the figures are
    per 100 g (or ml), which is how labels give them.
    """

    __tablename__ = "products"
    __table_args__ = (
        Index(
            "uq_products_user_id_name_key_brand_key",
            "user_id",
            "name_key",
            "brand_key",
            unique=True,
        ),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(180))
    #: Folded for lookup, like a recipe's name: lower case and without accents.
    name_key: Mapped[str] = mapped_column(String(180))
    brand: Mapped[str | None] = mapped_column(String(120), nullable=True)
    #: Empty string rather than null, so the unique index treats «no brand» as one value.
    brand_key: Mapped[str] = mapped_column(String(120), default="")
    unit: Mapped[str] = mapped_column(String(8), default="g")
    kcal: Mapped[Decimal] = mapped_column(Numeric(7, 2))
    protein_g: Mapped[Decimal] = mapped_column(Numeric(7, 2))
    fat_g: Mapped[Decimal] = mapped_column(Numeric(7, 2))
    carbohydrates_g: Mapped[Decimal] = mapped_column(Numeric(7, 2))
    alcohol_g: Mapped[Decimal] = mapped_column(Numeric(7, 2), default=Decimal("0"))
