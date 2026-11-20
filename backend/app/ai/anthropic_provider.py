"""Claude, through the Anthropic SDK."""

import base64
import logging
from typing import Any

import anthropic

from app.ai.provider import AiImage, AiProviderError, FailureKind, ProviderName

logger = logging.getLogger(__name__)

# Answers here are a few kilobytes of JSON; this leaves room for thinking too.
MAX_TOKENS = 16_000
#: Models that take server-side fallbacks: a request one of them declines is
#: run again on another model within the same call, instead of just stopping.
FALLBACK_MODELS = frozenset(
    {
        "claude-fable-5-2",
        "claude-fable-5-1",
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-sonnet-5-5",
    }
)
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider:
    def __init__(self, api_key: str, model: str, timeout_seconds: float) -> None:
        self.name: ProviderName = "anthropic"
        self.model = model
        self._client = anthropic.AsyncAnthropic(api_key=api_key, timeout=timeout_seconds)

    async def complete_json(
        self,
        *,
        system: str,
        text: str,
        schema_name: str,
        schema: dict[str, Any],
        image: AiImage | None = None,
    ) -> str:
        content: list[dict[str, Any]] = []
        if image is not None:
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": image.media_type,
                        "data": base64.standard_b64encode(image.content).decode("ascii"),
                    },
                }
            )
        content.append({"type": "text", "text": text})
        request: dict[str, Any] = {
            "model": self.model,
            "max_tokens": MAX_TOKENS,
            "system": system,
            "messages": [{"role": "user", "content": content}],
            # The schema is the contract the app parses; the name is OpenAI's idea.
            "output_config": {"format": {"type": "json_schema", "schema": schema}},
        }

        try:
            if self.model in FALLBACK_MODELS:
                response: Any = await self._client.beta.messages.create(
                    **request, betas=[FALLBACK_BETA], fallbacks="default"
                )
            else:
                response = await self._client.messages.create(**request)
        except anthropic.AnthropicError as error:
            raise self._failure(error) from error

        if response.stop_reason == "refusal":
            raise AiProviderError("refused", self.name, schema_name)
        if response.stop_reason == "max_tokens":
            raise AiProviderError("invalid", self.name, "cut off at max_tokens")
        answer = next((block.text for block in response.content if block.type == "text"), "")
        if not answer:
            raise AiProviderError("invalid", self.name, "empty body")
        return str(answer)

    async def check_key(self) -> None:
        try:
            await self._client.models.list(limit=1)
        except anthropic.AnthropicError as error:
            raise self._failure(error) from error

    def _failure(self, error: anthropic.AnthropicError) -> AiProviderError:
        kind = _kind_of(error)
        logger.warning(
            "ai_request_failed",
            extra={
                "provider": self.name,
                "model": self.model,
                "error_type": type(error).__name__,
                "kind": kind,
            },
        )
        return AiProviderError(kind, self.name, type(error).__name__)


def _kind_of(error: anthropic.AnthropicError) -> FailureKind:
    if isinstance(error, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return "auth"
    if isinstance(error, anthropic.RateLimitError):
        return "rate_limited"
    if isinstance(error, anthropic.NotFoundError):
        return "model"
    if isinstance(error, (anthropic.APIConnectionError, anthropic.APITimeoutError)):
        return "unavailable"
    if isinstance(error, anthropic.APIStatusError):
        if error.type == "billing_error":
            return "no_credit"
        if error.status_code >= 500:
            return "unavailable"
    return "failed"
