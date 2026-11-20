"""What the connector records that the web only reads: incidents and water.

Reading and deleting go through the same services the connector uses, so the
web never has its own idea of how they are kept.
"""

from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, field_serializer

from app.api.deps import CurrentUserDependency, SessionDependency
from app.models.base import utc_now
from app.models.enums import EventType
from app.services.daily_logs import local_log_date
from app.services.events import EventNotFoundError, EventService
from app.services.water import WaterService

router = APIRouter(tags=["day"])

DayQuery = Annotated[date | None, Query(alias="date")]


class DayEventResponse(BaseModel):
    id: UUID
    log_date: date
    occurred_at: datetime | None
    type: EventType
    severity: int | None
    body_part: str | None
    notes: str | None

    @field_serializer("occurred_at")
    def serialize_occurred_at(self, moment: datetime | None) -> datetime | None:
        return moment.replace(tzinfo=UTC) if moment is not None else None


class WaterEntryResponse(BaseModel):
    id: UUID
    drunk_at: datetime
    ml: int

    @field_serializer("drunk_at")
    def serialize_drunk_at(self, moment: datetime) -> datetime:
        return moment.replace(tzinfo=UTC)


class DayWaterResponse(BaseModel):
    log_date: date
    total_ml: int
    entries: list[WaterEntryResponse]


@router.get("/events", response_model=list[DayEventResponse])
async def list_events(
    user: CurrentUserDependency, session: SessionDependency, day: DayQuery = None
) -> list[DayEventResponse]:
    log_date = day or local_log_date(utc_now(), user.timezone)
    events = await EventService(session).on(user.id, log_date)
    return [
        DayEventResponse(
            id=event.id,
            log_date=event.log_date,
            occurred_at=event.occurred_at,
            type=event.type,
            severity=event.severity,
            body_part=event.body_part,
            notes=event.notes,
        )
        for event in events
    ]


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(
    event_id: UUID, user: CurrentUserDependency, session: SessionDependency
) -> None:
    try:
        await EventService(session).delete(user.id, event_id)
    except EventNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="This incident does not exist."
        ) from error


@router.get("/water", response_model=DayWaterResponse)
async def read_water(
    user: CurrentUserDependency, session: SessionDependency, day: DayQuery = None
) -> DayWaterResponse:
    log_date = day or local_log_date(utc_now(), user.timezone)
    entries = await WaterService(session).on(user.id, log_date, user.timezone)
    return DayWaterResponse(
        log_date=log_date,
        total_ml=sum(entry.ml for entry in entries),
        entries=[
            WaterEntryResponse(id=entry.id, drunk_at=entry.drunk_at, ml=entry.ml)
            for entry in entries
        ],
    )
