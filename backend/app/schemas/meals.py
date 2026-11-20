from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_serializer

from app.models.enums import FoodSource, MealSource, MealStatus, MealType
from app.services.nutrition_check import kcal_from_macros, macros_disagree

MAX_AMOUNT = Decimal("999999.99")

Amount = Field(ge=Decimal("0"), le=MAX_AMOUNT, decimal_places=2)
# Almost nothing eaten carries alcohol, so leaving it out means none.
OptionalAmount = Field(default=Decimal("0"), ge=Decimal("0"), le=MAX_AMOUNT, decimal_places=2)


class MealItemRequest(BaseModel):
    name: str = Field(min_length=1, max_length=180)
    quantity: Decimal = Field(gt=Decimal("0"), le=MAX_AMOUNT, decimal_places=2)
    unit: str = Field(min_length=1, max_length=32)
    kcal: Decimal = Amount
    protein_g: Decimal = Amount
    fat_g: Decimal = Amount
    carbohydrates_g: Decimal = Amount
    #: Grams of pure alcohol, which is where a drink's energy comes from.
    alcohol_g: Decimal = OptionalAmount
    #: Where the figures came from. Left out, an edit keeps what the food had.
    source: FoodSource | None = None
    brand: str | None = Field(default=None, max_length=120)
    kcal_per_100g: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=Decimal("900"), decimal_places=2
    )


class MealCreateRequest(BaseModel):
    meal_type: MealType
    eaten_at: datetime
    items: list[MealItemRequest] = Field(min_length=1, max_length=40)
    notes: str | None = Field(default=None, max_length=2000)


class MealUpdateRequest(BaseModel):
    meal_type: MealType | None = None
    eaten_at: datetime | None = None
    items: list[MealItemRequest] | None = Field(default=None, min_length=1, max_length=40)
    notes: str | None = Field(default=None, max_length=2000)


class MealItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    quantity: Decimal
    unit: str
    kcal: Decimal
    protein_g: Decimal
    fat_g: Decimal
    carbohydrates_g: Decimal
    alcohol_g: Decimal
    user_confirmed: bool
    source: FoodSource | None = None
    brand: str | None = None
    kcal_per_100g: Decimal | None = None

    @computed_field
    def kcal_from_macros(self) -> Decimal:
        return kcal_from_macros(self.protein_g, self.fat_g, self.carbohydrates_g, self.alcohol_g)

    @computed_field
    def macros_disagree(self) -> bool:
        return macros_disagree(
            self.kcal, self.protein_g, self.fat_g, self.carbohydrates_g, self.alcohol_g
        )


class MealResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    meal_type: MealType
    eaten_at: datetime
    source: MealSource
    status: MealStatus
    notes: str | None
    total_kcal: Decimal
    protein_g: Decimal
    fat_g: Decimal
    carbohydrates_g: Decimal
    alcohol_g: Decimal
    items: list[MealItemResponse]

    @field_serializer("eaten_at")
    def serialize_eaten_at(self, eaten_at: datetime) -> datetime:
        # Stored naive in UTC; say so, or the browser reads it as local time.
        return eaten_at.replace(tzinfo=UTC)


class DailySummaryResponse(BaseModel):
    log_date: date
    meal_count: int
    total_kcal: Decimal
    protein_g: Decimal
    fat_g: Decimal
    carbohydrates_g: Decimal
    alcohol_g: Decimal
    exercise_kcal: Decimal
    exercise_count: int
    # Food minus exercise. On its own this is not a deficit, which is why the
    # balance below is reported separately.
    net_kcal: Decimal
    fasting_hours: Decimal | None
    fasting_started_at: datetime | None
    fasting_ended_at: datetime | None
    fasting_ongoing: bool
    balance_status: str
    resting_kcal: Decimal | None
    living_kcal: Decimal | None
    exercise_above_resting_kcal: Decimal | None
    total_expenditure_kcal: Decimal | None
    balance_kcal: Decimal | None
    daily_target_kcal: Decimal | None
    remaining_kcal: Decimal | None
    #: "steps" when daily living was measured from a step count, "profile" otherwise.
    living_source: str
    #: What the watch counted for the whole day, workouts included.
    steps: int | None
    steps_in_training: int = 0
    #: The steps daily living is measured from: the day's less the workouts'.
    steps_for_daily_living: int | None = None
    steps_warning: str | None = None
    distance_km: Decimal | None
    #: The device's own calorie figure, for reference; the balance never adds it.
    device_kcal: Decimal | None
    #: False while the day is still running, so a part-eaten day is not
    #: presented as a finished one.
    is_complete: bool

    @field_serializer("fasting_started_at", "fasting_ended_at")
    def serialize_fasting_instant(self, moment: datetime | None) -> datetime | None:
        return None if moment is None else moment.replace(tzinfo=UTC)
