"""What the MCP connector does, apart from the protocol.

The assistant reads the photo and estimates the food; this module only files
what it hands over, on the person's own clock, and reports the day back.
Keeping it free of MCP types lets it be tested like any other service.
"""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.day_summary import summarise_day
from app.core.config import Settings
from app.models.base import utc_now
from app.models.enums import (
    ExerciseIntensity,
    ExerciseSource,
    MealSource,
    MealType,
    SleepQuality,
    UserStatus,
)
from app.models.exercise import Exercise
from app.models.meal import Meal
from app.models.recipe import Recipe
from app.models.user import User
from app.repositories.daily_logs import SQLAlchemyDailyLogRepository
from app.repositories.exercises import SQLAlchemyExerciseRepository
from app.repositories.meals import SQLAlchemyMealRepository
from app.repositories.recipes import SQLAlchemyRecipeRepository
from app.repositories.sleep import SQLAlchemySleepRepository
from app.repositories.user_profiles import SQLAlchemyUserProfileRepository
from app.schemas.meals import DailySummaryResponse
from app.services.daily_activity import DailyActivityService, DayActivity
from app.services.daily_logs import local_log_date
from app.services.exercises import ExerciseNotFoundError, ExerciseService, NewExercise
from app.services.meal_slots import meal_type_at
from app.services.meals import MealNotFoundError, MealService, NewMeal, NewMealItem
from app.services.met_cache import RedisMetCache
from app.services.met_lookup import OpenAIMetLookup
from app.services.nutrition_check import kcal_from_macros, macros_disagree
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
    SleepService,
    SleptNight,
    hours_of,
)

# A photo sent a little after the plate was finished is normal; one dated well
# into the future is a mistake, most likely a time read on the wrong day.
FUTURE_TOLERANCE = timedelta(minutes=15)
MAX_STEPS = 200_000

MEAL_LABELS = {
    MealType.BREAKFAST: "desayuno",
    MealType.LUNCH: "comida",
    MealType.DINNER: "cena",
    MealType.SNACK: "tentempié",
}


class ToolInputError(Exception):
    """Something the assistant sent that cannot be filed; the message says why."""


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


@dataclass(frozen=True)
class _Services:
    meals: MealService
    exercises: ExerciseService
    activity: DailyActivityService
    profiles: ProfileService
    sleep: SleepService
    recipes: RecipeService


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


def resolve_moment(text: str | None, zone: ZoneInfo, now: datetime) -> datetime:
    """When something happened, as an aware time on the person's clock.

    A bare "HH:MM" means the last time the clock showed it: a dinner at 22:00
    reported at half past midnight was yesterday's.
    """
    local_now = now.astimezone(zone)
    if text is None or not text.strip():
        return local_now

    cleaned = text.strip()
    try:
        if len(cleaned) <= 5 and ":" in cleaned:
            clock = time.fromisoformat(cleaned.zfill(5))
            moment = datetime.combine(local_now.date(), clock, tzinfo=zone)
            if moment > local_now + FUTURE_TOLERANCE:
                moment -= timedelta(days=1)
            return moment

        parsed = datetime.fromisoformat(cleaned)
    except ValueError as error:
        raise ToolInputError(
            f"No entiendo la hora «{text}». Usa «HH:MM» o «AAAA-MM-DDTHH:MM»."
        ) from error

    moment = parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=zone)
    if moment > local_now + FUTURE_TOLERANCE:
        raise ToolInputError(f"«{text}» está en el futuro; revisa el día o la hora.")
    return moment.astimezone(zone)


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


def resolve_day(text: str | None, zone: ZoneInfo, now: datetime) -> date:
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
    if day > today:
        raise ToolInputError(f"{day.isoformat()} todavía no ha llegado.")
    return day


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
    async def log_meal(
        self,
        user_id: UUID,
        items: list[FoodItem],
        when: str | None = None,
        meal_type: MealType | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        if not items:
            raise ToolInputError("Una comida necesita al menos un alimento.")
        _check_macros(items)

        async with self._session() as session:
            user = await self._user(session, user_id)
            zone = _zone(user)
            moment = resolve_moment(when, zone, self._now())
            chosen_type = meal_type or meal_type_at(moment.time())

            services = self._services(session)
            meal = await services.meals.create_meal(
                user,
                NewMeal(
                    meal_type=chosen_type,
                    eaten_at=moment,
                    items=[_to_new_item(item) for item in items],
                    notes=notes,
                    source=MealSource.PHOTO_AI,
                ),
            )
            day = await self._day(session, user, local_log_date(meal.eaten_at, user.timezone))

        return {
            "saved": _meal_view(meal, zone),
            "type_chosen_by": "you" if meal_type is not None else "time of day",
            "day": day,
        }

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
    ) -> dict[str, Any]:
        if duration_minutes <= 0:
            raise ToolInputError("La duración tiene que ser de al menos un minuto.")

        async with self._session() as session:
            user = await self._user(session, user_id)
            zone = _zone(user)
            moment = resolve_moment(when, zone, self._now())

            services = self._services(session)
            exercise = await services.exercises.create_exercise(
                user,
                NewExercise(
                    activity_name=activity,
                    duration_minutes=duration_minutes,
                    intensity=intensity,
                    performed_at=moment,
                    confirmed_calories=_two(calories) if calories is not None else None,
                    notes=notes,
                    source=ExerciseSource.DEVICE if from_device else ExerciseSource.MANUAL,
                ),
            )
            day = await self._day(
                session, user, local_log_date(exercise.performed_at, user.timezone)
            )

        return {"saved": _exercise_view(exercise, zone), "day": day}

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
            sleep = self._services(session).sleep

            wake_day = ended.date()
            previous = await sleep.night_of(user, wake_day)
            if previous is not None:
                await sleep.delete_entry(user, previous.entry.id)
                await session.flush()
            try:
                entry = await sleep.record(
                    user,
                    NewSleepEntry(started_at=started, ended_at=ended, quality=quality, notes=notes),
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
            moment = resolve_moment(when, zone, self._now())
            meal = await services.meals.create_meal(
                user,
                NewMeal(
                    meal_type=meal_type or meal_type_at(moment.time()),
                    eaten_at=moment,
                    items=[portion, *(_to_new_item(item) for item in extras)],
                    notes=notes,
                    source=MealSource.PHOTO_AI,
                ),
            )
            day = await self._day(session, user, local_log_date(meal.eaten_at, user.timezone))

        return {
            "saved": _meal_view(meal, zone),
            "type_chosen_by": "you" if meal_type is not None else "time of day",
            "day": day,
        }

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
                met_lookup=(
                    OpenAIMetLookup(self._settings)
                    if self._settings.food_analysis_enabled
                    else None
                ),
                met_cache=RedisMetCache(self._redis) if self._redis is not None else None,
            ),
            activity=DailyActivityService(daily_logs),
            profiles=ProfileService(profiles),
            sleep=SleepService(SQLAlchemySleepRepository(session)),
            recipes=RecipeService(SQLAlchemyRecipeRepository(session)),
        )

    @staticmethod
    async def _user(session: AsyncSession, user_id: UUID) -> User:
        user = await session.get(User, user_id)
        if user is None or user.status is not UserStatus.ACTIVE:
            raise ToolInputError("La cuenta conectada ya no está activa. Vuelve a conectar.")
        return user

    async def _day(self, session: AsyncSession, user: User, log_date: date) -> dict[str, Any]:
        services = self._services(session)
        zone = _zone(user)
        profile = await services.profiles.get_profile(user)
        summary = await summarise_day(
            user, log_date, services.meals, services.exercises, services.activity, profile
        )
        meals = sorted(await services.meals.list_meals(user, log_date), key=lambda m: m.eaten_at)
        exercises = sorted(
            await services.exercises.list_exercises(user, log_date), key=lambda e: e.performed_at
        )
        night = await services.sleep.night_of(user, log_date)
        return _day_view(summary, meals, exercises, night, zone)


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
        "items": [
            f"{item.name} ({_number(item.quantity, '0.01')} {item.unit}, {_number(item.kcal)} kcal)"
            for item in meal.items
        ],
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
    }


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


def _night_view(night: SleptNight, zone: ZoneInfo) -> dict[str, Any]:
    return {
        "id": str(night.entry.id),
        "fell_asleep": _clock(night.entry.started_at, zone),
        "woke_up": _clock(night.entry.ended_at, zone),
        "hours": _number(night.hours, "0.01"),
        "quality": night.entry.quality.value if night.entry.quality is not None else None,
        "notes": night.entry.notes,
    }


def _day_view(
    summary: DailySummaryResponse,
    meals: list[Meal],
    exercises: list[Exercise],
    night: SleptNight | None,
    zone: ZoneInfo,
) -> dict[str, Any]:
    view: dict[str, Any] = {
        "date": summary.log_date.isoformat(),
        "day_is_over": summary.is_complete,
        "eaten": {
            "kcal": _number(summary.total_kcal),
            "protein_g": _number(summary.protein_g),
            "fat_g": _number(summary.fat_g),
            "carbohydrates_g": _number(summary.carbohydrates_g),
            "alcohol_g": _number(summary.alcohol_g) or None,
        },
        "meals": [_meal_view(meal, zone) for meal in meals],
        "exercises": [_exercise_view(exercise, zone) for exercise in exercises],
        "night_before": _night_view(night, zone) if night is not None else None,
        "steps": summary.steps,
        "distance_km": _number(summary.distance_km, "0.01"),
        "device_kcal": _number(summary.device_kcal),
    }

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
    if summary.is_complete:
        # Only a finished day has a deficit; a running one has not spent it all yet.
        view["balance_kcal"] = _number(summary.balance_kcal)
    if summary.daily_target_kcal is not None:
        view["daily_target_kcal"] = _number(summary.daily_target_kcal)
        view["remaining_kcal"] = _number(summary.remaining_kcal)
    return view
