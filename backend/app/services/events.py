from datetime import date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import EventType
from app.models.event import DayEvent
from app.services.daily_logs import naive_utc


class EventNotFoundError(Exception):
    pass


class EventService:
    """The day's incidents. Small enough not to need a repository of its own."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(
        self,
        user_id: UUID,
        log_date: date,
        event_type: EventType,
        occurred_at: datetime | None,
        severity: int | None,
        body_part: str | None,
        notes: str | None,
    ) -> DayEvent:
        event = DayEvent(
            user_id=user_id,
            log_date=log_date,
            occurred_at=naive_utc(occurred_at) if occurred_at is not None else None,
            type=event_type,
            severity=severity,
            body_part=(body_part or "").strip() or None,
            notes=(notes or "").strip() or None,
        )
        self._session.add(event)
        await self._session.flush()
        return event

    async def on(self, user_id: UUID, log_date: date) -> list[DayEvent]:
        statement = (
            select(DayEvent)
            .where(DayEvent.user_id == user_id, DayEvent.log_date == log_date)
            # Those without a time go last, after the ones that have one.
            .order_by(DayEvent.occurred_at.is_(None), DayEvent.occurred_at, DayEvent.created_at)
        )
        return list(await self._session.scalars(statement))

    async def delete(self, user_id: UUID, event_id: UUID) -> DayEvent:
        event: DayEvent | None = await self._session.scalar(
            select(DayEvent).where(DayEvent.id == event_id, DayEvent.user_id == user_id)
        )
        if event is None:
            raise EventNotFoundError(str(event_id))
        await self._session.delete(event)
        await self._session.flush()
        return event
