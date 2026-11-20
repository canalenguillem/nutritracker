"""Which AI provider each person uses, with keys of their own.

A person may save a key for OpenAI, Anthropic and xAI, and pick one as the
default for everything the app asks an AI: estimating a meal, writing the
week up, and looking up an activity the table does not know. Without a choice
of their own, the server's OpenAI key is used if there is one.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.factory import ProviderBuilder, build_provider
from app.ai.keys import KeyBox, hint_of
from app.ai.provider import (
    DEFAULT_MODELS,
    PROVIDER_LABELS,
    PROVIDERS,
    AiProvider,
    AiProviderError,
    ProviderName,
)
from app.core.config import Settings
from app.models.ai_settings import UserAiSettings


class AiKeyRejectedError(Exception):
    """The provider would not take the key; nothing was saved."""

    def __init__(self, error: AiProviderError) -> None:
        super().__init__(str(error))
        self.kind = error.kind


class NoKeyForProviderError(Exception):
    """A provider was chosen as the default without a key saved for it."""


@dataclass(frozen=True)
class ProviderStatus:
    provider: ProviderName
    label: str
    has_key: bool
    key_hint: str | None
    model: str | None
    default_model: str


@dataclass(frozen=True)
class AiSettingsView:
    default_provider: ProviderName | None
    #: What will actually answer: a provider of the person's, "server", or nothing.
    active: str | None
    active_model: str | None
    server_available: bool
    providers: list[ProviderStatus]


class AiSettingsService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        builder: ProviderBuilder = build_provider,
    ) -> None:
        self._session = session
        self._settings = settings
        self._builder = builder
        self._keys = KeyBox(settings)

    async def view(self, user_id: UUID) -> AiSettingsView:
        row = await self._row(user_id)
        providers = []
        for name in PROVIDERS:
            key = self._keys.open(getattr(row, f"{name}_key")) if row is not None else None
            providers.append(
                ProviderStatus(
                    provider=name,
                    label=PROVIDER_LABELS[name],
                    has_key=key is not None,
                    key_hint=hint_of(key) if key else None,
                    model=getattr(row, f"{name}_model") if row is not None else None,
                    default_model=self._default_model(name),
                )
            )
        active, source = self._resolve(row)
        return AiSettingsView(
            default_provider=_provider_name(row.default_provider if row is not None else None),
            active=None if active is None else active.name if source == "mine" else "server",
            active_model=active.model if active is not None else None,
            server_available=self._server_provider() is not None,
            providers=providers,
        )

    async def save_key(self, user_id: UUID, provider: ProviderName, api_key: str) -> None:
        """Check the key with the provider, then keep it encrypted.

        The first key saved becomes the default, since saving one is a clear
        sign of wanting to use it.
        """
        cleaned = api_key.strip()
        row = await self._row(user_id) or await self._new_row(user_id)
        candidate = self._builder(
            provider, cleaned, self._model_of(row, provider), self._settings.ai_timeout_seconds
        )
        try:
            await candidate.check_key()
        except AiProviderError as error:
            raise AiKeyRejectedError(error) from error

        setattr(row, f"{provider}_key", self._keys.seal(cleaned))
        if row.default_provider is None:
            row.default_provider = provider
        await self._session.flush()

    async def remove_key(self, user_id: UUID, provider: ProviderName) -> None:
        row = await self._row(user_id)
        if row is None:
            return
        setattr(row, f"{provider}_key", None)
        if row.default_provider == provider:
            # Fall to another key of the person's, or back to the server's.
            row.default_provider = next(
                (name for name in PROVIDERS if self._keys.open(getattr(row, f"{name}_key"))),
                None,
            )
        await self._session.flush()

    async def choose(
        self,
        user_id: UUID,
        default_provider: ProviderName | None,
        models: dict[ProviderName, str | None],
    ) -> None:
        row = await self._row(user_id) or await self._new_row(user_id)
        if default_provider is not None and not self._keys.open(
            getattr(row, f"{default_provider}_key")
        ):
            raise NoKeyForProviderError(default_provider)
        row.default_provider = default_provider
        for name, model in models.items():
            setattr(row, f"{name}_model", (model or "").strip() or None)
        await self._session.flush()

    async def provider_for(self, user_id: UUID) -> AiProvider | None:
        """The provider that answers for this person, or nothing if none is set up."""
        provider, _ = self._resolve(await self._row(user_id))
        return provider

    def _resolve(self, row: UserAiSettings | None) -> tuple[AiProvider | None, str | None]:
        chosen = _provider_name(row.default_provider if row is not None else None)
        if row is not None and chosen is not None:
            key = self._keys.open(getattr(row, f"{chosen}_key"))
            if key:
                provider = self._builder(
                    chosen, key, self._model_of(row, chosen), self._settings.ai_timeout_seconds
                )
                return provider, "mine"
        server = self._server_provider()
        return server, "server" if server is not None else None

    # ------------------------------------------------------------------ helpers
    def _server_provider(self) -> AiProvider | None:
        if not self._settings.food_analysis_enabled:
            return None
        return self._builder(
            "openai",
            self._settings.openai_api_key.get_secret_value(),
            self._settings.openai_model,
            self._settings.openai_timeout_seconds,
        )

    def _default_model(self, name: ProviderName) -> str:
        if name == "openai" and self._settings.openai_model:
            return self._settings.openai_model
        return DEFAULT_MODELS[name]

    def _model_of(self, row: UserAiSettings, name: ProviderName) -> str:
        chosen: str | None = getattr(row, f"{name}_model")
        return chosen or self._default_model(name)

    async def _row(self, user_id: UUID) -> UserAiSettings | None:
        row: UserAiSettings | None = await self._session.scalar(
            select(UserAiSettings).where(UserAiSettings.user_id == user_id)
        )
        return row

    async def _new_row(self, user_id: UUID) -> UserAiSettings:
        row = UserAiSettings(user_id=user_id)
        self._session.add(row)
        await self._session.flush()
        return row


def _provider_name(value: str | None) -> ProviderName | None:
    for name in PROVIDERS:
        if value == name:
            return name
    return None
