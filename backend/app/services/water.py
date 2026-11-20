from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.water import WaterEntry
from app.services.daily_logs import end_of_day, naive_utc


class WaterEntryNotFoundError(Exception):
    pass


class WaterService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(self, user_id: UUID, drunk_at: datetime, ml: int) -> WaterEntry:
        entry = WaterEntry(user_id=user_id, drunk_at=naive_utc(drunk_at), ml=ml)
        self._session.add(entry)
        await self._session.flush()
        return entry

    async def on(self, user_id: UUID, log_date: date, timezone_name: str) -> list[WaterEntry]:
        """What was drunk between that day's local midnights."""
        end = end_of_day(log_date, timezone_name)
        start = end_of_day(log_date - timedelta(days=1), timezone_name)
        statement = (
            select(WaterEntry)
            .where(
                WaterEntry.user_id == user_id,
                WaterEntry.drunk_at >= start,
                WaterEntry.drunk_at < end,
            )
            .order_by(WaterEntry.drunk_at)
        )
        return list(await self._session.scalars(statement))

    async def delete(self, user_id: UUID, entry_id: UUID) -> WaterEntry:
        entry: WaterEntry | None = await self._session.scalar(
            select(WaterEntry).where(WaterEntry.id == entry_id, WaterEntry.user_id == user_id)
        )
        if entry is None:
            raise WaterEntryNotFoundError(str(entry_id))
        await self._session.delete(entry)
        await self._session.flush()
        return entry
