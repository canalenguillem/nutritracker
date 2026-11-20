from uuid import UUID

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class UserAiSettings(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Which AI provider a person uses, with their own keys, encrypted."""

    __tablename__ = "user_ai_settings"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True
    )
    #: "openai", "anthropic" or "xai"; nothing means the server's own key, if any.
    default_provider: Mapped[str | None] = mapped_column(String(16), nullable=True)
    openai_key: Mapped[str | None] = mapped_column(Text(), nullable=True)
    anthropic_key: Mapped[str | None] = mapped_column(Text(), nullable=True)
    xai_key: Mapped[str | None] = mapped_column(Text(), nullable=True)
    #: Empty means each provider's default model.
    openai_model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    anthropic_model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    xai_model: Mapped[str | None] = mapped_column(String(80), nullable=True)
