"""OAuth authorisation server for the MCP connector.

claude.ai registers itself, sends the person to /authorize, which hands them to
the app's own "Conectar con Claude" page. There the person, signed in as usual,
allows the connection; the app issues a code and claude.ai trades it for
tokens at /token. Only hashes of codes and tokens are stored.
"""

import hashlib
import json
import secrets
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    RefreshToken,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.base import utc_now
from app.models.enums import UserStatus
from app.models.oauth import OAuthClient, OAuthGrant
from app.models.user import User

ACCESS_TTL_SECONDS = 3600
REFRESH_TTL = timedelta(days=60)
CODE_TTL = timedelta(minutes=5)
# How long the person has to press «Permitir» on the connect page.
REQUEST_TTL_SECONDS = 900
CONNECT_PAGE = "/conectar-claude"
REQUEST_TYPE = "mcp_authz"


class ConnectRequestError(Exception):
    pass


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _epoch(moment: datetime) -> int:
    return int(moment.replace(tzinfo=UTC).timestamp())


@dataclass(frozen=True)
class ConnectRequest:
    client_name: str
    redirect_host: str


class NutriTrackOAuthProvider:
    def __init__(
        self,
        settings: Settings,
        session_factory: Callable[[], async_sessionmaker[AsyncSession]],
    ) -> None:
        self._settings = settings
        # Looked up on every use, so the app's factory can be swapped (in tests).
        self._session_factory = session_factory

    @asynccontextmanager
    async def _session(self) -> AsyncIterator[AsyncSession]:
        async with self._session_factory()() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise
            else:
                await session.commit()

    # ------------------------------------------------------------------ clients
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        async with self._session() as session:
            client = await session.get(OAuthClient, client_id)
            if client is None:
                return None
            return OAuthClientInformationFull.model_validate_json(client.info)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        if client_info.client_id is None:
            raise ValueError("A registered client needs an id")
        async with self._session() as session:
            await session.merge(
                OAuthClient(client_id=client_info.client_id, info=client_info.model_dump_json())
            )

    # ------------------------------------------------------------------ authorisation
    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        """Send the person to the app's page, carrying the request signed so it cannot be forged."""
        request = jwt.encode(
            {
                "typ": REQUEST_TYPE,
                "client_id": client.client_id,
                "client_name": client.client_name or "",
                "redirect_uri": str(params.redirect_uri),
                "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly,
                "code_challenge": params.code_challenge,
                "state": params.state,
                "scopes": params.scopes or [],
                "resource": params.resource,
                "exp": int(time.time()) + REQUEST_TTL_SECONDS,
            },
            self._secret,
            algorithm="HS256",
        )
        return f"{self._settings.public_url.rstrip('/')}{CONNECT_PAGE}?req={request}"

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        async with self._session() as session:
            grant = await self._grant(session, "code", authorization_code, client.client_id)
            if grant is None:
                return None
            data = json.loads(grant.data)
            return AuthorizationCode(
                code=authorization_code,
                scopes=data["scopes"],
                expires_at=float(_epoch(grant.expires_at)),
                client_id=grant.client_id,
                code_challenge=data["code_challenge"],
                redirect_uri=AnyUrl(data["redirect_uri"]),
                redirect_uri_provided_explicitly=data["redirect_uri_provided_explicitly"],
                resource=data.get("resource"),
                subject=str(grant.user_id),
            )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        async with self._session() as session:
            grant = await self._grant(session, "code", authorization_code.code, client.client_id)
            if grant is not None:
                user_id = grant.user_id
                await session.delete(grant)
                return self._issue(
                    session,
                    grant.client_id,
                    user_id,
                    authorization_code.scopes,
                    authorization_code.resource,
                )
        # Raised outside the session: TokenError is a frozen dataclass, and
        # contextlib cannot attach a traceback to it on the way out, which
        # turned a clean invalid_grant into a 500.
        raise TokenError("invalid_grant", "Unknown or expired code")

    # ------------------------------------------------------------------ tokens
    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        async with self._session() as session:
            grant = await self._grant(session, "refresh", refresh_token, client.client_id)
            if grant is None:
                return None
            data = json.loads(grant.data)
            return RefreshToken(
                token=refresh_token,
                client_id=grant.client_id,
                scopes=data["scopes"],
                expires_at=_epoch(grant.expires_at),
                resource=data.get("resource"),
                subject=str(grant.user_id),
            )

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        async with self._session() as session:
            grant = await self._grant(session, "refresh", refresh_token.token, client.client_id)
            if grant is not None:
                user_id, client_id = grant.user_id, grant.client_id
                # Rotate: the old access and refresh tokens go together.
                await session.execute(delete(OAuthGrant).where(OAuthGrant.family == grant.family))
                return self._issue(
                    session,
                    client_id,
                    user_id,
                    scopes or refresh_token.scopes,
                    refresh_token.resource,
                )
        # Outside the session for the same reason as above. This is the usual
        # path when a client refreshes twice at once: the second must hear
        # invalid_grant, so it signs in again instead of retrying a server error.
        raise TokenError("invalid_grant", "Unknown or expired refresh token")

    async def load_access_token(self, token: str) -> AccessToken | None:
        async with self._session() as session:
            grant = await self._grant(session, "access", token, None)
            if grant is None:
                return None
            user = await session.get(User, grant.user_id)
            if user is None or user.status is not UserStatus.ACTIVE:
                return None
            data = json.loads(grant.data)
            return AccessToken(
                token=token,
                client_id=grant.client_id,
                scopes=data["scopes"],
                expires_at=_epoch(grant.expires_at),
                resource=data.get("resource"),
                subject=str(grant.user_id),
            )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        async with self._session() as session:
            grant = await session.scalar(
                select(OAuthGrant).where(OAuthGrant.token_hash == _hash(token.token))
            )
            if grant is not None:
                await session.execute(delete(OAuthGrant).where(OAuthGrant.family == grant.family))

    async def exchange_identity_assertion(self, client: Any, params: Any) -> OAuthToken:
        raise TokenError("unsupported_grant_type", "Not supported")

    # ------------------------------------------------------------------ the connect page
    def describe_request(self, request: str) -> ConnectRequest:
        data = self._decode(request)
        return ConnectRequest(
            client_name=data.get("client_name") or "El asistente de IA",
            redirect_host=str(data["redirect_uri"]).split("/")[2],
        )

    async def answer_request(self, request: str, user: User, allow: bool) -> str:
        """Where to send the browser back to: claude.ai, with a code or a refusal."""
        data = self._decode(request)
        if not allow:
            return construct_redirect_uri(
                data["redirect_uri"], error="access_denied", state=data.get("state")
            )

        code = secrets.token_urlsafe(32)
        async with self._session() as session:
            if await session.get(OAuthClient, data["client_id"]) is None:
                raise ConnectRequestError("Cliente desconocido. Vuelve a conectar desde Claude.")
            session.add(
                OAuthGrant(
                    kind="code",
                    token_hash=_hash(code),
                    client_id=data["client_id"],
                    user_id=user.id,
                    data=json.dumps(
                        {
                            "scopes": data["scopes"],
                            "code_challenge": data["code_challenge"],
                            "redirect_uri": data["redirect_uri"],
                            "redirect_uri_provided_explicitly": data[
                                "redirect_uri_provided_explicitly"
                            ],
                            "resource": data.get("resource"),
                        }
                    ),
                    family=secrets.token_hex(16),
                    expires_at=utc_now() + CODE_TTL,
                )
            )
        return construct_redirect_uri(data["redirect_uri"], code=code, state=data.get("state"))

    # ------------------------------------------------------------------ helpers
    @property
    def _secret(self) -> str:
        return self._settings.jwt_secret_key.get_secret_value()

    def _decode(self, request: str) -> dict[str, Any]:
        try:
            data: dict[str, Any] = jwt.decode(request, self._secret, algorithms=["HS256"])
        except jwt.PyJWTError as error:
            raise ConnectRequestError(
                "La petición ha caducado. Vuelve a conectar desde Claude."
            ) from error
        if data.get("typ") != REQUEST_TYPE:
            raise ConnectRequestError("Petición no válida.")
        return data

    @staticmethod
    async def _grant(
        session: AsyncSession, kind: str, secret: str, client_id: str | None
    ) -> OAuthGrant | None:
        grant = await session.scalar(
            select(OAuthGrant).where(
                OAuthGrant.token_hash == _hash(secret), OAuthGrant.kind == kind
            )
        )
        if grant is None or (client_id is not None and grant.client_id != client_id):
            return None
        if grant.expires_at < utc_now():
            return None
        return grant

    @staticmethod
    def _issue(
        session: AsyncSession,
        client_id: str,
        user_id: UUID,
        scopes: list[str],
        resource: str | None,
    ) -> OAuthToken:
        family = secrets.token_hex(16)
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        data = json.dumps({"scopes": scopes, "resource": resource})
        now = utc_now()
        session.add_all(
            [
                OAuthGrant(
                    kind="access",
                    token_hash=_hash(access),
                    client_id=client_id,
                    user_id=user_id,
                    data=data,
                    family=family,
                    expires_at=now + timedelta(seconds=ACCESS_TTL_SECONDS),
                ),
                OAuthGrant(
                    kind="refresh",
                    token_hash=_hash(refresh),
                    client_id=client_id,
                    user_id=user_id,
                    data=data,
                    family=family,
                    expires_at=now + REFRESH_TTL,
                ),
            ]
        )
        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=ACCESS_TTL_SECONDS,
            refresh_token=refresh,
            scope=" ".join(scopes) if scopes else None,
        )
