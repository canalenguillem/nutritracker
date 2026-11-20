from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import SleepQuality


class SleepEntry(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A night's sleep, filed under the day it ended.

    A night starting on Tuesday and ending on Wednesday is Wednesday's, which is
    the day it affects and the day someone looks at it.
    """

    __tablename__ = "sleep_entries"
    __table_args__ = (Index("ix_sleep_entries_user_id_ended_at", "user_id", "ended_at"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime())
    ended_at: Mapped[datetime] = mapped_column(DateTime())
    quality: Mapped[SleepQuality | None] = mapped_column(
        Enum(SleepQuality, name="sleep_quality", native_enum=False, create_constraint=True),
        nullable=True,
    )
    notes: Mapped[str | None] = mapped_column(Text(), nullable=True)

    # What the watch measured. In bed is started_at to ended_at; these say how
    # much of it was sleep, of which kind, and how the heart and the habit did.
    asleep_minutes: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    light_minutes: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    deep_minutes: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    rem_minutes: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    awake_count: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    awake_minutes: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    hr_avg: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    #: Minutes from the usual time of falling asleep; negative is earlier.
    regularity_offset_min: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    #: The watch's own verdict, as it words it («Buena», «Regular»…).
    device_label: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source: Mapped[str | None] = mapped_column(String(60), nullable=True)
