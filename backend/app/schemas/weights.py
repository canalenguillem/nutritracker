from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.models.enums import ScaleMode

MIN_WEIGHT = Decimal("20")
MAX_WEIGHT = Decimal("500")


class WeightCreateRequest(BaseModel):
    weight_kg: Decimal = Field(gt=MIN_WEIGHT, le=MAX_WEIGHT, decimal_places=2)
    measured_at: datetime
    notes: str | None = Field(default=None, max_length=2000)


#: The Fitdays shares of the body, and its masses in kilos.
Share = Field(default=None, ge=1, le=90, decimal_places=1)
Kilos = Field(default=None, ge=Decimal("0.5"), le=250, decimal_places=2)


class WeightUpdateRequest(BaseModel):
    """A partial edit: only the fields sent change, the rest stay as they were."""

    weight_kg: Decimal | None = Field(default=None, gt=MIN_WEIGHT, le=MAX_WEIGHT, decimal_places=2)
    measured_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=2000)
    body_fat_pct: Decimal | None = Field(default=None, ge=3, le=75, decimal_places=1)
    muscle_kg: Decimal | None = Field(default=None, ge=10, le=200, decimal_places=2)
    water_pct: Decimal | None = Field(default=None, ge=20, le=80, decimal_places=1)
    visceral_fat: Decimal | None = Field(default=None, ge=1, le=60, decimal_places=1)
    bmr_kcal: int | None = Field(default=None, ge=500, le=5000)
    source: str | None = Field(default=None, max_length=60)
    bmi: Decimal | None = Field(default=None, ge=10, le=80, decimal_places=1)
    fat_mass_kg: Decimal | None = Kilos
    fat_free_mass_kg: Decimal | None = Kilos
    muscle_pct: Decimal | None = Share
    skeletal_muscle_pct: Decimal | None = Share
    bone_mass_kg: Decimal | None = Kilos
    protein_pct: Decimal | None = Share
    protein_mass_kg: Decimal | None = Kilos
    water_mass_kg: Decimal | None = Kilos
    subcutaneous_fat_pct: Decimal | None = Share
    body_age: int | None = Field(default=None, ge=10, le=100)
    recommended_weight_kg: Decimal | None = Kilos
    scale_mode: ScaleMode | None = None


class WeightEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    weight_kg: Decimal
    measured_at: datetime
    notes: str | None
    # What a bioimpedance scale adds, when it was recorded.
    body_fat_pct: Decimal | None = None
    muscle_kg: Decimal | None = None
    water_pct: Decimal | None = None
    visceral_fat: Decimal | None = None
    bmr_kcal: int | None = None
    source: str | None = None
    bmi: Decimal | None = None
    fat_mass_kg: Decimal | None = None
    fat_free_mass_kg: Decimal | None = None
    muscle_pct: Decimal | None = None
    skeletal_muscle_pct: Decimal | None = None
    bone_mass_kg: Decimal | None = None
    protein_pct: Decimal | None = None
    protein_mass_kg: Decimal | None = None
    water_mass_kg: Decimal | None = None
    subcutaneous_fat_pct: Decimal | None = None
    body_age: int | None = None
    recommended_weight_kg: Decimal | None = None
    scale_mode: ScaleMode | None = None

    @field_serializer("measured_at")
    def serialize_measured_at(self, measured_at: datetime) -> datetime:
        # Stored naive in UTC; say so, or the browser reads it as local time.
        return measured_at.replace(tzinfo=UTC)


class WeightPointResponse(BaseModel):
    measured_on: date
    weight_kg: Decimal
    trend_kg: Decimal


class TrendProjectionResponse(BaseModel):
    status: str
    kg_per_week: Decimal | None
    reaches_target_on: date | None
    days_to_target: int | None


class WeightHistoryResponse(BaseModel):
    points: list[WeightPointResponse]
    latest_weight_kg: Decimal | None
    latest_trend_kg: Decimal | None
    change_7_days_kg: Decimal | None
    change_30_days_kg: Decimal | None
    target_weight_kg: Decimal | None
    body_mass_index: Decimal | None
    projection: TrendProjectionResponse
