from datetime import date
from decimal import Decimal

from app.models.base import utc_now
from app.models.user import User, UserProfile
from app.schemas.meals import DailySummaryResponse
from app.services.daily_activity import DailyActivityService, split_steps
from app.services.daily_logs import local_log_date
from app.services.energy import energy_balance
from app.services.exercises import ExerciseService
from app.services.meals import MealService


async def summarise_day(
    user: User,
    day: date,
    service: MealService,
    exercises: ExerciseService,
    activity: DailyActivityService,
    profile: UserProfile,
) -> DailySummaryResponse:
    """One day read whole: food, training, steps, fasting and the balance."""
    summary = await service.daily_totals(user, day)
    performed = await exercises.list_exercises(user, day)
    burned = sum((exercise.counted_calories for exercise in performed), Decimal("0.00"))
    fasting = await service.fasting_window(user, day, utc_now())
    moved = await activity.on(user, day)
    steps = split_steps(moved.steps, performed)

    balance = energy_balance(
        consumed_kcal=summary.totals.kcal,
        exercise_kcal=burned,
        daily_target_kcal=profile.daily_calorie_target,
        exercise_minutes=sum(exercise.minutes_with_resting for exercise in performed),
        weight_kg=profile.current_weight_kg,
        height_cm=profile.height_cm,
        birth_date=profile.birth_date,
        biological_sex=profile.biological_sex,
        activity_level=profile.activity_level,
        today=day,
        steps=steps.for_daily_living,
    )

    return DailySummaryResponse(
        log_date=summary.log_date,
        meal_count=summary.meal_count,
        total_kcal=summary.totals.kcal,
        protein_g=summary.totals.protein_g,
        fat_g=summary.totals.fat_g,
        carbohydrates_g=summary.totals.carbohydrates_g,
        alcohol_g=summary.totals.alcohol_g,
        exercise_kcal=burned,
        exercise_count=len(performed),
        net_kcal=summary.totals.kcal - burned,
        fasting_hours=fasting.hours,
        fasting_started_at=fasting.started_at,
        fasting_ended_at=fasting.ended_at,
        fasting_ongoing=fasting.ongoing,
        balance_status=balance.status,
        resting_kcal=balance.resting_kcal,
        living_kcal=balance.living_kcal,
        exercise_above_resting_kcal=balance.exercise_above_resting_kcal,
        total_expenditure_kcal=balance.total_expenditure_kcal,
        balance_kcal=balance.balance_kcal,
        daily_target_kcal=balance.daily_target_kcal,
        remaining_kcal=balance.remaining_kcal,
        living_source=balance.living_source,
        steps=moved.steps,
        steps_in_training=steps.in_training,
        steps_for_daily_living=steps.for_daily_living,
        steps_warning=steps.warning,
        distance_km=moved.distance_km,
        device_kcal=moved.device_kcal,
        is_complete=day < local_log_date(utc_now(), user.timezone),
    )
