from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.exercise import Exercise
from app.models.meal import DailyLog
from app.models.user import User
from app.repositories.daily_logs import DailyLogRepository


@dataclass(frozen=True)
class DayActivity:
    steps: int | None = None
    distance_km: Decimal | None = None
    device_kcal: Decimal | None = None


@dataclass(frozen=True)
class StepsSplit:
    """The day's steps, with those taken while training set apart."""

    #: What the watch counted for the whole day, workouts included.
    total: int | None
    in_training: int
    #: What daily living is measured from: the total less the training steps.
    for_daily_living: int | None
    #: Set when the workouts claim more steps than the whole day had.
    warning: str | None = None


def split_steps(day_steps: int | None, exercises: list[Exercise]) -> StepsSplit:
    """Keep the steps of a workout out of daily living.

    The watch counts them in the day's total, and the workout's own calories
    already pay for them; counting them in daily living too would charge the
    same effort twice. Worked out on every read, so it does not matter whether
    the steps or the workout were recorded first, and deleting the workout
    gives its steps back.
    """
    in_training = sum(exercise.steps or 0 for exercise in exercises)
    if day_steps is None:
        return StepsSplit(total=None, in_training=in_training, for_daily_living=None)

    left = day_steps - in_training
    if left >= 0:
        return StepsSplit(total=day_steps, in_training=in_training, for_daily_living=left)
    return StepsSplit(
        total=day_steps,
        in_training=in_training,
        for_daily_living=0,
        warning=(
            f"Los entrenos suman {in_training} pasos y el día entero {day_steps}: la vida diaria "
            "se queda en 0 pasos. Revisa los pasos del día o los de los entrenos."
        ),
    )


class DailyActivityService:
    """What a phone or watch counted over a whole day."""

    def __init__(self, daily_logs: DailyLogRepository) -> None:
        self._daily_logs = daily_logs

    async def record(self, user: User, log_date: date, activity: DayActivity) -> DailyLog:
        """Replace that day's figures: a later reading of the same day supersedes the first."""
        daily_log = await self._daily_logs.get_by_date(user.id, log_date)
        if daily_log is None:
            daily_log = await self._daily_logs.add(DailyLog(user_id=user.id, log_date=log_date))

        daily_log.steps = activity.steps
        daily_log.distance_km = activity.distance_km
        daily_log.device_kcal = activity.device_kcal
        return daily_log

    async def on(self, user: User, log_date: date) -> DayActivity:
        daily_log = await self._daily_logs.get_by_date(user.id, log_date)
        if daily_log is None:
            return DayActivity()

        return DayActivity(
            steps=daily_log.steps,
            distance_km=daily_log.distance_km,
            device_kcal=daily_log.device_kcal,
        )
