from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import ScaleMode


class WeightEntry(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "weight_entries"
    __table_args__ = (Index("ix_weight_entries_user_id_measured_at", "user_id", "measured_at"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    measured_at: Mapped[datetime] = mapped_column(DateTime())
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    notes: Mapped[str | None] = mapped_column(Text(), nullable=True)

    # What a bioimpedance scale adds. They are estimates from a current through
    # the feet and swing with water, so they are kept but never used for sums.
    body_fat_pct: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    muscle_kg: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    water_pct: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    visceral_fat: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    bmr_kcal: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    source: Mapped[str | None] = mapped_column(String(60), nullable=True)

    # The rest of what Fitdays shows. Same caveat: estimates, kept for reading.
    bmi: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    fat_mass_kg: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    fat_free_mass_kg: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    muscle_pct: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    skeletal_muscle_pct: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    bone_mass_kg: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    protein_pct: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    protein_mass_kg: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    water_mass_kg: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    subcutaneous_fat_pct: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    body_age: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    recommended_weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    #: Fat and muscle from different modes cannot be compared with each other.
    scale_mode: Mapped[ScaleMode | None] = mapped_column(
        Enum(ScaleMode, name="scale_mode", native_enum=False, create_constraint=True),
        nullable=True,
    )
