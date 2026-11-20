from datetime import date, datetime
from uuid import UUID

from sqlalchemy import Date, DateTime, Enum, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import EventType


class DayEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A cramp, a waking in the night, a pain: kept on the day it happened."""

    __tablename__ = "day_events"
    __table_args__ = (Index("ix_day_events_user_id_log_date", "user_id", "log_date"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    log_date: Mapped[date] = mapped_column(Date())
    #: When it happened, if known; the day alone is enough to keep it.
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    type: Mapped[EventType] = mapped_column(
        Enum(EventType, name="event_type", native_enum=False, create_constraint=True)
    )
    #: 1 (mild) to 5 (severe).
    severity: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    body_part: Mapped[str | None] = mapped_column(String(80), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text(), nullable=True)
