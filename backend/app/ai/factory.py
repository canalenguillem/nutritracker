from collections.abc import Callable

from app.ai.anthropic_provider import AnthropicProvider
from app.ai.openai_compatible import XAI_BASE_URL, OpenAICompatibleProvider
from app.ai.provider import AiProvider, ProviderName

ProviderBuilder = Callable[[ProviderName, str, str, float], AiProvider]


def build_provider(
    name: ProviderName, api_key: str, model: str, timeout_seconds: float
) -> AiProvider:
    if name == "anthropic":
        return AnthropicProvider(api_key, model, timeout_seconds)
    if name == "xai":
        return OpenAICompatibleProvider(name, api_key, model, timeout_seconds, XAI_BASE_URL)
    return OpenAICompatibleProvider(name, api_key, model, timeout_seconds)
