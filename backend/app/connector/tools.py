"""What the MCP connector does, apart from the protocol.

The assistant reads the photo and estimates the food; this module only files
what it hands over, on the person's own clock, and reports the day back.
Keeping it free of MCP types lets it be tested like any other service.
"""

from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from functools import wraps
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.day_summary import summarise_day
from app.core.config import Settings
from app.models.base import utc_now
from app.models.enums import (
    CaloriesKind,
    EventType,
    ExerciseIntensity,
    ExerciseSource,
    FoodSource,
    MealSource,
    MealType,
    ScaleMode,
    SleepQuality,
    UserStatus,
)
from app.models.event import DayEvent
from app.models.exercise import Exercise
from app.models.meal import Meal, MealItem
from app.models.recipe import Recipe
from app.models.user import User
from app.models.water import WaterEntry
from app.models.weight import WeightEntry
from app.repositories.daily_logs import SQLAlchemyDailyLogRepository
from app.repositories.exercises import SQLAlchemyExerciseRepository
from app.repositories.meals import SQLAlchemyMealRepository
from app.repositories.products import SQLAlchemyProductRepository
from app.repositories.recipes import SQLAlchemyRecipeRepository
from app.repositories.sleep import SQLAlchemySleepRepository
from app.repositories.user_profiles import SQLAlchemyUserProfileRepository
from app.repositories.weights import SQLAlchemyWeightRepository
from app.schemas.meals import DailySummaryResponse
from app.services.ai_settings import AiSettingsService
from app.services.daily_activity import DailyActivityService, DayActivity
from app.services.daily_logs import local_log_date, naive_utc
from app.services.day_status import DayStatus, DayStatusService
from app.services.events import EventNotFoundError, EventService
from app.services.exercises import (
    ExerciseChanges,
    ExerciseDetails,
    ExerciseNotFoundError,
    ExerciseService,
    NewExercise,
)
from app.services.exercises import details_of as exercise_details_of
from app.services.meal_slots import meal_type_at
from app.services.meals import MealChanges, MealNotFoundError, MealService, NewMeal, NewMealItem
from app.services.met_cache import RedisMetCache
from app.services.met_lookup import AiMetLookup
from app.services.nutrition_check import kcal_from_macros, macros_disagree
from app.services.products import ProductService
from app.services.profiles import ProfileService
from app.services.recipes import (
    NewRecipe,
    Nutrients,
    PortionError,
    RecipeNotFoundError,
    RecipeService,
    per_hundred_grams,
    portion_of,
    totals_of,
)
from app.services.sleep import (
    ImpossibleNightError,
    NewSleepEntry,
    SleepDetails,
    SleepService,
    SleptNight,
    details_of,
    hours_of,
)
from app.services.water import WaterEntryNotFoundError, WaterService
from app.services.weights import (
    BodyComposition,
    NewWeightEntry,
    WeightService,
    composition_of,
)

# A photo sent a little after the plate was finished is normal; one dated well
# into the future is a mistake, most likely a time read on the wrong day.
FUTURE_TOLERANCE = timedelta(minutes=15)
#: How far ahead a meal can be planned.
MAX_PLANNED_AHEAD = timedelta(days=7)
MAX_STEPS = 200_000
MIN_WEIGHT_KG, MAX_WEIGHT_KG = Decimal("25"), Decimal("350")
MAX_RANGE_DAYS = 31
MAX_BATCH_MEALS = 62
#: Two servings of the same dish this close together are the same one recorded twice.
SAME_SERVING_WINDOW = timedelta(minutes=30)
#: Without a request_id, only a save repeated within seconds, for the same food at
#: the same time, is taken for a retry. Eating the same plate again is ordinary,
#: so anything slower than that is a second one.
RETRY_WINDOW = timedelta(seconds=30)
SAME_REQUEST_NOTE = (
    "NO se ha guardado nada nuevo: ya había un registro con este request_id (es el que va en "
    "saved). Si es otro distinto, repite la llamada con un request_id nuevo."
)
SAME_CONTENT_NOTE = (
    "NO se ha guardado nada nuevo: hace unos segundos se guardó uno igual a la misma hora (es "
    "el que va en saved) y parece un reintento. Si de verdad es otro, repite la llamada con "
    "allow_duplicate=true."
)

MEAL_LABELS = {
    MealType.BREAKFAST: "desayuno",
    MealType.LUNCH: "comida",
    MealType.DINNER: "cena",
    MealType.SNACK: "tentempié",
}


class ToolInputError(Exception):
    """Something the assistant sent that cannot be filed; the message says why."""


class _Discarded(StrEnum):
    """Why a save was taken for a repeat of an earlier one."""

    SAME_REQUEST = "same_request_id"
    SAME_CONTENT = "same_content_seconds_ago"


def _again_if_beaten[**P, T](
    save: Callable[P, Awaitable[T]],
) -> Callable[P, Coroutine[Any, Any, T]]:
    """Run a save once more if another request wrote the same key first.

    Two copies of a call can arrive together and both find nothing saved. The
    unique index stops the second, which then starts over in a new transaction,
    where it sees what the first one saved.
    """

    @wraps(save)
    async def run(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return await save(*args, **kwargs)
        except IntegrityError:
            return await save(*args, **kwargs)

    return run


@dataclass(frozen=True)
class FoodItem:
    name: str
    quantity: Decimal
    unit: str
    kcal: Decimal
    protein_g: Decimal
    fat_g: Decimal
    carbohydrates_g: Decimal
    alcohol_g: Decimal = Decimal("0")
    source: FoodSource | None = None
    brand: str | None = None
    kcal_per_100g: Decimal | None = None


@dataclass(frozen=True)
class _Services:
    meals: MealService
    exercises: ExerciseService
    activity: DailyActivityService
    profiles: ProfileService
    sleep: SleepService
    recipes: RecipeService
    status: DayStatusService
    weights: WeightService
    products: ProductService
    events: EventService
    water: WaterService


@dataclass(frozen=True)
class _DayParts:
    summary: DailySummaryResponse
    meals: list[Meal]
    exercises: list[Exercise]
    night: SleptNight | None
    status: DayStatus
    #: Judged on this tool's clock, so a test's fixed "now" holds everywhere.
    over: bool
    #: The scale that morning, if the person weighed in.
    weigh_in: WeightEntry | None = None
    events: list[DayEvent] = field(default_factory=list)
    water: list[WaterEntry] = field(default_factory=list)


def _zone(user: User) -> ZoneInfo:
    try:
        return ZoneInfo(user.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _number(value: Decimal | None, places: str = "1") -> float | int | None:
    if value is None:
        return None
    rounded = value.quantize(Decimal(places), rounding=ROUND_HALF_UP)
    return int(rounded) if places == "1" else float(rounded)


def _two(value: float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def resolve_moment(
    text: str | None, zone: ZoneInfo, now: datetime, *, planned: bool = False
) -> datetime:
    """When something happened, as an aware time on the person's clock.

    A bare "HH:MM" is always today. A time still to come is refused unless the
    meal is planned: moving it to yesterday without a word, as this once did,
    filed a lunch announced in the morning under the day before.
    """
    local_now = now.astimezone(zone)
    if text is None or not text.strip():
        return local_now

    cleaned = text.strip()
    try:
        if len(cleaned) <= 5 and ":" in cleaned:
            clock = time.fromisoformat(cleaned.zfill(5))
            moment = datetime.combine(local_now.date(), clock, tzinfo=zone)
        else:
            parsed = datetime.fromisoformat(cleaned)
            moment = parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=zone)
    except ValueError as error:
        raise ToolInputError(
            f"No entiendo la hora «{text}». Usa «HH:MM» o «AAAA-MM-DDTHH:MM»."
        ) from error

    _check_not_ahead(moment, local_now, text, planned=planned)
    return moment.astimezone(zone)


def _check_not_ahead(moment: datetime, local_now: datetime, text: str, *, planned: bool) -> None:
    if moment <= local_now + FUTURE_TOLERANCE:
        return
    if not planned:
        raise ToolInputError(
            f"Las {text.strip()} todavía no han llegado: pasa la hora real o deja when vacío "
            "si es ahora. Si fue otro día, usa «AAAA-MM-DDTHH:MM»; si es una comida "
            "planificada, pasa planned=true."
        )
    if moment > local_now + MAX_PLANNED_AHEAD:
        raise ToolInputError("Solo se planifica hasta una semana vista.")


def resolve_bedtime(text: str, zone: ZoneInfo, woke_up: datetime) -> datetime:
    """When the night began: a bare "HH:MM" is the last time the clock showed it before waking."""
    cleaned = text.strip()
    if len(cleaned) <= 5 and ":" in cleaned:
        try:
            clock = time.fromisoformat(cleaned.zfill(5))
        except ValueError as error:
            raise ToolInputError(f"No entiendo la hora «{text}». Usa «HH:MM».") from error
        moment = datetime.combine(woke_up.date(), clock, tzinfo=zone)
        return moment if moment < woke_up else moment - timedelta(days=1)

    return resolve_moment(cleaned, zone, woke_up)


def resolve_day(text: str | None, zone: ZoneInfo, now: datetime, *, planned: bool = False) -> date:
    today = now.astimezone(zone).date()
    if text is None or not text.strip():
        return today

    cleaned = text.strip().lower()
    if cleaned in {"hoy", "today"}:
        return today
    if cleaned in {"ayer", "yesterday"}:
        return today - timedelta(days=1)
    try:
        day = date.fromisoformat(cleaned)
    except ValueError as error:
        raise ToolInputError(f"No entiendo el día «{text}». Usa «AAAA-MM-DD».") from error
    if day > today and not (planned and day <= today + MAX_PLANNED_AHEAD):
        raise ToolInputError(f"{day.isoformat()} todavía no ha llegado.")
    return day


def parse_clock(text: str) -> time:
    cleaned = text.strip()
    try:
        if len(cleaned) > 5 or ":" not in cleaned:
            raise ValueError(cleaned)
        return time.fromisoformat(cleaned.zfill(5))
    except ValueError as error:
        raise ToolInputError(f"No entiendo la hora «{text}». Usa «HH:MM».") from error


def resolve_week(text: str, zone: ZoneInfo, now: datetime) -> tuple[date, date]:
    """Monday to Sunday: «esta», «pasada» or any day in it. This week ends today."""
    today = now.astimezone(zone).date()
    cleaned = text.strip().lower()
    if cleaned in {"esta", "this", "actual"}:
        anchor = today
    elif cleaned in {"pasada", "last", "anterior"}:
        anchor = today - timedelta(days=7)
    else:
        anchor = resolve_day(cleaned, zone, now)
    monday = anchor - timedelta(days=anchor.weekday())
    return monday, min(monday + timedelta(days=6), today)


class NutritionTools:
    def __init__(
        self,
        settings: Settings,
        session_factory: Callable[[], async_sessionmaker[AsyncSession]],
        redis_client: Redis | None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._redis = redis_client

    # ------------------------------------------------------------------ tools
    @_again_if_beaten
    async def log_meal(
        self,
        user_id: UUID,
        items: list[FoodItem],
        when: str | None = None,
        meal_type: MealType | None = None,
        notes: str | None = None,
        planned: bool = False,
        request_id: str | None = None,
        allow_duplicate: bool = False,
    ) -> dict[str, Any]:
        if not items:
            raise ToolInputError("Una comida necesita al menos un alimento.")
        _check_macros(items)

        async with self._session() as session:
            user = await self._user(session, user_id)
            zone = _zone(user)
            moment = resolve_moment(when, zone, self._now(), planned=planned)
            chosen_type = meal_type or meal_type_at(moment.time())

            meal, discarded = await self._save_meal(
                session,
                user,
                NewMeal(
                    meal_type=chosen_type,
                    eaten_at=moment,
                    items=[_to_new_item(item) for item in items],
                    notes=notes,
                    source=MealSource.PHOTO_AI,
                    request_id=_request_key(request_id),
                ),
                allow_duplicate=allow_duplicate,
            )
            day = await self._day(session, user, local_log_date(meal.eaten_at, user.timezone))

        return _with_retry_note(
            {
                "saved": _meal_view(meal, zone),
                "type_chosen_by": "you" if meal_type is not None else "time of day",
                "day": day,
            },
            discarded,
        )

    @_again_if_beaten
    async def log_exercise(
        self,
        user_id: UUID,
        activity: str,
        duration_minutes: int,
        intensity: ExerciseIntensity,
        calories: float | None = None,
        when: str | None = None,
        notes: str | None = None,
        from_device: bool = False,
        calories_kind: CaloriesKind | None = None,
        steps: int | None = None,
        details: ExerciseDetails | None = None,
        device_start: str | None = None,
        request_id: str | None = None,
        allow_duplicate: bool = False,
    ) -> dict[str, Any]:
        if duration_minutes <= 0:
            raise ToolInputError("La duración tiene que ser de al menos un minuto.")
        if steps is not None and not 0 <= steps <= MAX_STEPS:
            raise ToolInputError(f"{steps} pasos no parece una cifra real.")
        measured = details or ExerciseDetails()
        _check_workout(measured, duration_minutes)
        calories, calories_kind = _counted_calories(calories, calories_kind, measured)

        async with self._session() as session:
            user = await self._user(session, user_id)
            zone = _zone(user)
            moment = resolve_moment(when, zone, self._now())
            if device_start:
                measured = replace(
                    measured, device_start=self._moment_on(device_start, zone, moment.date())
                )

            services = self._services(session)
            calories_given = _two(calories) if calories is not None else None
            exercise, discarded = await self._save_exercise(
                services.exercises,
                user,
                NewExercise(
                    activity_name=activity,
                    duration_minutes=duration_minutes,
                    intensity=intensity,
                    performed_at=moment,
                    confirmed_calories=calories_given,
                    notes=notes,
                    source=ExerciseSource.DEVICE if from_device else ExerciseSource.MANUAL,
                    calories_kind=calories_kind,
                    steps=steps,
                    details=measured,
                    request_id=_request_key(request_id),
                ),
                allow_duplicate=allow_duplicate,
            )
            day = await self._day(
                session, user, local_log_date(exercise.performed_at, user.timezone)
            )

        return _with_retry_note({"saved": _exercise_view(exercise, zone), "day": day}, discarded)

    async def update_exercise(
        self,
        user_id: UUID,
        exercise_id: str,
        activity: str | None = None,
        duration_minutes: int | None = None,
        intensity: ExerciseIntensity | None = None,
        calories: float | None = None,
        calories_kind: CaloriesKind | None = None,
        when: str | None = None,
        notes: str | None = None,
        steps: int | None = None,
        details: ExerciseDetails | None = None,
        device_start: str | None = None,
    ) -> dict[str, Any]:
        """Change a workout in place: same id, only what was passed changes.

        notes=None keeps the note and an empty one deletes it.
        """
        if duration_minutes is not None and duration_minutes <= 0:
            raise ToolInputError("La duración tiene que ser de al menos un minuto.")
        if steps is not None and not 0 <= steps <= MAX_STEPS:
            raise ToolInputError(f"{steps} pasos no parece una cifra real.")
        check_range(calories, 0, 10_000, "calories")

        async with self._session() as session:
            user = await self._user(session, user_id)
            zone = _zone(user)
            exercises = self._services(session).exercises
            try:
                exercise = await exercises.get_exercise(user, _uuid(exercise_id))
            except ExerciseNotFoundError as error:
                raise ToolInputError(
                    f"No hay ningún ejercicio {exercise_id} (mira get_day)."
                ) from error
            old_date = local_log_date(exercise.performed_at, user.timezone)

            # Check the workout as it would end up, not only the fields sent.
            merged = replace(
                exercise_details_of(exercise), **(details or ExerciseDetails()).given()
            )
            _check_workout(merged, duration_minutes or exercise.duration_minutes)
            changes: dict[str, Any] = dict((details or ExerciseDetails()).given())
            if device_start:
                changes["device_start"] = naive_utc(self._moment_on(device_start, zone, old_date))

            moment = self._moment_on(when, zone, old_date) if when and when.strip() else None
            await exercises.update_exercise(
                user,
                exercise.id,
                ExerciseChanges(
                    activity_name=activity.strip() if activity else None,
                    duration_minutes=duration_minutes,
                    intensity=intensity,
                    performed_at=moment,
                    confirmed_calories=_two(calories) if calories is not None else None,
                    confirmed_calories_provided=calories is not None,
                    notes=notes,
                    notes_provided=notes is not None,
                ),
            )
            if calories_kind is not None:
                exercise.calories_kind = calories_kind
            if steps is not None:
                exercise.steps = steps
            for name, value in changes.items():
                setattr(exercise, name, value)
            await session.flush()

            new_date = local_log_date(exercise.performed_at, user.timezone)
            result: dict[str, Any] = {
                "saved": _exercise_view(exercise, zone),
                "day": await self._day(session, user, new_date),
            }
            if new_date != old_date:
                result["previous_day"] = await self._day(session, user, old_date)
        return result

    async def log_daily_activity(
        self,
        user_id: UUID,
        steps: int,
        day: str | None = None,
        distance_km: float | None = None,
        device_kcal: float | None = None,
    ) -> dict[str, Any]:
        if not 0 <= steps <= MAX_STEPS:
            raise ToolInputError(f"{steps} pasos no parece una cifra real.")

        async with self._session() as session:
            user = await self._user(session, user_id)
            log_date = resolve_day(day, _zone(user), self._now())
            await self._services(session).activity.record(
                user,
                log_date,
                DayActivity(
                    steps=steps,
                    distance_km=_two(distance_km) if distance_km is not None else None,
                    device_kcal=_two(device_kcal) if device_kcal is not None else None,
                ),
            )
            await session.flush()
            summary = await self._day(session, user, log_date)

        return {"day": summary}

    async def log_sleep(
        self,
        user_id: UUID,
        fell_asleep: str,
        woke_up: str,
        quality: SleepQuality | None = None,
        notes: str | None = None,
        details: SleepDetails | None = None,
    ) -> dict[str, Any]:
        """Record a night, replacing whatever was recorded for the night ending that day.

        A watch reports one night per morning, so a second reading of the same
        morning is a correction, not a second night.
        """
        async with self._session() as session:
            user = await self._user(session, user_id)
            zone = _zone(user)
            ended = resolve_moment(woke_up, zone, self._now())
            started = resolve_bedtime(fell_asleep, zone, ended)
            measured = details or SleepDetails()
            _check_sleep(measured, int((ended - started).total_seconds() // 60))
            sleep = self._services(session).sleep

            wake_day = ended.date()
            previous = await sleep.night_of(user, wake_day)
            if previous is not None:
                await sleep.delete_entry(user, previous.entry.id)
                await session.flush()
            try:
                entry = await sleep.record(
                    user,
                    NewSleepEntry(
                        started_at=started,
                        ended_at=ended,
                        quality=quality,
                        notes=notes,
                        details=measured,
                    ),
                )
            except ImpossibleNightError as error:
                raise ToolInputError(
                    "Esa noche no cuadra: tiene que terminar después de empezar y durar menos de "
                    "un día."
                ) from error
            await session.flush()
            day = await self._day(session, user, wake_day)

        return {
            "saved": _night_view(SleptNight(entry=entry, hours=hours_of(entry)), zone),
            "replaced_previous": previous is not None,
            "day": day,
        }

    async def log_event(
        self,
        user_id: UUID,
        event_type: EventType,
        when: str | None = None,
        notes: str | None = None,
        severity: int | None = None,
        body_part: str | None = None,
        day: str | None = None,
    ) -> dict[str, Any]:
        """Keep an incident on the day it happened.

        With a time, the day comes from it; with only a day, the time is left
        empty rather than made up.
        """
        check_range(severity, 1, 5, "severity")

        async with self._session() as session:
            user = await self._user(session, user_id)
            zone = _zone(user)
            now = self._now()
            if day is not None and day.strip():
                log_date = resolve_day(day, zone, now)
                moment = self._moment_on(when, zone, log_date) if when and when.strip() else None
            elif when is not None and when.strip():
                moment = resolve_moment(when, zone, now)
                log_date = moment.date()
            else:
                moment, log_date = None, resolve_day(None, zone, now)

            event = await self._services(session).events.record(
                user.id, log_date, event_type, moment, severity, body_part, notes
            )
            return {
                "saved": _event_view(event, zone),
                "day": await self._day(session, user, log_date),
            }

    async def log_water(self, user_id: UUID, ml: int, when: str | None = None) -> dict[str, Any]:
        check_range(ml, 1, 5_000, "ml")
        async with self._session() as session:
            user = await self._user(session, user_id)
            zone = _zone(user)
            moment = resolve_moment(when, zone, self._now())
            entry = await self._services(session).water.record(user.id, moment, ml)
            day = await self._day(session, user, moment.date())
        return {"saved": _water_view(entry, zone), "day": day}

    async def delete_water(self, user_id: UUID, water_id: str) -> dict[str, Any]:
        async with self._session() as session:
            user = await self._user(session, user_id)
            try:
                entry = await self._services(session).water.delete(user.id, _uuid(water_id))
            except WaterEntryNotFoundError as error:
                raise ToolInputError(f"No hay ningún agua {water_id} (mira get_day).") from error
            log_date = local_log_date(entry.drunk_at, user.timezone)
            return {"deleted": water_id, "day": await self._day(session, user, log_date)}

    async def delete_event(self, user_id: UUID, event_id: str) -> dict[str, Any]:
        async with self._session() as session:
            user = await self._user(session, user_id)
            try:
                event = await self._services(session).events.delete(user.id, _uuid(event_id))
            except EventNotFoundError as error:
                raise ToolInputError(
                    f"No hay ninguna incidencia {event_id} (mira get_day)."
                ) from error
            return {"deleted": event_id, "day": await self._day(session, user, event.log_date)}

    async def find_product(self, user_id: UUID, query: str) -> dict[str, Any]:
        async with self._session() as session:
            user = await self._user(session, user_id)
            found = await self._services(session).products.find(user.id, query)
            return {
                "products": [
                    {
                        "name": product.name,
                        "brand": product.brand,
                        "per_100": product.unit,
                        "kcal": _number(product.kcal, "0.1"),
                        "protein_g": _number(product.protein_g, "0.1"),
                        "fat_g": _number(product.fat_g, "0.1"),
                        "carbohydrates_g": _number(product.carbohydrates_g, "0.1"),
                        "alcohol_g": _number(product.alcohol_g, "0.1") or None,
                    }
                    for product in found[:20]
                ]
            }

    async def log_weight(
        self,
        user_id: UUID,
        weight_kg: Decimal,
        when: str | None = None,
        notes: str | None = None,
        composition: BodyComposition | None = None,
    ) -> dict[str, Any]:
        """Record a weigh-in, replacing any other on that day.

        One reading a day is what the trend uses anyway, and replacing makes a
        corrected or retried reading harmless.
        """
        if not MIN_WEIGHT_KG <= weight_kg <= MAX_WEIGHT_KG:
            raise ToolInputError(f"{weight_kg} kg no parece un peso real.")
        body = composition or BodyComposition()
        _check_composition(body, weight_kg)

        async with self._session() as session:
            user = await self._user(session, user_id)
            zone = _zone(user)
            moment = resolve_moment(when, zone, self._now())
            log_date = moment.date()
            weights = self._services(session).weights

            replaced = [
                entry
                for entry in await weights.list_entries(user)
                if local_log_date(entry.measured_at, user.timezone) == log_date
            ]
            for entry in replaced:
                await weights.delete_entry(user, entry.id)
            await session.flush()
            entry = await weights.record(
                user,
                NewWeightEntry(
                    weight_kg=weight_kg, measured_at=moment, notes=notes, composition=body
                ),
            )
            await session.flush()
            history = await weights.history(user)

        projection = history.projection
        return {
            "saved": {
                "id": str(entry.id),
                "date": log_date.isoformat(),
                "time": _clock(entry.measured_at, zone),
                "weight_kg": _number(entry.weight_kg, "0.01"),
                **_composition_view(entry),
            },
            "replaced_previous": bool(replaced),
            "trend": {
                # The smoothed line, which moves with fat rather than with water.
                "trend_kg": _number(history.latest_trend_kg, "0.01"),
                "change_7_days_kg": _number(history.change_7_days_kg, "0.01"),
                "change_30_days_kg": _number(history.change_30_days_kg, "0.01"),
                "kg_per_week": (
                    _number(projection.kg_per_week, "0.01") if projection is not None else None
                ),
                "target_weight_kg": _number(history.target_weight_kg, "0.01"),
                "readings": len(history.points),
            },
        }

    async def save_recipe(
        self,
        user_id: UUID,
        name: str,
        servings: Decimal,
        ingredients: list[FoodItem],
        cooked_weight_g: Decimal | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        if not ingredients:
            raise ToolInputError("Una receta necesita al menos un ingrediente.")
        if servings <= 0:
            raise ToolInputError("Las raciones tienen que ser más de cero.")
        _check_macros(ingredients)

        async with self._session() as session:
            user = await self._user(session, user_id)
            recipe, replaced = await self._services(session).recipes.save(
                user.id,
                NewRecipe(
                    name=name,
                    servings=servings,
                    ingredients=[_to_new_item(item) for item in ingredients],
                    cooked_weight_g=cooked_weight_g,
                    notes=notes,
                ),
            )
            return {"saved": _recipe_view(recipe, with_ingredients=True), "replaced": replaced}

    async def list_recipes(self, user_id: UUID, query: str | None = None) -> dict[str, Any]:
        async with self._session() as session:
            user = await self._user(session, user_id)
            recipes = await self._services(session).recipes.list(user.id, query)
            return {"recipes": [_recipe_view(r, with_ingredients=True) for r in recipes]}

    @_again_if_beaten
    async def log_recipe(
        self,
        user_id: UUID,
        name: str,
        servings: Decimal | None = None,
        grams: Decimal | None = None,
        extra_items: list[FoodItem] | None = None,
        when: str | None = None,
        meal_type: MealType | None = None,
        notes: str | None = None,
        planned: bool = False,
        request_id: str | None = None,
        allow_duplicate: bool = False,
    ) -> dict[str, Any]:
        """Record a share of a kept dish as a meal, with anything eaten alongside it."""
        extras = extra_items or []
        _check_macros(extras)

        async with self._session() as session:
            user = await self._user(session, user_id)
            services = self._services(session)
            recipe = await self._recipe(services.recipes, user.id, name)
            try:
                portion, _ = portion_of(recipe, servings, grams)
            except PortionError as error:
                raise ToolInputError(str(error)) from error

            zone = _zone(user)
            moment = resolve_moment(when, zone, self._now(), planned=planned)
            meal, discarded = await self._save_meal(
                session,
                user,
                NewMeal(
                    meal_type=meal_type or meal_type_at(moment.time()),
                    eaten_at=moment,
                    items=[portion, *(_to_new_item(item) for item in extras)],
                    notes=notes,
                    source=MealSource.PHOTO_AI,
                    request_id=_request_key(request_id),
                ),
                allow_duplicate=allow_duplicate,
            )
            day = await self._day(session, user, local_log_date(meal.eaten_at, user.timezone))

        return _with_retry_note(
            {
                "saved": _meal_view(meal, zone),
                "type_chosen_by": "you" if meal_type is not None else "time of day",
                "day": day,
            },
            discarded,
        )

    async def delete_recipe(self, user_id: UUID, name: str) -> dict[str, Any]:
        async with self._session() as session:
            user = await self._user(session, user_id)
            recipes = self._services(session).recipes
            recipe = await self._recipe(recipes, user.id, name)
            deleted = await recipes.delete(user.id, recipe.name)
            return {"deleted": deleted}

    @staticmethod
    async def _recipe(recipes: RecipeService, user_id: UUID, name: str) -> Recipe:
        try:
            return await recipes.find(user_id, name)
        except RecipeNotFoundError as error:
            known = ", ".join(f"«{c}»" for c in error.candidates) or "ninguna todavía"
            raise ToolInputError(
                f"No encuentro una sola receta «{name}». Recetas: {known}."
            ) from error

    async def read_day(self, user_id: UUID, day: str | None = None) -> dict[str, Any]:
        async with self._session() as session:
            user = await self._user(session, user_id)
            log_date = resolve_day(day, _zone(user), self._now())
            return await self._day(session, user, log_date)

    async def delete_meal(self, user_id: UUID, meal_id: str) -> dict[str, Any]:
        async with self._session() as session:
            user = await self._user(session, user_id)
            meals = self._services(session).meals
            try:
                meal = await meals.get_meal(user, _uuid(meal_id))
            except MealNotFoundError as error:
                raise ToolInputError(f"No hay ninguna comida {meal_id} (mira get_day).") from error
            log_date = local_log_date(meal.eaten_at, user.timezone)
            await meals.delete_meal(user, meal.id)
            await session.flush()
            return {"deleted": meal_id, "day": await self._day(session, user, log_date)}

    async def delete_exercise(self, user_id: UUID, exercise_id: str) -> dict[str, Any]:
        async with self._session() as session:
            user = await self._user(session, user_id)
            exercises = self._services(session).exercises
            try:
                exercise = await exercises.get_exercise(user, _uuid(exercise_id))
            except ExerciseNotFoundError as error:
                raise ToolInputError(
                    f"No hay ningún ejercicio {exercise_id} (mira get_day)."
                ) from error
            log_date = local_log_date(exercise.performed_at, user.timezone)
            await exercises.delete_exercise(user, exercise.id)
            await session.flush()
            return {"deleted": exercise_id, "day": await self._day(session, user, log_date)}

    async def update_meal(
        self,
        user_id: UUID,
        meal_id: str,
        when: str | None = None,
        meal_type: MealType | None = None,
        notes: str | None = None,
        items: list[FoodItem] | None = None,
        add_items: list[FoodItem] | None = None,
        remove_item_names: list[str] | None = None,
        planned: bool = False,
    ) -> dict[str, Any]:
        """Change a meal in place: same id, only what was passed changes.

        notes=None keeps the note and an empty one deletes it.
        """
        if items is not None and add_items is not None:
            raise ToolInputError(
                "Pasa items (sustituye la lista entera) o add_items (añade), no los dos."
            )
        if items is not None and not items:
            raise ToolInputError("items vacío dejaría la comida sin nada; bórrala con delete_meal.")
        if items is not None and remove_item_names:
            raise ToolInputError(
                "items ya sustituye la lista entera; remove_item_names va con add_items."
            )
        _check_macros([*(items or []), *(add_items or [])])

        async with self._session() as session:
            user = await self._user(session, user_id)
            zone = _zone(user)
            meals = self._services(session).meals
            try:
                meal = await meals.get_meal(user, _uuid(meal_id))
            except MealNotFoundError as error:
                raise ToolInputError(f"No hay ninguna comida {meal_id} (mira get_day).") from error
            old_date = local_log_date(meal.eaten_at, user.timezone)

            new_items: list[NewMealItem] | None = None
            if items is not None or add_items is not None or remove_item_names:
                if items is not None:
                    kept = [_to_new_item(item) for item in items]
                else:
                    # Remove from what was there before adding, so a food can be
                    # swapped for a new one of the same name in a single call.
                    stored = [_stored_item(item) for item in meal.items]
                    kept = _without(stored, remove_item_names or [])
                kept += [_to_new_item(item) for item in add_items or []]
                if not kept:
                    raise ToolInputError(
                        "Así la comida se quedaría sin nada; bórrala con delete_meal."
                    )
                new_items = kept
                await self._services(session).products.remember(
                    user.id, [_to_new_item(item) for item in [*(items or []), *(add_items or [])]]
                )

            moment = None
            if when is not None and when.strip():
                moment = self._moment_on(when, zone, old_date, planned=planned)

            await meals.update_meal(
                user,
                meal.id,
                MealChanges(
                    meal_type=meal_type,
                    eaten_at=moment,
                    notes=notes,
                    notes_provided=notes is not None,
                    items=new_items,
                ),
            )
            await session.flush()
            new_date = local_log_date(meal.eaten_at, user.timezone)
            result: dict[str, Any] = {
                "saved": _meal_view(meal, zone),
                "day": await self._day(session, user, new_date),
            }
            if new_date != old_date:
                result["previous_day"] = await self._day(session, user, old_date)
        return result

    async def set_day_status(
        self, user_id: UUID, day: str, complete: bool, note: str | None = None
    ) -> dict[str, Any]:
        async with self._session() as session:
            user = await self._user(session, user_id)
            log_date = resolve_day(day, _zone(user), self._now())
            await self._services(session).status.mark(user, log_date, complete, note)
            await session.flush()
            return {"day": await self._day(session, user, log_date)}

    async def read_range(
        self,
        user_id: UUID,
        start: str | None = None,
        end: str | None = None,
        week: str | None = None,
    ) -> dict[str, Any]:
        """One row a day and the period's totals and averages, without each meal."""
        async with self._session() as session:
            user = await self._user(session, user_id)
            zone = _zone(user)
            now = self._now()
            if week is not None and week.strip():
                if start or end:
                    raise ToolInputError("Usa week o from/to, no los dos.")
                first, last = resolve_week(week, zone, now)
            else:
                if start is None or not start.strip():
                    raise ToolInputError("Di desde qué día (from) o qué semana (week).")
                first, last = resolve_day(start, zone, now), resolve_day(end, zone, now)
            if first > last:
                raise ToolInputError(f"{first.isoformat()} va después de {last.isoformat()}.")
            if (last - first).days + 1 > MAX_RANGE_DAYS:
                raise ToolInputError(f"Como mucho {MAX_RANGE_DAYS} días de una vez.")

            rows = []
            meals: list[Meal] = []
            day = first
            while day <= last:
                parts = await self._day_parts(session, user, day)
                rows.append(_range_row(parts))
                meals += parts.meals
                day += timedelta(days=1)

        return {
            "from": first.isoformat(),
            "to": last.isoformat(),
            **_range_summary(rows),
            "kcal_by_source": kcal_by_source(meals),
        }

    async def log_recipe_batch(
        self,
        user_id: UUID,
        recipe_name: str,
        times: list[str],
        servings: Decimal = Decimal("1"),
        days: list[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        weekdays: list[int] | None = None,
        skip_if_exists: bool = True,
        planned: bool = False,
    ) -> dict[str, Any]:
        """The same kept dish at the same hours on several days, all or nothing."""
        if days and (start or end):
            raise ToolInputError("Pasa days o from/to, no los dos.")
        if not times:
            raise ToolInputError("Di al menos una hora en times.")
        if any(not 1 <= weekday <= 7 for weekday in weekdays or []):
            raise ToolInputError("weekdays va de 1 (lunes) a 7 (domingo).")
        clocks = sorted({parse_clock(text) for text in times})

        async with self._session() as session:
            user = await self._user(session, user_id)
            zone = _zone(user)
            now = self._now()
            services = self._services(session)

            if days:
                chosen = sorted({resolve_day(text, zone, now, planned=planned) for text in days})
            elif start:
                first = resolve_day(start, zone, now, planned=planned)
                last = resolve_day(end, zone, now, planned=planned)
                if first > last:
                    raise ToolInputError(f"{first.isoformat()} va después de {last.isoformat()}.")
                chosen = [first + timedelta(days=n) for n in range((last - first).days + 1)]
            else:
                raise ToolInputError("Di los días: days, o from y to.")
            if weekdays:
                chosen = [day for day in chosen if day.isoweekday() in weekdays]
            if not chosen:
                raise ToolInputError("Con esos filtros no queda ningún día.")
            if len(chosen) * len(clocks) > MAX_BATCH_MEALS:
                raise ToolInputError(
                    f"Saldrían {len(chosen) * len(clocks)} comidas; como mucho "
                    f"{MAX_BATCH_MEALS} por llamada. Pártelo en rangos más cortos."
                )

            recipe = await self._recipe(services.recipes, user.id, recipe_name)
            try:
                portion, _ = portion_of(recipe, servings, None)
            except PortionError as error:
                raise ToolInputError(str(error)) from error

            # Days and hours are sorted, so the last serving is the one that could be ahead.
            latest = datetime.combine(chosen[-1], clocks[-1], tzinfo=zone)
            if not planned and latest > now.astimezone(zone) + FUTURE_TOLERANCE:
                raise ToolInputError(
                    f"{latest.strftime('%Y-%m-%d %H:%M')} todavía no ha llegado. "
                    "No se ha guardado nada (si es un plan, pasa planned=true)."
                )

            created: list[dict[str, Any]] = []
            skipped: list[dict[str, Any]] = []
            for day in chosen:
                existing = await services.meals.list_meals(user, day)
                for clock in clocks:
                    moment = datetime.combine(day, clock, tzinfo=zone)
                    slot = {"day": day.isoformat(), "time": clock.strftime("%H:%M")}
                    twin = _same_serving(existing, recipe.name, naive_utc(moment))
                    if skip_if_exists and twin is not None:
                        skipped.append({**slot, "existing_id": str(twin.id)})
                        continue
                    meal = await services.meals.create_meal(
                        user,
                        NewMeal(
                            meal_type=meal_type_at(clock),
                            eaten_at=moment,
                            items=[portion],
                            source=MealSource.PHOTO_AI,
                        ),
                    )
                    existing.append(meal)
                    created.append({**slot, "id": str(meal.id)})

        return {
            "recipe": recipe.name,
            "created": created,
            "skipped": skipped,
            "created_count": len(created),
            "skipped_count": len(skipped),
            "kcal_added": _number(portion.kcal * len(created)),
        }

    async def _save_meal(
        self, session: AsyncSession, user: User, data: NewMeal, *, allow_duplicate: bool
    ) -> tuple[Meal, _Discarded | None]:
        """Create the meal, unless this call already saved it."""
        services = self._services(session)
        eaten_at = naive_utc(data.eaten_at)
        log_date = local_log_date(eaten_at, user.timezone)
        wanted = _signature(data.items)

        def same_food(meal: Meal) -> bool:
            return _signature([_stored_item(item) for item in meal.items]) == wanted

        if data.request_id is not None:
            # The client says which call this is, so what was eaten is not a clue.
            saved = await services.meals.find_by_request(user, data.request_id)
            if saved is not None:
                same_day = local_log_date(saved.eaten_at, user.timezone) == log_date
                _check_same_request(data.request_id, saved.id, same_day and same_food(saved))
                return saved, _Discarded.SAME_REQUEST
        elif not allow_duplicate:
            for meal in await services.meals.list_meals(user, log_date):
                if _looks_retried(meal.created_at, meal.eaten_at, eaten_at) and same_food(meal):
                    return meal, _Discarded.SAME_CONTENT

        meal = await services.meals.create_meal(user, data)
        await services.products.remember(user.id, data.items)
        return meal, None

    @staticmethod
    async def _save_exercise(
        exercises: ExerciseService, user: User, data: NewExercise, *, allow_duplicate: bool
    ) -> tuple[Exercise, _Discarded | None]:
        """Create the workout, unless this call already saved it."""
        performed_at = naive_utc(data.performed_at)
        log_date = local_log_date(performed_at, user.timezone)

        def same_workout(exercise: Exercise) -> bool:
            return (
                exercise.activity_name.casefold() == data.activity_name.strip().casefold()
                and exercise.duration_minutes == data.duration_minutes
                and exercise.confirmed_calories == data.confirmed_calories
            )

        if data.request_id is not None:
            saved = await exercises.find_by_request(user, data.request_id)
            if saved is not None:
                same_day = local_log_date(saved.performed_at, user.timezone) == log_date
                _check_same_request(data.request_id, saved.id, same_day and same_workout(saved))
                return saved, _Discarded.SAME_REQUEST
        elif not allow_duplicate:
            for exercise in await exercises.list_exercises(user, log_date):
                if _looks_retried(
                    exercise.created_at, exercise.performed_at, performed_at
                ) and same_workout(exercise):
                    return exercise, _Discarded.SAME_CONTENT

        return await exercises.create_exercise(user, data), None

    def _moment_on(
        self, text: str, zone: ZoneInfo, log_date: date, *, planned: bool = False
    ) -> datetime:
        """A new time for something already on a day: a bare "HH:MM" keeps that day."""
        cleaned = text.strip()
        if len(cleaned) <= 5 and ":" in cleaned:
            moment = datetime.combine(log_date, parse_clock(cleaned), tzinfo=zone)
            _check_not_ahead(moment, self._now().astimezone(zone), cleaned, planned=planned)
            return moment
        return resolve_moment(cleaned, zone, self._now(), planned=planned)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> datetime:
        return utc_now().replace(tzinfo=ZoneInfo("UTC"))

    @asynccontextmanager
    async def _session(self) -> AsyncIterator[AsyncSession]:
        async with self._session_factory()() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise
            else:
                await session.commit()

    def _services(self, session: AsyncSession) -> _Services:
        daily_logs = SQLAlchemyDailyLogRepository(session)
        profiles = SQLAlchemyUserProfileRepository(session)
        return _Services(
            meals=MealService(SQLAlchemyMealRepository(session), daily_logs),
            exercises=ExerciseService(
                exercises=SQLAlchemyExerciseRepository(session),
                daily_logs=daily_logs,
                profiles=profiles,
                met_lookup=AiMetLookup(AiSettingsService(session, self._settings).provider_for),
                met_cache=RedisMetCache(self._redis) if self._redis is not None else None,
            ),
            activity=DailyActivityService(daily_logs),
            profiles=ProfileService(profiles),
            sleep=SleepService(SQLAlchemySleepRepository(session)),
            recipes=RecipeService(SQLAlchemyRecipeRepository(session)),
            status=DayStatusService(daily_logs),
            weights=WeightService(SQLAlchemyWeightRepository(session), profiles),
            products=ProductService(SQLAlchemyProductRepository(session)),
            events=EventService(session),
            water=WaterService(session),
        )

    @staticmethod
    async def _user(session: AsyncSession, user_id: UUID) -> User:
        user = await session.get(User, user_id)
        if user is None or user.status is not UserStatus.ACTIVE:
            raise ToolInputError("La cuenta conectada ya no está activa. Vuelve a conectar.")
        return user

    async def _day(self, session: AsyncSession, user: User, log_date: date) -> dict[str, Any]:
        return _day_view(await self._day_parts(session, user, log_date), _zone(user))

    async def _day_parts(self, session: AsyncSession, user: User, log_date: date) -> _DayParts:
        services = self._services(session)
        profile = await services.profiles.get_profile(user)
        summary = await summarise_day(
            user, log_date, services.meals, services.exercises, services.activity, profile
        )
        meals = sorted(await services.meals.list_meals(user, log_date), key=lambda m: m.eaten_at)
        exercises = sorted(
            await services.exercises.list_exercises(user, log_date), key=lambda e: e.performed_at
        )
        night = await services.sleep.night_of(user, log_date)
        today = self._now().astimezone(_zone(user)).date()
        status = await services.status.of(user, log_date, meals, today)
        weigh_in = await self._weigh_in_on(services.weights, user, log_date)
        return _DayParts(
            summary,
            meals,
            exercises,
            night,
            status,
            over=log_date < today,
            weigh_in=weigh_in,
            events=await services.events.on(user.id, log_date),
            water=await services.water.on(user.id, log_date, user.timezone),
        )

    @staticmethod
    async def _weigh_in_on(
        weights: WeightService, user: User, log_date: date
    ) -> WeightEntry | None:
        readings = [
            entry
            for entry in await weights.list_entries(user)
            if local_log_date(entry.measured_at, user.timezone) == log_date
        ]
        return readings[-1] if readings else None


# ---------------------------------------------------------------------- views
def _check_macros(items: list[FoodItem]) -> None:
    wrong = [
        f"«{item.name}»: dices {item.kcal} kcal y los macros suman "
        f"{kcal_from_macros(item.protein_g, item.fat_g, item.carbohydrates_g, item.alcohol_g)}"
        for item in items
        if macros_disagree(
            item.kcal, item.protein_g, item.fat_g, item.carbohydrates_g, item.alcohol_g
        )
    ]
    if wrong:
        raise ToolInputError(
            "Las calorías no cuadran con los macros (4/4/9 y 7 el alcohol, ±10 %): "
            + "; ".join(wrong)
            + ". Corrige la cifra que esté mal y vuelve a guardar. No se ha guardado nada."
        )


def _to_new_item(item: FoodItem) -> NewMealItem:
    return NewMealItem(
        name=item.name,
        quantity=item.quantity,
        unit=item.unit,
        kcal=item.kcal,
        protein_g=item.protein_g,
        fat_g=item.fat_g,
        carbohydrates_g=item.carbohydrates_g,
        alcohol_g=item.alcohol_g,
        source=item.source,
        brand=item.brand,
        kcal_per_100g=item.kcal_per_100g,
    )


def _stored_item(item: MealItem) -> NewMealItem:
    return NewMealItem(
        name=item.name,
        quantity=item.quantity,
        unit=item.unit,
        kcal=item.kcal,
        protein_g=item.protein_g,
        fat_g=item.fat_g,
        carbohydrates_g=item.carbohydrates_g,
        alcohol_g=item.alcohol_g,
        source=item.source,
        brand=item.brand,
        kcal_per_100g=item.kcal_per_100g,
    )


def _without(items: list[NewMealItem], names: list[str]) -> list[NewMealItem]:
    """Drop the foods named; a name that is not there is a mistake, not a no-op."""
    wanted = {name.strip().casefold() for name in names if name.strip()}
    present = {item.name.strip().casefold() for item in items}
    missing = [name for name in names if name.strip().casefold() not in present]
    if missing:
        known = ", ".join(f"«{item.name}»" for item in items)
        raise ToolInputError(
            f"No hay {', '.join(f'«{m}»' for m in missing)} en esa comida. Tiene: {known}."
        )
    return [item for item in items if item.name.strip().casefold() not in wanted]


def _same_serving(meals: list[Meal], dish: str, moment: datetime) -> Meal | None:
    for meal in meals:
        close = abs(meal.eaten_at - moment) <= SAME_SERVING_WINDOW
        if close and any(item.name == dish for item in meal.items):
            return meal
    return None


def _cents(value: Decimal) -> Decimal:
    """As the database keeps it, so a fresh figure compares equal to the stored one."""
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _signature(items: list[NewMealItem]) -> list[tuple[str, Decimal, Decimal]]:
    return sorted(
        (item.name.strip().casefold(), _cents(item.quantity), _cents(item.kcal)) for item in items
    )


def _request_key(request_id: str | None) -> str | None:
    return (request_id or "").strip() or None


def _check_same_request(request_id: str, saved_id: UUID, same: bool) -> None:
    """A key reused for something else is a mistake: dropping it quietly would lose it."""
    if not same:
        raise ToolInputError(
            f"NO se ha guardado: el request_id «{request_id}» ya se usó para otro registro "
            f"distinto ({saved_id}). Usa un request_id nuevo para cada registro."
        )


def _looks_retried(created_at: datetime, saved_moment: datetime, moment: datetime) -> bool:
    # created_at goes against the real clock: it is about when the request
    # arrived. The moments are when the person says it happened, and two plates
    # noted together at 21:05 and 21:06 are two plates.
    return utc_now() - created_at <= RETRY_WINDOW and abs(saved_moment - moment) <= RETRY_WINDOW


def _with_retry_note(result: dict[str, Any], discarded: _Discarded | None) -> dict[str, Any]:
    if discarded is None:
        return result
    # First, so it is read before a "saved" that is not from this call.
    return {
        "already_saved": True,
        "discarded_because": discarded.value,
        "note": (SAME_REQUEST_NOTE if discarded is _Discarded.SAME_REQUEST else SAME_CONTENT_NOTE),
        **result,
    }


#: A watch's phases and its total are rounded separately, so allow some slack.
SLEEP_SLACK_MINUTES = 15


def check_range(value: float | Decimal | None, low: float, high: float, label: str) -> None:
    """Refuse a figure outside what a body or a watch can give, in words."""
    if value is not None and not low <= value <= high:
        raise ToolInputError(f"{label}: {value} no es un valor posible (de {low} a {high}).")


ZONES = (
    "zone_light_s",
    "zone_intensive_s",
    "zone_aerobic_s",
    "zone_anaerobic_s",
    "zone_vo2max_s",
)
#: The watch rounds each zone, so the zones may run a little past the session.
ZONE_SLACK_SECONDS = 120


def _check_workout(details: ExerciseDetails, duration_minutes: int) -> None:
    check_range(details.hr_avg, 30, 230, "hr_avg")
    check_range(details.hr_max, 30, 230, "hr_max")
    if details.hr_avg and details.hr_max and details.hr_max < details.hr_avg:
        raise ToolInputError(
            f"hr_max ({details.hr_max}) no puede ser menor que hr_avg ({details.hr_avg})."
        )
    for name in ZONES:
        check_range(getattr(details, name), 0, 86_400, name)
    check_range(details.aerobic_te, 0, 5, "aerobic_te")
    check_range(details.anaerobic_te, 0, 5, "anaerobic_te")
    check_range(details.training_load, 0, 1_000, "training_load")
    check_range(details.recovery_hours, 0, 200, "recovery_hours")
    check_range(details.device_duration_s, 0, 86_400, "device_duration_s")
    check_range(details.device_kcal_active, 0, 10_000, "device_kcal_active")
    check_range(details.device_kcal_total, 0, 10_000, "device_kcal_total")
    check_range(details.distance_km, 0, 500, "distance_km")
    active, total = details.device_kcal_active, details.device_kcal_total
    if active is not None and total is not None and active > total:
        raise ToolInputError(
            f"device_kcal_active ({active}) no puede ser más que device_kcal_total ({total})."
        )

    in_zones = sum(getattr(details, name) or 0 for name in ZONES)
    recorded = details.device_duration_s or duration_minutes * 60
    if in_zones > recorded + ZONE_SLACK_SECONDS:
        raise ToolInputError(
            f"Las zonas suman {in_zones // 60} min y la sesión grabada {recorded // 60}: "
            "no cuadran."
        )
    if details.adjust_reason and not details.adjusted:
        raise ToolInputError("adjust_reason va con adjusted=true.")


def _counted_calories(
    calories: float | None, kind: CaloriesKind | None, details: ExerciseDetails
) -> tuple[float | None, CaloriesKind]:
    """The calories that count: the ones passed, else the watch's total, else its active."""
    check_range(calories, 0, 10_000, "calories")
    if calories is not None:
        return calories, kind or CaloriesKind.TOTAL
    if details.device_kcal_total is not None:
        return float(details.device_kcal_total), CaloriesKind.TOTAL
    if details.device_kcal_active is not None:
        return float(details.device_kcal_active), CaloriesKind.ACTIVE
    return None, kind or CaloriesKind.TOTAL


#: Fitdays figures checked as a share of the body, and as a mass in kilos.
PERCENT_FIELDS = ("muscle_pct", "skeletal_muscle_pct", "protein_pct", "subcutaneous_fat_pct")
KILO_FIELDS = (
    "fat_mass_kg",
    "fat_free_mass_kg",
    "bone_mass_kg",
    "protein_mass_kg",
    "water_mass_kg",
    "recommended_weight_kg",
)
#: What get_range gives per day, beside the weight.
RANGE_COMPOSITION = (
    "body_fat_pct",
    "fat_mass_kg",
    "muscle_kg",
    "water_pct",
    "visceral_fat",
    "bmr_kcal",
    "bmi",
    "fat_free_mass_kg",
    "muscle_pct",
    "skeletal_muscle_pct",
    "bone_mass_kg",
    "protein_pct",
    "protein_mass_kg",
    "water_mass_kg",
    "subcutaneous_fat_pct",
    "body_age",
    "recommended_weight_kg",
)


def _check_composition(body: BodyComposition, weight_kg: Decimal) -> None:
    check_range(body.body_fat_pct, 3, 75, "body_fat_pct")
    check_range(body.muscle_kg, 10, 200, "muscle_kg")
    check_range(body.water_pct, 20, 80, "water_pct")
    check_range(body.visceral_fat, 1, 60, "visceral_fat")
    check_range(body.bmr_kcal, 500, 5_000, "bmr_kcal")
    check_range(body.bmi, 10, 80, "bmi")
    for name in PERCENT_FIELDS:
        check_range(getattr(body, name), 1, 90, name)
    for name in KILO_FIELDS:
        check_range(getattr(body, name), 0.5, 250, name)
    check_range(body.body_age, 10, 100, "body_age")
    if body.muscle_kg is not None and body.muscle_kg >= weight_kg:
        raise ToolInputError(
            f"muscle_kg ({body.muscle_kg}) no puede ser el peso entero ({weight_kg} kg)."
        )


def _composition_view(entry: WeightEntry) -> dict[str, Any]:
    return {
        name: _composition_value(value)
        for name, value in vars(composition_of(entry)).items()
        if value is not None
    }


def _composition_value(value: object) -> Any:
    if isinstance(value, Decimal):
        return _number(value, "0.01")
    if isinstance(value, ScaleMode):
        return value.value
    return value


def _check_sleep(details: SleepDetails, minutes_in_bed: int) -> None:
    for name in ("asleep_minutes", "light_minutes", "deep_minutes", "rem_minutes"):
        check_range(getattr(details, name), 0, 1440, name)
    check_range(details.awake_minutes, 0, 1440, "awake_minutes")
    check_range(details.awake_count, 0, 100, "awake_count")
    check_range(details.hr_avg, 30, 230, "hr_avg")
    check_range(details.regularity_offset_min, -720, 720, "regularity_offset_min")

    asleep = details.asleep_minutes
    if asleep is not None and asleep > minutes_in_bed + SLEEP_SLACK_MINUTES:
        raise ToolInputError(
            f"asleep_minutes ({asleep}) es más que el tiempo en la cama ({minutes_in_bed} min): "
            "revisa las horas de dormirse y despertar."
        )
    phases = [
        value
        for value in (details.light_minutes, details.deep_minutes, details.rem_minutes)
        if value is not None
    ]
    if asleep is not None and phases and sum(phases) > asleep + SLEEP_SLACK_MINUTES:
        raise ToolInputError(
            f"Las fases suman {sum(phases)} min y el tiempo dormido es {asleep}: no cuadran."
        )


def _uuid(value: str) -> UUID:
    try:
        return UUID(value.strip())
    except ValueError as error:
        raise ToolInputError(f"«{value}» no es un identificador válido.") from error


def _clock(moment: datetime, zone: ZoneInfo) -> str:
    return moment.replace(tzinfo=ZoneInfo("UTC")).astimezone(zone).strftime("%H:%M")


def _meal_view(meal: Meal, zone: ZoneInfo) -> dict[str, Any]:
    return {
        "id": str(meal.id),
        "type": MEAL_LABELS[meal.meal_type],
        "time": _clock(meal.eaten_at, zone),
        "kcal": _number(meal.total_kcal),
        "protein_g": _number(meal.protein_g),
        "fat_g": _number(meal.fat_g),
        "carbohydrates_g": _number(meal.carbohydrates_g),
        "alcohol_g": _number(meal.alcohol_g) or None,
        "items": [_item_label(item) for item in meal.items],
    }


SOURCE_LABELS = {
    FoodSource.LABEL: "etiqueta",
    FoodSource.WEIGHED: "pesado",
    FoodSource.ESTIMATED: "estimado",
    FoodSource.RECIPE: "receta",
}


def _item_label(item: MealItem) -> str:
    """One line per food, with where its figures came from when it is known."""
    origin = [
        part
        for part in (item.brand, SOURCE_LABELS.get(item.source) if item.source else None)
        if part
    ]
    said = f"{_number(item.quantity, '0.01')} {item.unit}, {_number(item.kcal)} kcal"
    return f"{item.name} ({said}{'; ' + ', '.join(origin) if origin else ''})"


def kcal_by_source(meals: list[Meal]) -> dict[str, float] | None:
    """The share of the kcal from each kind of source, in percent, to see how much to trust."""
    totals: dict[str, Decimal] = {}
    for meal in meals:
        for item in meal.items:
            key = item.source.value if item.source is not None else "unknown"
            totals[key] = totals.get(key, Decimal("0")) + item.kcal
    eaten = sum(totals.values(), Decimal("0"))
    if eaten <= 0:
        return None
    return {
        key: float((value * 100 / eaten).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
        for key, value in sorted(totals.items(), key=lambda pair: -pair[1])
    }


def _water_view(entry: WaterEntry, zone: ZoneInfo) -> dict[str, Any]:
    return {"id": str(entry.id), "time": _clock(entry.drunk_at, zone), "ml": entry.ml}


def _water_ml(parts: _DayParts) -> int | None:
    return sum(entry.ml for entry in parts.water) if parts.water else None


def _event_view(event: DayEvent, zone: ZoneInfo) -> dict[str, Any]:
    return {
        "id": str(event.id),
        "type": event.type.value,
        "time": _clock(event.occurred_at, zone) if event.occurred_at is not None else None,
        "severity": event.severity,
        "body_part": event.body_part,
        "notes": event.notes,
    }


def _exercise_view(exercise: Exercise, zone: ZoneInfo) -> dict[str, Any]:
    counted = exercise.confirmed_calories or exercise.estimated_calories
    return {
        "id": str(exercise.id),
        "activity": exercise.activity_name,
        "time": _clock(exercise.performed_at, zone),
        "minutes": exercise.duration_minutes,
        "intensity": exercise.intensity.value,
        "kcal": _number(counted),
        "kcal_from": "you" if exercise.confirmed_calories is not None else "estimate",
        "kcal_kind": (
            exercise.calories_kind.value if exercise.confirmed_calories is not None else "total"
        ),
        "steps": exercise.steps,
        **_workout_measured(exercise, zone),
    }


def _workout_measured(exercise: Exercise, zone: ZoneInfo) -> dict[str, Any]:
    view: dict[str, Any] = {}
    for name, value in exercise_details_of(exercise).given().items():
        if isinstance(value, datetime):
            view[name] = _clock(value, zone)
        elif isinstance(value, Decimal):
            view[name] = _number(value, "0.01")
        else:
            view[name] = value
    return view


def _nutrients_view(nutrients: Nutrients) -> dict[str, Any]:
    return {
        "kcal": _number(nutrients.kcal),
        "protein_g": _number(nutrients.protein_g, "0.1"),
        "fat_g": _number(nutrients.fat_g, "0.1"),
        "carbohydrates_g": _number(nutrients.carbohydrates_g, "0.1"),
        "alcohol_g": _number(nutrients.alcohol_g, "0.1") or None,
    }


def _recipe_view(recipe: Recipe, *, with_ingredients: bool) -> dict[str, Any]:
    totals = totals_of(recipe)
    hundred = per_hundred_grams(recipe)
    view: dict[str, Any] = {
        "name": recipe.name,
        "servings": _number(recipe.servings, "0.01"),
        "cooked_weight_g": _number(recipe.cooked_weight_g),
        "per_serving": _nutrients_view(totals.scaled(Decimal("1") / recipe.servings)),
        "per_100_g": _nutrients_view(hundred) if hundred is not None else None,
        "whole_dish": _nutrients_view(totals),
        "notes": recipe.notes,
    }
    if with_ingredients:
        view["ingredients"] = [
            f"{i.name} ({_number(i.quantity, '0.1')} {i.unit}, {_number(i.kcal)} kcal)"
            for i in recipe.ingredients
        ]
    return view


def _hours_asleep(night: SleptNight) -> Decimal | None:
    asleep = night.entry.asleep_minutes
    return Decimal(asleep) / Decimal(60) if asleep is not None else None


def _sleep_hours(night: SleptNight) -> Decimal:
    """Time asleep when the watch gave it, else time in bed."""
    asleep = _hours_asleep(night)
    return asleep if asleep is not None else night.hours


def _night_view(night: SleptNight, zone: ZoneInfo) -> dict[str, Any]:
    measured = {
        name: value for name, value in vars(details_of(night.entry)).items() if value is not None
    }
    return {
        "id": str(night.entry.id),
        "fell_asleep": _clock(night.entry.started_at, zone),
        "woke_up": _clock(night.entry.ended_at, zone),
        # "hours" is kept for older readers; it is the time in bed.
        "hours": _number(night.hours, "0.01"),
        "hours_in_bed": _number(night.hours, "0.01"),
        "hours_asleep": _number(_hours_asleep(night), "0.01"),
        "quality": night.entry.quality.value if night.entry.quality is not None else None,
        **measured,
        "notes": night.entry.notes,
    }


def _balance_counts(parts: _DayParts) -> bool:
    """Only a finished day with everything eaten written down has a balance worth giving."""
    return parts.over and parts.status.complete is True


def _day_view(parts: _DayParts, zone: ZoneInfo) -> dict[str, Any]:
    summary, meals, exercises, night = parts.summary, parts.meals, parts.exercises, parts.night
    view: dict[str, Any] = {
        "date": summary.log_date.isoformat(),
        "day_is_over": parts.over,
        "complete": parts.status.complete,
        "complete_source": parts.status.source,
        "note": parts.status.note,
        "eaten": {
            "kcal": _number(summary.total_kcal),
            "protein_g": _number(summary.protein_g),
            "fat_g": _number(summary.fat_g),
            "carbohydrates_g": _number(summary.carbohydrates_g),
            "alcohol_g": _number(summary.alcohol_g) or None,
        },
        "meals": [_meal_view(meal, zone) for meal in meals],
        "kcal_by_source": kcal_by_source(meals),
        "exercises": [_exercise_view(exercise, zone) for exercise in exercises],
        "night_before": _night_view(night, zone) if night is not None else None,
        "events": [_event_view(event, zone) for event in parts.events],
        "water_ml": _water_ml(parts),
        "water": [_water_view(entry, zone) for entry in parts.water],
        "weight_kg": _number(parts.weigh_in.weight_kg, "0.01") if parts.weigh_in else None,
        "body_composition": _composition_view(parts.weigh_in) if parts.weigh_in else None,
        "steps": summary.steps,
        "steps_in_training": summary.steps_in_training,
        "steps_for_daily_living": summary.steps_for_daily_living,
        "distance_km": _number(summary.distance_km, "0.01"),
        "device_kcal": _number(summary.device_kcal),
    }

    if summary.steps_warning is not None:
        view["steps_warning"] = summary.steps_warning

    if summary.balance_status != "estimated":
        view["balance"] = (
            "Sin estatura, peso y fecha de nacimiento en el perfil no se puede calcular el gasto."
        )
        return view

    view["spent"] = {
        "resting_kcal": _number(summary.resting_kcal),
        "daily_living_kcal": _number(summary.living_kcal),
        "daily_living_from": summary.living_source,
        "training_above_resting_kcal": _number(summary.exercise_above_resting_kcal),
        "total_kcal": _number(summary.total_expenditure_kcal),
    }
    if parts.over:
        # Only a finished day has a deficit; a running one has not spent it all yet.
        # Nor does a day with meals missing: that would be a gap, not a deficit.
        if _balance_counts(parts):
            view["balance_kcal"] = _number(summary.balance_kcal)
        else:
            view["balance_kcal"] = None
            view["balance_hint"] = "día incompleto"
    if summary.daily_target_kcal is not None:
        view["daily_target_kcal"] = _number(summary.daily_target_kcal)
        view["remaining_kcal"] = _number(summary.remaining_kcal)
    return view


# ---------------------------------------------------------------------- range
_FOOD_FIELDS = ("eaten_kcal", "protein_g", "fat_g", "carbohydrates_g", "alcohol_g")
_SUMMED_FIELDS = (
    *_FOOD_FIELDS,
    "spent_kcal",
    "balance_kcal",
    "steps",
    "training_minutes",
    "training_kcal",
    "high_zone_minutes",
    "training_load",
    "sleep_hours",
    "awake_count",
    "water_ml",
    "meals_count",
)


def _high_zone_minutes(exercises: list[Exercise]) -> int | None:
    """Minutes in the anaerobic and VO2 max zones, when the watch gave them."""
    measured = [
        e for e in exercises if e.zone_anaerobic_s is not None or e.zone_vo2max_s is not None
    ]
    if not measured:
        return None
    seconds = sum((e.zone_anaerobic_s or 0) + (e.zone_vo2max_s or 0) for e in measured)
    return round(seconds / 60)


def _range_row(parts: _DayParts) -> dict[str, Any]:
    summary = parts.summary
    estimated = summary.balance_status == "estimated"
    return {
        "date": summary.log_date.isoformat(),
        "eaten_kcal": _number(summary.total_kcal),
        "protein_g": _number(summary.protein_g),
        "fat_g": _number(summary.fat_g),
        "carbohydrates_g": _number(summary.carbohydrates_g),
        "alcohol_g": _number(summary.alcohol_g),
        "spent_kcal": _number(summary.total_expenditure_kcal) if estimated else None,
        "balance_kcal": _number(summary.balance_kcal) if _balance_counts(parts) else None,
        "steps": summary.steps,
        "training_minutes": sum(exercise.duration_minutes for exercise in parts.exercises),
        "high_zone_minutes": _high_zone_minutes(parts.exercises),
        "training_load": (
            sum(e.training_load or 0 for e in parts.exercises)
            if any(e.training_load is not None for e in parts.exercises)
            else None
        ),
        # What the training added to the day's expenditure, as in get_day.
        "training_kcal": _number(
            summary.exercise_above_resting_kcal if estimated else summary.exercise_kcal
        ),
        "sleep_hours": _number(_sleep_hours(parts.night), "0.01") if parts.night else None,
        "sleep_hours_in_bed": _number(parts.night.hours, "0.01") if parts.night else None,
        "deep_minutes": parts.night.entry.deep_minutes if parts.night else None,
        "sleep_hr_avg": parts.night.entry.hr_avg if parts.night else None,
        "awake_count": parts.night.entry.awake_count if parts.night else None,
        "meals_count": len(parts.meals),
        "kcal_by_source": kcal_by_source(parts.meals),
        "events": [event.type.value for event in parts.events],
        "water_ml": _water_ml(parts),
        "weight_kg": _number(parts.weigh_in.weight_kg, "0.01") if parts.weigh_in else None,
        **{
            name: (_composition_value(getattr(parts.weigh_in, name)) if parts.weigh_in else None)
            for name in RANGE_COMPOSITION
        },
        "scale_mode": (_composition_value(parts.weigh_in.scale_mode) if parts.weigh_in else None),
        "complete": parts.status.complete,
        "complete_source": parts.status.source,
        "note": parts.status.note,
    }


def _events_by_type(rows: list[dict[str, Any]]) -> dict[str, int]:
    counted: dict[str, int] = {}
    for row in rows:
        for kind in row["events"]:
            counted[kind] = counted.get(kind, 0) + 1
    return counted


def _by_week(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Training load and hard minutes per Monday-to-Sunday week, as recovery is weekly."""
    weeks: dict[str, dict[str, Any]] = {}
    for row in rows:
        day = date.fromisoformat(row["date"])
        monday = (day - timedelta(days=day.weekday())).isoformat()
        week = weeks.setdefault(
            monday, {"week_of": monday, "training_load": 0, "high_zone_minutes": 0, "days": 0}
        )
        week["training_load"] += row["training_load"] or 0
        week["high_zone_minutes"] += row["high_zone_minutes"] or 0
        week["days"] += 1
    return list(weeks.values())


def _range_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    complete_rows = [row for row in rows if row["complete"] is True]

    def total(field: str, among: list[dict[str, Any]]) -> float | int | None:
        values = [row[field] for row in among if row[field] is not None]
        if not values:
            return None
        added = sum((Decimal(str(value)) for value in values), Decimal("0"))
        return _number(added, "0.01" if field in {"sleep_hours", "sleep_hours_in_bed"} else "1")

    def average(field: str, among: list[dict[str, Any]]) -> float | int | None:
        values = [row[field] for row in among if row[field] is not None]
        if not values:
            return None
        mean = sum((Decimal(str(value)) for value in values), Decimal("0")) / len(values)
        hundredths = {"sleep_hours", "sleep_hours_in_bed", "weight_kg"}
        return _number(mean, "0.01" if field in hundredths else "1")

    # Food and balance only mean something over days where everything eaten was
    # written down; steps and sleep over the days that have them.
    averages = {field: average(field, complete_rows) for field in (*_FOOD_FIELDS, "balance_kcal")}
    by_day = (
        "steps",
        "sleep_hours",
        "sleep_hours_in_bed",
        "deep_minutes",
        "sleep_hr_avg",
        "water_ml",
        "spent_kcal",
        "training_minutes",
        "training_kcal",
    )
    averages["weight_kg"] = average("weight_kg", rows)
    averages |= {field: average(field, rows) for field in (*by_day, "meals_count")}

    weighed = [row for row in rows if row["weight_kg"] is not None]

    def first_and_last(name: str) -> dict[str, Any]:
        measured = [row for row in rows if row[name] is not None]
        if not measured:
            return {"first": None, "last": None, "change": None}
        first, last = measured[0], measured[-1]
        summary: dict[str, Any] = {"first": first[name], "last": last[name], "change": None}
        if len(measured) < 2:
            return summary
        if first["scale_mode"] != last["scale_mode"]:
            # The athlete mode reports far less fat and more muscle: the
            # difference would be the mode, not the body.
            summary["change_note"] = (
                f"Sin cambio: el primer pesaje es en modo {first['scale_mode'] or 'sin indicar'}"
                f" y el último en modo {last['scale_mode'] or 'sin indicar'}."
            )
            return summary
        summary["change"] = _number(Decimal(str(last[name])) - Decimal(str(first[name])), "0.01")
        return summary

    return {
        "days": rows,
        "totals": {field: total(field, rows) for field in _SUMMED_FIELDS},
        "body_fat_pct": first_and_last("body_fat_pct"),
        "muscle_kg": first_and_last("muscle_kg"),
        "fat_mass_kg": first_and_last("fat_mass_kg"),
        "weight": {
            "first_kg": weighed[0]["weight_kg"] if weighed else None,
            "last_kg": weighed[-1]["weight_kg"] if weighed else None,
            "change_kg": (
                _number(
                    Decimal(str(weighed[-1]["weight_kg"])) - Decimal(str(weighed[0]["weight_kg"])),
                    "0.01",
                )
                if len(weighed) >= 2
                else None
            ),
        },
        "averages": averages,
        "averages_note": (
            "Comida y balance: media de los días completos. Pasos, sueño, peso, agua y gasto: de "
            "los días con dato. Entreno y comidas: de todos los días. sleep_hours es el tiempo "
            "dormido si el reloj lo dio, si no el tiempo en la cama."
        ),
        "by_week": _by_week(rows),
        "events_by_type": _events_by_type(rows),
        "counts": {
            "days": len(rows),
            "complete_days": len(complete_rows),
            "training_days": sum(1 for row in rows if row["training_minutes"] > 0),
        },
    }
