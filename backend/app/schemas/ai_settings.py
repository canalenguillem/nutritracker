from typing import Literal

from pydantic import BaseModel, Field

ProviderField = Literal["openai", "anthropic", "xai"]
ModelName = Field(default=None, max_length=80, pattern=r"^[A-Za-z0-9._:/-]*$")


class AiProviderStatusResponse(BaseModel):
    provider: ProviderField
    label: str
    has_key: bool
    #: The last four characters, never the key.
    key_hint: str | None
    model: str | None
    default_model: str


class AiSettingsResponse(BaseModel):
    default_provider: ProviderField | None
    #: Who answers now: one of the person's providers, "server", or nobody.
    active: str | None
    active_model: str | None
    server_available: bool
    providers: list[AiProviderStatusResponse]


class AiKeyRequest(BaseModel):
    api_key: str = Field(min_length=10, max_length=400)


class AiModelsRequest(BaseModel):
    openai: str | None = ModelName
    anthropic: str | None = ModelName
    xai: str | None = ModelName


class AiSettingsRequest(BaseModel):
    #: Null goes back to the server's key, if there is one.
    default_provider: ProviderField | None
    models: AiModelsRequest | None = None
