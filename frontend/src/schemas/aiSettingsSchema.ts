import { z } from "zod";

export const aiProviderSchema = z.enum(["openai", "anthropic", "xai"]);

export const aiSettingsResponseSchema = z
  .object({
    default_provider: aiProviderSchema.nullable(),
    active: z.string().nullable(),
    active_model: z.string().nullable(),
    server_available: z.boolean(),
    providers: z.array(
      z
        .object({
          provider: aiProviderSchema,
          label: z.string(),
          has_key: z.boolean(),
          key_hint: z.string().nullable(),
          model: z.string().nullable(),
          default_model: z.string(),
        })
        .passthrough(),
    ),
  })
  .passthrough();
