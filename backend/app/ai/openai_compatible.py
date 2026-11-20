"""OpenAI, and xAI's Grok, which serves the same Chat Completions API."""

import base64
import logging
from typing import Any, cast

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    NotFoundError,
    OpenAIError,
    PermissionDeniedError,
    RateLimitError,
)
from openai.types.chat import ChatCompletionMessageParam

from app.ai.provider import AiImage, AiProviderError, FailureKind, ProviderName

logger = logging.getLogger(__name__)

XAI_BASE_URL = "https://api.x.ai/v1"
_CREDIT_WORDS = ("insufficient_quota", "credit", "billing", "quota")


class OpenAICompatibleProvider:
    def __init__(
        self,
        name: ProviderName,
        api_key: str,
        model: str,
        timeout_seconds: float,
        base_url: str | None = None,
    ) -> None:
        self.name: ProviderName = name
        self.model = model
        self._client = AsyncOpenAI(api_key=api_key, timeout=timeout_seconds, base_url=base_url)

    async def complete_json(
        self,
        *,
        system: str,
        text: str,
        schema_name: str,
        schema: dict[str, Any],
        image: AiImage | None = None,
    ) -> str:
        content: list[dict[str, Any]] = [{"type": "text", "text": text}]
        if image is not None:
            encoded = base64.b64encode(image.content).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{image.media_type};base64,{encoded}",
                        "detail": "high",
                    },
                }
            )
        messages = [
            {"role": "system", "content": system},
            cast(ChatCompletionMessageParam, {"role": "user", "content": content}),
        ]
        try:
            completion = await self._client.chat.completions.create(
                model=self.model,
                messages=cast(list[ChatCompletionMessageParam], messages),
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": schema_name, "schema": schema, "strict": True},
                },
            )
        except OpenAIError as error:
            raise self._failure(error) from error

        if not completion.choices:
            raise AiProviderError("invalid", self.name, "no choices")
        choice = completion.choices[0]
        if choice.message.refusal:
            raise AiProviderError("refused", self.name, choice.message.refusal[:200])
        if not choice.message.content:
            raise AiProviderError("invalid", self.name, "empty body")
        return choice.message.content

    async def check_key(self) -> None:
        try:
            await self._client.models.list()
        except OpenAIError as error:
            raise self._failure(error) from error

    def _failure(self, error: OpenAIError) -> AiProviderError:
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


def _kind_of(error: OpenAIError) -> FailureKind:
    said = str(error).lower()
    if isinstance(error, AuthenticationError):
        return "auth"
    if isinstance(error, (RateLimitError, PermissionDeniedError)) and any(
        word in said for word in _CREDIT_WORDS
    ):
        # OpenAI says so with a 429, xAI with a 403.
        return "no_credit"
    if isinstance(error, RateLimitError):
        return "rate_limited"
    if isinstance(error, PermissionDeniedError):
        return "auth"
    if isinstance(error, NotFoundError):
        return "model"
    if isinstance(error, (APIConnectionError, APITimeoutError)):
        return "unavailable"
    if isinstance(error, APIStatusError) and error.status_code >= 500:
        return "unavailable"
    return "failed"
