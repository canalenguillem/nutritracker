"""Whether everything eaten on a day was recorded.

A day with only the dinner written down is not a 2,000 kcal deficit, it is a
gap in the diary. Telling the two apart keeps both the day's balance and any
average over several days honest.
"""

from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.models.enums import MealType
from app.models.meal import DailyLog, Meal
from app.models.user import User
from app.repositories.daily_logs import DailyLogRepository

#: A finished day counts as complete on its own with lunch, dinner and this many meals.
MEALS_FOR_A_FULL_DAY = 3

StatusSource = Literal["auto", "user"]


@dataclass(frozen=True)
class DayStatus:
    #: None while the day is still running and nobody has said otherwise.
    complete: bool | None
    source: StatusSource
    note: str | None = None


def judge_day(
    meals: list[Meal], log_date: date, today: date, daily_log: DailyLog | None
) -> DayStatus:
    """What the person said about the day, or a judgement from its meals."""
    note = daily_log.status_note if daily_log is not None else None
    if daily_log is not None and daily_log.complete is not None:
        return DayStatus(complete=daily_log.complete, source="user", note=note)

    if log_date >= today:
        return DayStatus(complete=None, source="auto", note=note)

    kinds = {meal.meal_type for meal in meals}
    looks_full = (
        MealType.LUNCH in kinds and MealType.DINNER in kinds and len(meals) >= MEALS_FOR_A_FULL_DAY
    )
    return DayStatus(complete=looks_full, source="auto", note=note)


class DayStatusService:
    def __init__(self, daily_logs: DailyLogRepository) -> None:
        self._daily_logs = daily_logs

    async def mark(self, user: User, log_date: date, complete: bool, note: str | None) -> None:
        """Say whether the day is complete; this always wins over the judgement from meals."""
        daily_log = await self._daily_logs.get_by_date(user.id, log_date)
        if daily_log is None:
            daily_log = await self._daily_logs.add(DailyLog(user_id=user.id, log_date=log_date))
        daily_log.complete = complete
        daily_log.status_note = (note or "").strip()[:500] or None

    async def of(self, user: User, log_date: date, meals: list[Meal], today: date) -> DayStatus:
        daily_log = await self._daily_logs.get_by_date(user.id, log_date)
        return judge_day(meals, log_date, today, daily_log)
