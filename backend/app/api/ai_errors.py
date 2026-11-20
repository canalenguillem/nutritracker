"""Why an AI request failed, told so the person can do something about it."""

from fastapi import status

from app.core.errors import ApiError

_FAILURES: dict[str, tuple[int, str, str]] = {
    "auth": (
        status.HTTP_502_BAD_GATEWAY,
        "AI_KEY_REJECTED",
        "The AI provider rejected the API key. Check it in your profile.",
    ),
    "no_credit": (
        status.HTTP_502_BAD_GATEWAY,
        "AI_NO_CREDIT",
        "The AI provider account has no credit left.",
    ),
    "rate_limited": (
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "AI_RATE_LIMITED",
        "The AI provider is limiting requests. Try again in a minute.",
    ),
    "model": (
        status.HTTP_502_BAD_GATEWAY,
        "AI_MODEL_NOT_FOUND",
        "The AI provider does not know the model chosen. Check it in your profile.",
    ),
    "refused": (
        status.HTTP_502_BAD_GATEWAY,
        "AI_REFUSED",
        "The AI declined to answer this request.",
    ),
    "unavailable": (
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "AI_UNAVAILABLE",
        "The AI provider could not be reached. Try again later.",
    ),
}


def ai_failure(kind: str, code: str, detail: str) -> ApiError:
    """The error for a failure of this kind; code and detail cover the rest."""
    status_code, named_code, named_detail = _FAILURES.get(
        kind, (status.HTTP_502_BAD_GATEWAY, code, detail)
    )
    return ApiError(status_code=status_code, code=named_code, detail=named_detail)


def ai_not_configured() -> ApiError:
    return ApiError(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        code="AI_NOT_CONFIGURED",
        detail="No AI provider is set up. Add an API key in your profile.",
    )
