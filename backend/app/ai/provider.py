"""What the app asks of an AI provider, whichever one the person picked.

Every use is the same shape: a system prompt, some text, perhaps a photo, and
JSON back that follows a schema. Keeping it to that one call lets OpenAI,
Anthropic and xAI stand behind the same features.
"""

from dataclasses import dataclass
from typing import Any, Literal, Protocol

ProviderName = Literal["openai", "anthropic", "xai"]
PROVIDERS: tuple[ProviderName, ...] = ("openai", "anthropic", "xai")
PROVIDER_LABELS: dict[ProviderName, str] = {
    "openai": "OpenAI",
    "anthropic": "Anthropic (Claude)",
    "xai": "xAI (Grok)",
}
DEFAULT_MODELS: dict[ProviderName, str] = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-opus-5-5",
    "xai": "grok-4.7",
}

#: Why a request failed, in terms the person can act on.
FailureKind = Literal[
    "auth",  # the key is wrong or revoked
    "no_credit",  # the account has run out of credit
    "rate_limited",  # too many requests for now
    "model",  # the model named does not exist for this key
    "refused",  # the model declined to answer
    "unavailable",  # the provider could not be reached or is overloaded
    "invalid",  # it answered, but not with what was asked for
    "failed",  # anything else
]


class AiProviderError(Exception):
    def __init__(self, kind: FailureKind, provider: ProviderName, detail: str = "") -> None:
        super().__init__(f"{provider}: {kind} {detail}".strip())
        self.kind = kind
        self.provider = provider


@dataclass(frozen=True)
class AiImage:
    content: bytes
    media_type: str


class AiProvider(Protocol):
    name: ProviderName
    model: str

    async def complete_json(
        self,
        *,
        system: str,
        text: str,
        schema_name: str,
        schema: dict[str, Any],
        image: AiImage | None = None,
    ) -> str:
        """The model's answer as a JSON string that follows the schema."""
        ...

    async def check_key(self) -> None:
        """Raise AiProviderError if the key cannot be used; costs no tokens."""
        ...


def label_of(provider: AiProvider) -> str:
    """Names the provider and model together, for logs and cache keys."""
    return f"{provider.name}:{provider.model}"
