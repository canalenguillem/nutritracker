from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import CaloriesKind, ExerciseIntensity, ExerciseSource
from app.models.meal import DailyLog


class Exercise(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "exercises"
    __table_args__ = (
        Index("ix_exercises_user_id_performed_at", "user_id", "performed_at"),
        Index("uq_exercises_user_id_request_id", "user_id", "request_id", unique=True),
    )

    daily_log_id: Mapped[UUID] = mapped_column(
        ForeignKey("daily_logs.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    activity_name: Mapped[str] = mapped_column(String(120))
    duration_minutes: Mapped[int] = mapped_column()
    intensity: Mapped[ExerciseIntensity] = mapped_column(
        Enum(
            ExerciseIntensity, name="exercise_intensity", native_enum=False, create_constraint=True
        )
    )
    # Both are kept: a watch or a machine may disagree with the estimate, and
    # the person decides which number counts.
    estimated_calories: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    confirmed_calories: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    source: Mapped[ExerciseSource] = mapped_column(
        Enum(ExerciseSource, name="exercise_source", native_enum=False, create_constraint=True)
    )
    #: Whether confirmed_calories include the resting energy of those minutes.
    #: Watches show both figures, and subtracting resting from an active one
    #: would take it off twice.
    calories_kind: Mapped[CaloriesKind] = mapped_column(
        Enum(CaloriesKind, name="calories_kind", native_enum=False, create_constraint=True),
        default=CaloriesKind.TOTAL,
        server_default=CaloriesKind.TOTAL.name,
    )
    #: Steps the watch counted during the session. They are also in the day's
    #: total, and the session's calories already pay for them, so they are taken
    #: off the steps that measure daily living.
    steps: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    performed_at: Mapped[datetime] = mapped_column(DateTime())
    notes: Mapped[str | None] = mapped_column(Text(), nullable=True)
    #: The client's own key for the call that saved this; a retry carries the same one.
    request_id: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # What the watch recorded, kept apart from what counts. The watch is often
    # started late or stopped late, so duration_minutes and confirmed_calories
    # say what the session really was and these say what the watch saw.
    hr_avg: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    hr_max: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    #: Seconds in each heart-rate zone, named as Mi Fitness names them.
    zone_light_s: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    zone_intensive_s: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    zone_aerobic_s: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    zone_anaerobic_s: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    zone_vo2max_s: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    aerobic_te: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), nullable=True)
    anaerobic_te: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), nullable=True)
    training_load: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    recovery_hours: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    device_start: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    device_duration_s: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    device_kcal_active: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    device_kcal_total: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    distance_km: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    #: True when the duration or calories that count are not the watch's.
    adjusted: Mapped[bool | None] = mapped_column(nullable=True)
    adjust_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)

    daily_log: Mapped[DailyLog] = relationship()

    @property
    def minutes_with_resting(self) -> int:
        """The minutes whose resting energy the counted calories already contain."""
        if self.confirmed_calories is not None and self.calories_kind is CaloriesKind.ACTIVE:
            return 0
        return self.duration_minutes

    @property
    def counted_calories(self) -> Decimal:
        """What the balance should use: the person's number wins."""
        if self.confirmed_calories is not None:
            return self.confirmed_calories
        # Two places throughout, so the API never mixes "0" with "0.00".
        return self.estimated_calories or Decimal("0.00")
