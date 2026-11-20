from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class WaterEntry(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A glass or a bottle of water, filed under the day it was drunk."""

    __tablename__ = "water_entries"
    __table_args__ = (Index("ix_water_entries_user_id_drunk_at", "user_id", "drunk_at"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    drunk_at: Mapped[datetime] = mapped_column(DateTime())
    ml: Mapped[int] = mapped_column(Integer())
