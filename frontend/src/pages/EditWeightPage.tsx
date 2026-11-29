import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import type { WeighIn } from "../api/dayExtrasApi";
import { toInstant } from "../api/mealsApi";
import { FormField } from "../components/FormField";
import { PageLoader } from "../components/PageLoader";
import { useUpdateWeighIn, useWeighIns } from "../features/days/useDayExtras";
import {
  COMPOSITION_FIELDS,
  COMPOSITION_GROUPS,
  fieldText,
  figureError,
  toApiFigure,
  type CompositionKey,
} from "../features/weight/composition";
import { getMealErrorMessage } from "../features/meals/mealErrors";
import { parseAmount } from "../schemas/mealSchema";

type Draft = Record<
  CompositionKey | "weightKg" | "day" | "time" | "notes" | "source" | "scaleMode",
  string
>;

const pad = (value: number): string => String(value).padStart(2, "0");

const toDraft = (entry: WeighIn): Draft => {
  const moment = new Date(entry.measuredAt);
  const draft = {
    weightKg: fieldText(entry.weightKg),
    day: `${moment.getFullYear()}-${pad(moment.getMonth() + 1)}-${pad(moment.getDate())}`,
    time: `${pad(moment.getHours())}:${pad(moment.getMinutes())}`,
    notes: entry.notes ?? "",
    source: entry.source ?? "",
    scaleMode: entry.scaleMode ?? "",
  } as Draft;
  for (const field of COMPOSITION_FIELDS) {
    draft[field.key] = fieldText(entry[field.key]);
  }
  return draft;
};

/**
 * Only what the person changed, in the API's names. Anything left as it was is
 * not sent, so what the connector stored and the form does not touch survives.
 */
const toChanges = (original: Draft, draft: Draft): Record<string, string | number | null> => {
  const changes: Record<string, string | number | null> = {};
  if (draft.weightKg.trim() !== original.weightKg.trim()) {
    changes.weight_kg = parseAmount(draft.weightKg).toFixed(2);
  }
  if (draft.day !== original.day || draft.time !== original.time) {
    changes.measured_at = toInstant(draft.day, draft.time);
  }
  if (draft.notes.trim() !== original.notes.trim()) {
    changes.notes = draft.notes.trim() || null;
  }
  if (draft.source.trim() !== original.source.trim()) {
    changes.source = draft.source.trim() || null;
  }
  if (draft.scaleMode !== original.scaleMode) {
    changes.scale_mode = draft.scaleMode || null;
  }
  for (const field of COMPOSITION_FIELDS) {
    if (draft[field.key].trim() !== original[field.key].trim()) {
      changes[field.api] = toApiFigure(field, draft[field.key]);
    }
  }
  return changes;
};

const weightError = (text: string): string | null => {
  const value = parseAmount(text);
  return Number.isFinite(value) && value > 20 && value <= 500
    ? null
    : "Indica un peso en kilos válido.";
};

export const EditWeightPage = () => {
  const { entryId } = useParams();
  const weighIns = useWeighIns();
  const entry = weighIns.data?.find((item) => item.id === entryId);

  if (weighIns.isPending) {
    return <PageLoader message="Cargando el pesaje…" />;
  }
  if (!entry) {
    return (
      <section className="add-meal">
        <div className="container add-meal__content">
          <p className="auth-form__error" role="alert">
            {weighIns.isError ? getMealErrorMessage(weighIns.error) : "Este pesaje ya no existe."}
          </p>
          <Link className="text-link" to="/weight">
            Volver al peso
          </Link>
        </div>
      </section>
    );
  }
  // Keyed so a different entry starts from its own values.
  return <WeightForm key={entry.id} entry={entry} />;
};

const WeightForm = ({ entry }: { readonly entry: WeighIn }) => {
  const navigate = useNavigate();
  const update = useUpdateWeighIn();
  const [original] = useState(() => toDraft(entry));
  const [draft, setDraft] = useState(original);
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const errors: Partial<Record<keyof Draft, string>> = {};
  const weightProblem = weightError(draft.weightKg);
  if (weightProblem) {
    errors.weightKg = weightProblem;
  }
  if (!draft.day) {
    errors.day = "Indica el día.";
  }
  if (!draft.time) {
    errors.time = "Indica la hora.";
  }
  for (const field of COMPOSITION_FIELDS) {
    const problem = figureError(field, draft[field.key]);
    if (problem) {
      errors[field.key] = problem;
    }
  }
  const shown = (name: keyof Draft): string | undefined => (submitted ? errors[name] : undefined);

  const set = (name: keyof Draft) => (event: { target: { value: string } }) =>
    setDraft((current) => ({ ...current, [name]: event.target.value }));

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setSubmitted(true);
    setError(null);
    if (Object.keys(errors).length > 0) {
      setError("Revisa los campos marcados.");
      return;
    }
    const changes = toChanges(original, draft);
    try {
      if (Object.keys(changes).length > 0) {
        await update.mutateAsync({ entryId: entry.id, changes });
      }
      navigate("/weight");
    } catch (failure) {
      setError(getMealErrorMessage(failure));
    }
  };

  return (
    <section className="add-meal">
      <div className="container add-meal__content">
        <div className="add-meal__heading">
          <p className="eyebrow">
            <span aria-hidden="true">✦</span>
            Peso
          </p>
          <h1>Editar pesaje</h1>
          <p>
            Corrige lo que haga falta. Lo que dejes como está no se toca, aunque lo haya apuntado
            Claude. Deja un campo vacío para borrar esa cifra.
          </p>
        </div>

        <form className="add-meal__form" onSubmit={(event) => void onSubmit(event)} noValidate>
          {error ? (
            <p className="auth-form__error" role="alert">
              {error}
            </p>
          ) : null}

          <div className="add-meal__when">
            <FormField
              label="Peso (kg)"
              type="text"
              inputMode="decimal"
              value={draft.weightKg}
              onChange={set("weightKg")}
              error={shown("weightKg")}
            />
            <FormField
              label="Día"
              type="date"
              value={draft.day}
              onChange={set("day")}
              error={shown("day")}
            />
            <FormField
              label="Hora"
              type="time"
              value={draft.time}
              onChange={set("time")}
              error={shown("time")}
            />
          </div>

          <div className="add-meal__when">
            <FormField
              label="Báscula o app"
              type="text"
              placeholder="Fitdays"
              maxLength={60}
              value={draft.source}
              onChange={set("source")}
            />
            <div className="form-field">
              <label className="form-field__label" htmlFor="weight-scale-mode">
                Modo de la báscula
              </label>
              <select
                className="form-field__input"
                id="weight-scale-mode"
                value={draft.scaleMode}
                onChange={set("scaleMode")}
              >
                <option value="">Sin indicar</option>
                <option value="normal">Normal</option>
                <option value="athlete">Atleta</option>
              </select>
              <p className="form-field__hint">
                En modo atleta la grasa sale mucho más baja: no se compara con el normal.
              </p>
            </div>
          </div>

          {COMPOSITION_GROUPS.map((group) => (
            <fieldset className="scale-fields" key={group.title}>
              <legend>{group.title}</legend>
              <div className="scale-fields__grid">
                {group.fields.map((field) => (
                  <FormField
                    key={field.key}
                    label={field.unit ? `${field.label} (${field.unit})` : field.label}
                    type="text"
                    inputMode={field.integer ? "numeric" : "decimal"}
                    value={draft[field.key]}
                    onChange={set(field.key)}
                    error={shown(field.key)}
                  />
                ))}
              </div>
            </fieldset>
          ))}

          <div className="form-field">
            <label className="form-field__label" htmlFor="weight-edit-notes">
              Notas
            </label>
            <textarea
              className="form-field__input form-field__input--area"
              id="weight-edit-notes"
              rows={2}
              maxLength={2000}
              value={draft.notes}
              onChange={set("notes")}
            />
          </div>

          <div className="add-meal__actions">
            <button className="button button--primary" type="submit" disabled={update.isPending}>
              {update.isPending ? "Guardando…" : "Guardar cambios"}
            </button>
            <Link className="text-link" to="/weight">
              Cancelar
            </Link>
          </div>
        </form>
      </div>
    </section>
  );
};
