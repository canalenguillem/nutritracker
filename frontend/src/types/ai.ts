export type AiProviderName = "openai" | "anthropic" | "xai";

export interface AiProviderStatus {
  readonly provider: AiProviderName;
  readonly label: string;
  readonly hasKey: boolean;
  readonly keyHint: string | null;
  readonly model: string | null;
  readonly defaultModel: string;
}

export interface AiSettings {
  readonly defaultProvider: AiProviderName | null;
  /** Who answers now: one of the person's providers, "server", or nobody. */
  readonly active: string | null;
  readonly activeModel: string | null;
  readonly serverAvailable: boolean;
  readonly providers: readonly AiProviderStatus[];
}
