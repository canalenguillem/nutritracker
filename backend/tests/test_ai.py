"""Choosing an AI provider, keeping its key safe, and saying why it failed."""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import openai
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from support import build_settings

from app.ai import anthropic_provider, openai_compatible
from app.ai.anthropic_provider import AnthropicProvider
from app.ai.keys import KeyBox, hint_of
from app.ai.openai_compatible import OpenAICompatibleProvider
from app.ai.provider import AiImage, AiProviderError, ProviderName
from app.api.deps import SessionDependency, SettingsDependency, get_ai_settings_service
from app.main import create_app
from app.models.ai_settings import UserAiSettings
from app.models.base import Base
from app.services.ai_settings import (
    AiKeyRejectedError,
    AiSettingsService,
    NoKeyForProviderError,
)

GOOD_KEY = "sk-good-key-0001-abcd"
SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["ok"],
    "properties": {"ok": {"type": "boolean"}},
}


# ---------------------------------------------------------------------- fakes
@dataclass
class FakeProvider:
    """Answers whatever it is told, and fails the way it is told to."""

    name: ProviderName
    model: str
    api_key: str
    answer: str = "{}"
    fails_with: str | None = None
    asked: list[dict[str, Any]] = field(default_factory=list)

    async def complete_json(self, **request: Any) -> str:
        self.asked.append(request)
        if self.fails_with is not None:
            raise AiProviderError(self.fails_with, self.name)  # type: ignore[arg-type]
        return self.answer

    async def check_key(self) -> None:
        if self.api_key != GOOD_KEY:
            raise AiProviderError("auth", self.name)


@dataclass
class Builder:
    built: list[FakeProvider] = field(default_factory=list)
    fails_with: str | None = None
    answer: str = "{}"

    def __call__(self, name: ProviderName, key: str, model: str, timeout: float) -> FakeProvider:
        provider = FakeProvider(name, model, key, self.answer, self.fails_with)
        self.built.append(provider)
        return provider


@pytest.fixture
async def factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _user(factory: async_sessionmaker[AsyncSession]) -> Any:
    from app.models.user import User

    async with factory() as session:
        user = User(email="a@example.com", display_name="A", timezone="Europe/Madrid")
        session.add(user)
        await session.commit()
        return user.id


# ------------------------------------------------------------------- the keys
def test_a_key_is_sealed_and_opened_but_not_with_another_secret() -> None:
    box = KeyBox(build_settings())
    sealed = box.seal(GOOD_KEY)

    assert GOOD_KEY not in sealed
    assert box.open(sealed) == GOOD_KEY
    assert KeyBox(build_settings(ai_keys_secret="another-secret")).open(sealed) is None
    assert hint_of(GOOD_KEY) == "…abcd"


# -------------------------------------------------------------- the settings
async def test_the_first_key_saved_becomes_the_default_and_is_never_shown(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    user_id = await _user(factory)
    builder = Builder()
    async with factory() as session:
        ai = AiSettingsService(session, build_settings(), builder)
        await ai.save_key(user_id, "anthropic", f"  {GOOD_KEY} ")
        view = await ai.view(user_id)
        stored = await session.get(UserAiSettings, (await ai._row(user_id)).id)  # type: ignore[union-attr]

    assert view.default_provider == "anthropic"
    assert view.active == "anthropic"
    assert view.active_model == "claude-opus-5-5"
    anthropic_status = next(p for p in view.providers if p.provider == "anthropic")
    assert (anthropic_status.has_key, anthropic_status.key_hint) == (True, "…abcd")
    assert stored is not None and GOOD_KEY not in (stored.anthropic_key or "")


async def test_a_key_the_provider_refuses_is_not_saved(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    user_id = await _user(factory)
    async with factory() as session:
        ai = AiSettingsService(session, build_settings(), Builder())
        with pytest.raises(AiKeyRejectedError) as raised:
            await ai.save_key(user_id, "xai", "xai-wrong-key-123")
        view = await ai.view(user_id)

    assert raised.value.kind == "auth"
    assert not any(p.has_key for p in view.providers)
    assert view.active is None


async def test_the_default_needs_a_key_and_falls_back_when_its_key_goes(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    user_id = await _user(factory)
    builder = Builder()
    settings = build_settings(openai_api_key="sk-server", openai_model="gpt-4o-mini")
    async with factory() as session:
        ai = AiSettingsService(session, settings, builder)
        with pytest.raises(NoKeyForProviderError):
            await ai.choose(user_id, "xai", {})
        await ai.save_key(user_id, "openai", GOOD_KEY)
        await ai.save_key(user_id, "xai", GOOD_KEY)
        await ai.choose(user_id, "xai", {"xai": "grok-4.3"})
        chosen = await ai.provider_for(user_id)

        await ai.remove_key(user_id, "xai")
        after_removal = await ai.provider_for(user_id)
        await ai.remove_key(user_id, "openai")
        view = await ai.view(user_id)

    assert chosen is not None and (chosen.name, chosen.model) == ("xai", "grok-4.3")
    assert after_removal is not None and after_removal.api_key == GOOD_KEY  # type: ignore[attr-defined]
    assert view.default_provider is None
    # Nothing of the person's left: the server's own key answers.
    assert (view.active, view.active_model) == ("server", "gpt-4o-mini")


# ------------------------------------------------------- what failures mean
def _openai_error(cls: type[openai.APIStatusError], status: int, body: dict[str, Any]) -> Any:
    response = httpx.Response(status, request=httpx.Request("POST", "https://api.test/v1"))
    return cls(json.dumps(body), response=response, body=body)


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (
            _openai_error(
                openai.RateLimitError,
                429,
                {"error": {"code": "insufficient_quota", "message": "You have no credits"}},
            ),
            "no_credit",
        ),
        (
            _openai_error(
                openai.PermissionDeniedError,
                403,
                {"error": "Your team doesn't have any credits yet."},
            ),
            "no_credit",
        ),
        (_openai_error(openai.RateLimitError, 429, {"error": "slow down"}), "rate_limited"),
        (_openai_error(openai.AuthenticationError, 401, {"error": "bad key"}), "auth"),
        (_openai_error(openai.NotFoundError, 404, {"error": "no model"}), "model"),
        (_openai_error(openai.InternalServerError, 500, {"error": "boom"}), "unavailable"),
    ],
)
def test_openai_and_grok_failures_are_named(error: openai.OpenAIError, kind: str) -> None:
    assert openai_compatible._kind_of(error) == kind


def _anthropic_error(status: int, error_type: str) -> anthropic.APIStatusError:
    import httpx2

    response = httpx2.Response(status, request=httpx2.Request("POST", "https://api.test/v1"))
    body = {"type": "error", "error": {"type": error_type, "message": "x"}}
    return anthropic.APIStatusError("x", response=response, body=body)


def test_claude_failures_are_named() -> None:
    assert anthropic_provider._kind_of(_anthropic_error(402, "billing_error")) == "no_credit"
    assert anthropic_provider._kind_of(_anthropic_error(529, "overloaded_error")) == "unavailable"


# --------------------------------------------------------- the providers' calls
class _Recorder:
    def __init__(self, response: Any) -> None:
        self.calls: list[dict[str, Any]] = []
        self._response = response

    async def create(self, **request: Any) -> Any:
        self.calls.append(request)
        return self._response


def _claude(model: str, response: Any) -> tuple[AnthropicProvider, _Recorder, _Recorder]:
    provider = AnthropicProvider("sk-ant-test", model, 30)
    plain, beta = _Recorder(response), _Recorder(response)
    provider._client = SimpleNamespace(  # type: ignore[assignment]
        messages=plain, beta=SimpleNamespace(messages=beta)
    )
    return provider, plain, beta


async def test_claude_is_asked_for_json_with_the_photo_first_and_fallbacks_on() -> None:
    answer = SimpleNamespace(
        stop_reason="end_turn", content=[SimpleNamespace(type="text", text='{"ok": true}')]
    )
    provider, plain, beta = _claude("claude-opus-5-5", answer)

    content = await provider.complete_json(
        system="sys",
        text="¿Qué es?",
        schema_name="x",
        schema=SCHEMA,
        image=AiImage(b"\x89PNG", "image/png"),
    )

    assert content == '{"ok": true}'
    assert plain.calls == []
    request = beta.calls[0]
    assert request["output_config"] == {"format": {"type": "json_schema", "schema": SCHEMA}}
    assert request["fallbacks"] == "default"
    blocks = request["messages"][0]["content"]
    assert [block["type"] for block in blocks] == ["image", "text"]


async def test_a_claude_model_without_fallbacks_and_a_refusal() -> None:
    refused = SimpleNamespace(stop_reason="refusal", content=[])
    provider, plain, beta = _claude("claude-haiku-5-5", refused)

    with pytest.raises(AiProviderError) as raised:
        await provider.complete_json(system="s", text="t", schema_name="x", schema=SCHEMA)

    assert raised.value.kind == "refused"
    assert beta.calls == [] and "fallbacks" not in plain.calls[0]


async def test_grok_goes_to_xai_with_a_strict_schema() -> None:
    provider = OpenAICompatibleProvider(
        "xai", "xai-key", "grok-4.7", 30, openai_compatible.XAI_BASE_URL
    )
    completions = _Recorder(
        SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(refusal=None, content="{}"))]
        )
    )
    assert str(provider._client.base_url).startswith("https://api.x.ai/v1")
    provider._client = SimpleNamespace(  # type: ignore[assignment]
        chat=SimpleNamespace(completions=completions)
    )

    await provider.complete_json(system="s", text="t", schema_name="met_value", schema=SCHEMA)

    request = completions.calls[0]
    assert request["model"] == "grok-4.7"
    assert request["response_format"]["json_schema"] == {
        "name": "met_value",
        "schema": SCHEMA,
        "strict": True,
    }


# ------------------------------------------------------------------ the API
@pytest.fixture
async def application() -> AsyncIterator[FastAPI]:
    application = create_app(build_settings())
    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    application.state.session_factory = async_sessionmaker(engine, expire_on_commit=False)
    yield application
    await engine.dispose()


@pytest.fixture
async def client(application: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://testserver"
    ) as client:
        yield client


def use_builder(application: FastAPI, builder: Builder) -> None:
    def dependency(session: SessionDependency, settings: SettingsDependency) -> AiSettingsService:
        return AiSettingsService(session, settings, builder)

    application.dependency_overrides[get_ai_settings_service] = dependency


async def sign_up(client: AsyncClient) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "me@example.com", "display_name": "Yo", "password": "secret-password"},
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def test_keys_are_saved_through_the_api_and_never_sent_back(
    client: AsyncClient, application: FastAPI
) -> None:
    use_builder(application, Builder())
    headers = await sign_up(client)

    empty = await client.get("/api/v1/ai-settings", headers=headers)
    rejected = await client.put(
        "/api/v1/ai-settings/keys/anthropic", json={"api_key": "sk-ant-bad-key"}, headers=headers
    )
    saved = await client.put(
        "/api/v1/ai-settings/keys/anthropic", json={"api_key": GOOD_KEY}, headers=headers
    )
    no_key = await client.put(
        "/api/v1/ai-settings", json={"default_provider": "xai"}, headers=headers
    )
    model = await client.put(
        "/api/v1/ai-settings",
        json={"default_provider": "anthropic", "models": {"anthropic": "claude-sonnet-5-5"}},
        headers=headers,
    )

    assert empty.json()["active"] is None
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "AI_KEY_REJECTED"
    assert saved.status_code == 200
    assert GOOD_KEY not in saved.text
    assert saved.json()["active"] == "anthropic"
    assert no_key.json()["error"]["code"] == "AI_KEY_MISSING"
    assert model.json()["active_model"] == "claude-sonnet-5-5"


async def test_a_week_summary_without_credit_says_so(
    client: AsyncClient, application: FastAPI
) -> None:
    builder = Builder(fails_with="no_credit")
    use_builder(application, builder)
    headers = await sign_up(client)
    await client.put("/api/v1/ai-settings/keys/xai", json={"api_key": GOOD_KEY}, headers=headers)
    await client.post(
        "/api/v1/meals",
        json={
            "meal_type": "lunch",
            "eaten_at": datetime(2026, 11, 10, 13, 0, tzinfo=UTC).isoformat(),
            "items": [
                {
                    "name": "Lentejas",
                    "quantity": "300",
                    "unit": "g",
                    "kcal": "360",
                    "protein_g": "24",
                    "fat_g": "6",
                    "carbohydrates_g": "54",
                }
            ],
        },
        headers=headers,
    )

    response = await client.post(
        "/api/v1/weeks/review", params={"week": "2026-11-09"}, headers=headers
    )

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "AI_NO_CREDIT"
    assert builder.built[-1].name == "xai"


async def test_without_any_provider_the_estimator_says_what_to_do(
    client: AsyncClient, application: FastAPI
) -> None:
    use_builder(application, Builder())
    headers = await sign_up(client)

    response = await client.post(
        "/api/v1/meals/describe", data={"description": "café"}, headers=headers
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "AI_NOT_CONFIGURED"
