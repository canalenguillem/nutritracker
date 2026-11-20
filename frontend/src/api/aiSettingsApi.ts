import { aiSettingsResponseSchema } from "../schemas/aiSettingsSchema";
import type { AiProviderName, AiSettings } from "../types/ai";
import { httpClient } from "./httpClient";

/** Saving a key asks the provider whether it works, which can take a moment. */
const KEY_CHECK_TIMEOUT_MS = 30_000;
/** A provider that thinks before answering can take well over the usual limit. */
export const AI_REQUEST_TIMEOUT_MS = 120_000;

const toSettings = (data: unknown): AiSettings => {
  const response = aiSettingsResponseSchema.parse(data);
  return {
    defaultProvider: response.default_provider,
    active: response.active,
    activeModel: response.active_model,
    serverAvailable: response.server_available,
    providers: response.providers.map((provider) => ({
      provider: provider.provider,
      label: provider.label,
      hasKey: provider.has_key,
      keyHint: provider.key_hint,
      model: provider.model,
      defaultModel: provider.default_model,
    })),
  };
};

export const getAiSettings = async (): Promise<AiSettings> =>
  toSettings((await httpClient.get<unknown>("/ai-settings")).data);

export const saveAiKey = async ({
  provider,
  apiKey,
}: {
  readonly provider: AiProviderName;
  readonly apiKey: string;
}): Promise<AiSettings> =>
  toSettings(
    (
      await httpClient.put<unknown>(
        `/ai-settings/keys/${provider}`,
        { api_key: apiKey },
        { timeout: KEY_CHECK_TIMEOUT_MS },
      )
    ).data,
  );

export const deleteAiKey = async (provider: AiProviderName): Promise<AiSettings> =>
  toSettings((await httpClient.delete<unknown>(`/ai-settings/keys/${provider}`)).data);

export const updateAiSettings = async ({
  defaultProvider,
  models,
}: {
  readonly defaultProvider: AiProviderName | null;
  readonly models: Readonly<Record<AiProviderName, string>>;
}): Promise<AiSettings> =>
  toSettings(
    (
      await httpClient.put<unknown>("/ai-settings", {
        default_provider: defaultProvider,
        models: {
          openai: models.openai.trim() || null,
          anthropic: models.anthropic.trim() || null,
          xai: models.xai.trim() || null,
        },
      })
    ).data,
  );
