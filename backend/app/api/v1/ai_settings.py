"""The AI provider each person uses, and their own keys for it."""

from uuid import UUID

from fastapi import APIRouter, status

from app.ai.provider import ProviderName
from app.api.deps import AiSettingsServiceDependency, CurrentUserDependency
from app.core.errors import ApiError
from app.schemas.ai_settings import (
    AiKeyRequest,
    AiProviderStatusResponse,
    AiSettingsRequest,
    AiSettingsResponse,
    ProviderField,
)
from app.services.ai_settings import (
    AiKeyRejectedError,
    AiSettingsService,
    AiSettingsView,
    NoKeyForProviderError,
)

router = APIRouter(prefix="/ai-settings", tags=["ai"])

_REJECTIONS = {
    "auth": ("AI_KEY_REJECTED", "The provider does not accept this key."),
    "no_credit": ("AI_NO_CREDIT", "The key works, but the account has no credit left."),
    "unavailable": ("AI_UNAVAILABLE", "The provider could not be reached to check the key."),
    "rate_limited": ("AI_RATE_LIMITED", "The provider is limiting requests. Try again soon."),
}


@router.get("", response_model=AiSettingsResponse)
async def read_ai_settings(
    user: CurrentUserDependency, ai: AiSettingsServiceDependency
) -> AiSettingsResponse:
    return await _response(ai, user.id)


@router.put("", response_model=AiSettingsResponse)
async def update_ai_settings(
    payload: AiSettingsRequest, user: CurrentUserDependency, ai: AiSettingsServiceDependency
) -> AiSettingsResponse:
    models: dict[ProviderName, str | None] = {}
    if payload.models is not None:
        models = {
            "openai": payload.models.openai,
            "anthropic": payload.models.anthropic,
            "xai": payload.models.xai,
        }
    try:
        await ai.choose(user.id, payload.default_provider, models)
    except NoKeyForProviderError as error:
        raise ApiError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="AI_KEY_MISSING",
            detail="Save a key for that provider before making it the default.",
        ) from error
    return await _response(ai, user.id)


@router.put("/keys/{provider}", response_model=AiSettingsResponse)
async def save_ai_key(
    provider: ProviderField,
    payload: AiKeyRequest,
    user: CurrentUserDependency,
    ai: AiSettingsServiceDependency,
) -> AiSettingsResponse:
    """Check the key with the provider, then keep it encrypted. It is never sent back."""
    try:
        await ai.save_key(user.id, provider, payload.api_key)
    except AiKeyRejectedError as error:
        code, detail = _REJECTIONS.get(
            error.kind, ("AI_KEY_REJECTED", "The provider does not accept this key.")
        )
        raise ApiError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, code=code, detail=detail
        ) from error
    return await _response(ai, user.id)


@router.delete("/keys/{provider}", response_model=AiSettingsResponse)
async def delete_ai_key(
    provider: ProviderField, user: CurrentUserDependency, ai: AiSettingsServiceDependency
) -> AiSettingsResponse:
    await ai.remove_key(user.id, provider)
    return await _response(ai, user.id)


async def _response(ai: AiSettingsService, user_id: UUID) -> AiSettingsResponse:
    view: AiSettingsView = await ai.view(user_id)
    return AiSettingsResponse(
        default_provider=view.default_provider,
        active=view.active,
        active_model=view.active_model,
        server_available=view.server_available,
        providers=[
            AiProviderStatusResponse(
                provider=provider_status.provider,
                label=provider_status.label,
                has_key=provider_status.has_key,
                key_hint=provider_status.key_hint,
                model=provider_status.model,
                default_model=provider_status.default_model,
            )
            for provider_status in view.providers
        ],
    )
