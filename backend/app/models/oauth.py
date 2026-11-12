from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class OAuthClient(Base, TimestampMixin):
    """A client that registered itself to reach the MCP connector, such as claude.ai."""

    __tablename__ = "oauth_clients"

    client_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    #: The client's registration as the MCP SDK describes it, in JSON.
    info: Mapped[str] = mapped_column(Text())


class OAuthGrant(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """An authorisation code, access token or refresh token, kept only as a hash."""

    __tablename__ = "oauth_grants"

    kind: Mapped[str] = mapped_column(String(10))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    client_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    #: Scopes, redirect URI and PKCE challenge, in JSON.
    data: Mapped[str] = mapped_column(Text())
    #: Ties an access token to the refresh token issued with it, so both go together.
    family: Mapped[str] = mapped_column(String(32), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime())
