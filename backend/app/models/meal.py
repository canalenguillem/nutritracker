from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Date, DateTime, Enum, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import FoodSource, MealSource, MealStatus, MealType


class DailyLog(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "daily_logs"
    __table_args__ = (Index("uq_daily_logs_user_id_log_date", "user_id", "log_date", unique=True),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    log_date: Mapped[date] = mapped_column(Date())
    notes: Mapped[str | None] = mapped_column(Text(), nullable=True)
    #: What a phone or watch counted for the whole day. With steps, daily living
    #: is measured instead of taken from the profile's activity level.
    steps: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    distance_km: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    #: The device's own calorie figure, kept for reference and never added up.
    device_kcal: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    #: Whether everything eaten that day was recorded, as the person said it.
    #: Nothing here means it is judged from the meals; see services.day_status.
    complete: Mapped[bool | None] = mapped_column(nullable=True)
    status_note: Mapped[str | None] = mapped_column(String(500), nullable=True)

    meals: Mapped[list["Meal"]] = relationship(
        back_populates="daily_log", cascade="all, delete-orphan"
    )


class Meal(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "meals"
    __table_args__ = (
        Index("ix_meals_user_id_eaten_at", "user_id", "eaten_at"),
        Index("uq_meals_user_id_request_id", "user_id", "request_id", unique=True),
    )

    daily_log_id: Mapped[UUID] = mapped_column(
        ForeignKey("daily_logs.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    meal_type: Mapped[MealType] = mapped_column(
        Enum(MealType, name="meal_type", native_enum=False, create_constraint=True)
    )
    eaten_at: Mapped[datetime] = mapped_column(DateTime())
    source: Mapped[MealSource] = mapped_column(
        Enum(MealSource, name="meal_source", native_enum=False, create_constraint=True)
    )
    notes: Mapped[str | None] = mapped_column(Text(), nullable=True)
    total_kcal: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0"))
    protein_g: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0"))
    fat_g: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0"))
    carbohydrates_g: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0"))
    #: Pure alcohol, which carries 7 kcal a gram and no macronutrient at all.
    alcohol_g: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0"))
    status: Mapped[MealStatus] = mapped_column(
        Enum(MealStatus, name="meal_status", native_enum=False, create_constraint=True)
    )
    #: The client's own key for the call that saved this; a retry carries the same one.
    request_id: Mapped[str | None] = mapped_column(String(100), nullable=True)

    daily_log: Mapped[DailyLog] = relationship(back_populates="meals")
    items: Mapped[list["MealItem"]] = relationship(
        back_populates="meal",
        cascade="all, delete-orphan",
        order_by="MealItem.created_at",
        lazy="selectin",
    )


class MealItem(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "meal_items"

    meal_id: Mapped[UUID] = mapped_column(ForeignKey("meals.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(180))
    quantity: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    unit: Mapped[str] = mapped_column(String(32))
    kcal: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    protein_g: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    fat_g: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    carbohydrates_g: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    alcohol_g: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0"))
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    assumptions_json: Mapped[str | None] = mapped_column(Text(), nullable=True)
    user_confirmed: Mapped[bool] = mapped_column(default=False)
    #: Where the figures came from; empty on foods logged before it was asked.
    source: Mapped[FoodSource | None] = mapped_column(
        Enum(FoodSource, name="food_source", native_enum=False, create_constraint=True),
        nullable=True,
    )
    brand: Mapped[str | None] = mapped_column(String(120), nullable=True)
    kcal_per_100g: Mapped[Decimal | None] = mapped_column(Numeric(7, 2), nullable=True)

    meal: Mapped[Meal] = relationship(back_populates="items")
