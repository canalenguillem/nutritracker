from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.models.enums import CaloriesKind, ExerciseIntensity, ExerciseSource

MAX_CALORIES = Decimal("99999.99")
MAX_DURATION_MINUTES = 24 * 60


class ExerciseCreateRequest(BaseModel):
    activity_name: str = Field(min_length=1, max_length=120)
    duration_minutes: int = Field(gt=0, le=MAX_DURATION_MINUTES)
    intensity: ExerciseIntensity
    performed_at: datetime
    confirmed_calories: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=MAX_CALORIES, decimal_places=2
    )
    notes: str | None = Field(default=None, max_length=2000)
    weight_kg: Decimal | None = Field(
        default=None, gt=Decimal("0"), le=Decimal("500"), decimal_places=2
    )


Seconds = Field(default=None, ge=0, le=86_400)
HeartRate = Field(default=None, ge=30, le=230)
TrainingEffect = Field(default=None, ge=Decimal("0"), le=Decimal("5"), decimal_places=1)
DeviceKcal = Field(default=None, ge=0, le=10_000)


class ExerciseUpdateRequest(BaseModel):
    """Only the fields sent change; anything the form does not show stays as it was."""

    activity_name: str | None = Field(default=None, min_length=1, max_length=120)
    duration_minutes: int | None = Field(default=None, gt=0, le=MAX_DURATION_MINUTES)
    intensity: ExerciseIntensity | None = None
    performed_at: datetime | None = None
    confirmed_calories: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=MAX_CALORIES, decimal_places=2
    )
    notes: str | None = Field(default=None, max_length=2000)

    # What the watch recorded, which the connector usually fills in.
    calories_kind: CaloriesKind | None = None
    steps: int | None = Field(default=None, ge=0, le=200_000)
    hr_avg: int | None = HeartRate
    hr_max: int | None = HeartRate
    zone_light_s: int | None = Seconds
    zone_intensive_s: int | None = Seconds
    zone_aerobic_s: int | None = Seconds
    zone_anaerobic_s: int | None = Seconds
    zone_vo2max_s: int | None = Seconds
    aerobic_te: Decimal | None = TrainingEffect
    anaerobic_te: Decimal | None = TrainingEffect
    training_load: int | None = Field(default=None, ge=0, le=1_000)
    recovery_hours: int | None = Field(default=None, ge=0, le=200)
    device_start: datetime | None = None
    device_duration_s: int | None = Seconds
    device_kcal_active: int | None = DeviceKcal
    device_kcal_total: int | None = DeviceKcal
    adjusted: bool | None = None
    adjust_reason: str | None = Field(default=None, max_length=200)


#: Fields the web writes straight onto the exercise, each only when it was sent.
WATCH_FIELDS = (
    "steps",
    "hr_avg",
    "hr_max",
    "zone_light_s",
    "zone_intensive_s",
    "zone_aerobic_s",
    "zone_anaerobic_s",
    "zone_vo2max_s",
    "aerobic_te",
    "anaerobic_te",
    "training_load",
    "recovery_hours",
    "device_start",
    "device_duration_s",
    "device_kcal_active",
    "device_kcal_total",
    "adjusted",
    "adjust_reason",
)


class ExerciseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    activity_name: str
    duration_minutes: int
    intensity: ExerciseIntensity
    source: ExerciseSource
    performed_at: datetime
    estimated_calories: Decimal | None
    confirmed_calories: Decimal | None
    counted_calories: Decimal
    notes: str | None
    calories_kind: CaloriesKind
    steps: int | None = None
    hr_avg: int | None = None
    hr_max: int | None = None
    zone_light_s: int | None = None
    zone_intensive_s: int | None = None
    zone_aerobic_s: int | None = None
    zone_anaerobic_s: int | None = None
    zone_vo2max_s: int | None = None
    aerobic_te: Decimal | None = None
    anaerobic_te: Decimal | None = None
    training_load: int | None = None
    recovery_hours: int | None = None
    device_start: datetime | None = None
    device_duration_s: int | None = None
    device_kcal_active: int | None = None
    device_kcal_total: int | None = None
    distance_km: Decimal | None = None
    adjusted: bool | None = None
    adjust_reason: str | None = None

    @field_serializer("performed_at")
    def serialize_performed_at(self, performed_at: datetime) -> datetime:
        # Stored naive in UTC; say so, or the browser reads it as local time.
        return performed_at.replace(tzinfo=UTC)

    @field_serializer("device_start")
    def serialize_device_start(self, device_start: datetime | None) -> datetime | None:
        return device_start.replace(tzinfo=UTC) if device_start is not None else None
