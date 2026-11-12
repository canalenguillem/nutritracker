from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.meal import DailyLog
from app.models.user import User
from app.repositories.daily_logs import DailyLogRepository


@dataclass(frozen=True)
class DayActivity:
    steps: int | None = None
    distance_km: Decimal | None = None
    device_kcal: Decimal | None = None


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
