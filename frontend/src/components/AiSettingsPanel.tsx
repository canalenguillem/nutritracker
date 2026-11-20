import { useEffect, useState, type FormEvent } from "react";

import {
  useAiSettings,
  useDeleteAiKey,
  useSaveAiKey,
  useUpdateAiSettings,
} from "../features/ai/useAiSettings";
import { getMealErrorMessage } from "../features/meals/mealErrors";
import type { AiProviderName, AiProviderStatus, AiSettings } from "../types/ai";

const SERVER = "server";
type Choice = AiProviderName | typeof SERVER;

const KEY_PAGES: Readonly<Record<AiProviderName, string>> = {
  openai: "https://platform.openai.com/api-keys",
  anthropic: "https://platform.claude.com/settings/keys",
  xai: "https://console.x.ai",
};

const describeActive = (settings: AiSettings): string => {
  if (settings.active === null) {
    return "ninguna: añade una clave para usar el estimador y el resumen semanal";
  }
  const label =
    settings.active === SERVER
      ? "la clave del servidor (OpenAI)"
      : (settings.providers.find((provider) => provider.provider === settings.active)?.label ??
        settings.active);
  return `${label}, con ${settings.activeModel ?? "su modelo por defecto"}`;
};

const emptyModels = (): Record<AiProviderName, string> => ({ openai: "", anthropic: "", xai: "" });

export const AiSettingsPanel = () => {
  const settings = useAiSettings();
  const saveKey = useSaveAiKey();
  const deleteKey = useDeleteAiKey();
  const update = useUpdateAiSettings();

  const [choice, setChoice] = useState<Choice>(SERVER);
  const [models, setModels] = useState<Record<AiProviderName, string>>(emptyModels);
  const [keys, setKeys] = useState<Record<AiProviderName, string>>(emptyModels);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Mirror what is stored once it arrives, and after every change.
  useEffect(() => {
    if (!settings.data) {
      return;
    }
    setChoice(settings.data.defaultProvider ?? SERVER);
    setModels({
      openai: settings.data.providers.find((p) => p.provider === "openai")?.model ?? "",
      anthropic: settings.data.providers.find((p) => p.provider === "anthropic")?.model ?? "",
      xai: settings.data.providers.find((p) => p.provider === "xai")?.model ?? "",
    });
  }, [settings.data]);

  const run = async (action: () => Promise<unknown>, done: string) => {
    setError(null);
    setNotice(null);
    try {
      await action();
      setNotice(done);
    } catch (failure) {
      setError(getMealErrorMessage(failure));
    }
  };

  const onSaveKey = (event: FormEvent, provider: AiProviderStatus) => {
    event.preventDefault();
    const apiKey = keys[provider.provider].trim();
    if (!apiKey) {
      return;
    }
    void run(async () => {
      await saveKey.mutateAsync({ provider: provider.provider, apiKey });
      setKeys((current) => ({ ...current, [provider.provider]: "" }));
    }, `Clave de ${provider.label} comprobada y guardada.`);
  };

  const onSaveChoice = (event: FormEvent) => {
    event.preventDefault();
    void run(
      () =>
        update.mutateAsync({ defaultProvider: choice === SERVER ? null : choice, models }),
      "Preferencias de IA guardadas.",
    );
  };

  if (settings.isPending) {
    return null;
  }
  if (!settings.data) {
    return (
      <p className="auth-form__error" role="alert">
        {getMealErrorMessage(settings.error)}
      </p>
    );
  }

  const busy = saveKey.isPending || deleteKey.isPending || update.isPending;

  return (
    <section className="ai-settings" aria-labelledby="ai-settings-title">
      <h2 id="ai-settings-title">Inteligencia artificial</h2>
      <p>
        La usan el estimador de comidas, el resumen de la semana y la búsqueda de actividades que
        la tabla no conoce. Pega la clave de la API de cada proveedor que quieras usar: se
        comprueba con el proveedor, se guarda cifrada y no se vuelve a mostrar.
      </p>
      <p className="draft-notice" role="status">
        Ahora responde: {describeActive(settings.data)}.
      </p>

      {error ? (
        <p className="auth-form__error" role="alert">
          {error}
        </p>
      ) : null}
      {notice ? (
        <p className="profile-saved" role="status">
          {notice}
        </p>
      ) : null}

      <div className="ai-settings__providers">
        {settings.data.providers.map((provider) => (
          <form
            className="ai-settings__provider"
            key={provider.provider}
            onSubmit={(event) => onSaveKey(event, provider)}
          >
            <h3>{provider.label}</h3>
            <p className="ai-settings__status">
              {provider.hasKey ? `Clave guardada ${provider.keyHint ?? ""}` : "Sin clave"}
            </p>
            <div className="form-field">
              <label className="form-field__label" htmlFor={`ai-key-${provider.provider}`}>
                {provider.hasKey ? "Cambiar la clave" : "Clave de la API"}
              </label>
              <input
                className="form-field__input"
                id={`ai-key-${provider.provider}`}
                type="password"
                autoComplete="off"
                spellCheck={false}
                value={keys[provider.provider]}
                onChange={(event) =>
                  setKeys((current) => ({ ...current, [provider.provider]: event.target.value }))
                }
              />
              <p className="form-field__hint">
                <a href={KEY_PAGES[provider.provider]} target="_blank" rel="noreferrer">
                  Dónde se crea
                </a>
              </p>
            </div>
            <div className="ai-settings__actions">
              <button
                className="button button--secondary button--small"
                type="submit"
                disabled={busy || keys[provider.provider].trim().length === 0}
              >
                {saveKey.isPending && saveKey.variables?.provider === provider.provider
                  ? "Comprobando…"
                  : "Guardar clave"}
              </button>
              {provider.hasKey ? (
                <button
                  className="button button--secondary button--small"
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void run(
                      () => deleteKey.mutateAsync(provider.provider),
                      `Clave de ${provider.label} borrada.`,
                    )
                  }
                >
                  Borrar clave
                </button>
              ) : null}
            </div>
          </form>
        ))}
      </div>

      <form className="ai-settings__choice" onSubmit={onSaveChoice}>
        <fieldset>
          <legend className="form-field__label">Usar por defecto</legend>
          {settings.data.providers.map((provider) => (
            <label className="ai-settings__option" key={provider.provider}>
              <input
                type="radio"
                name="ai-default"
                value={provider.provider}
                checked={choice === provider.provider}
                disabled={!provider.hasKey}
                onChange={() => setChoice(provider.provider)}
              />
              {provider.label}
              {provider.hasKey ? "" : " (sin clave)"}
            </label>
          ))}
          <label className="ai-settings__option">
            <input
              type="radio"
              name="ai-default"
              value={SERVER}
              checked={choice === SERVER}
              onChange={() => setChoice(SERVER)}
            />
            {settings.data.serverAvailable
              ? "La clave del servidor (OpenAI)"
              : "Ninguna (el servidor no tiene clave)"}
          </label>
        </fieldset>

        <div className="add-meal__when">
          {settings.data.providers.map((provider) => (
            <div className="form-field" key={provider.provider}>
              <label className="form-field__label" htmlFor={`ai-model-${provider.provider}`}>
                Modelo de {provider.label}
              </label>
              <input
                className="form-field__input"
                id={`ai-model-${provider.provider}`}
                type="text"
                spellCheck={false}
                placeholder={provider.defaultModel}
                value={models[provider.provider]}
                onChange={(event) =>
                  setModels((current) => ({ ...current, [provider.provider]: event.target.value }))
                }
              />
            </div>
          ))}
        </div>

        <div className="add-meal__actions">
          <button className="button button--primary" type="submit" disabled={busy}>
            {update.isPending ? "Guardando…" : "Guardar preferencias de IA"}
          </button>
        </div>
      </form>
    </section>
  );
};
