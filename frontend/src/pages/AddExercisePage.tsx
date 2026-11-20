import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";

import { FormField } from "../components/FormField";
import { PageLoader } from "../components/PageLoader";
import { formatSeconds } from "../features/days/formatting";
import { intensityOptions } from "../features/exercises/exerciseLabels";
import {
  useCreateExercise,
  useExercise,
  useUpdateExercise,
} from "../features/exercises/useExercises";
import { dashboardPath, useSelectedDay } from "../features/days/selectedDay";
import { formatDay } from "../features/meals/mealLabels";
import { getMealErrorMessage } from "../features/meals/mealErrors";
import { useProfile } from "../features/weight/useWeight";
import { formatKilos } from "../features/weight/weightLabels";
import { exerciseFormSchema } from "../schemas/exerciseSchema";
import type { ExerciseFormValues } from "../types/exercise";

const pad = (value: number): string => String(value).padStart(2, "0");

const EMPTY_WATCH: ExerciseFormValues["watch"] = {
  deviceStart: "",
  deviceDuration: "",
  deviceKcalActive: "",
  deviceKcalTotal: "",
  hrAvg: "",
  hrMax: "",
  zoneLight: "",
  zoneIntensive: "",
  zoneAerobic: "",
  zoneAnaerobic: "",
  zoneVo2max: "",
  aerobicTe: "",
  anaerobicTe: "",
  trainingLoad: "",
  recoveryHours: "",
  steps: "",
  caloriesKind: "total",
  adjusted: false,
  adjustReason: "",
};

const textOf = (value: number | null): string => (value === null ? "" : String(value));
const secondsText = (value: number | null): string =>
  value === null ? "" : formatSeconds(value);
const effectText = (value: number | null): string =>
  value === null ? "" : value.toFixed(1).replace(".", ",");

/** Mi Fitness names, in the order the app shows them. */
const ZONE_FIELDS = [
  ["zoneLight", "Ligero"],
  ["zoneIntensive", "Intensivo"],
  ["zoneAerobic", "Aeróbico"],
  ["zoneAnaerobic", "Anaeróbico"],
  ["zoneVo2max", "VO2 max"],
] as const;

const todayValue = (now: Date): string =>
  `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;

const timeValue = (now: Date): string => `${pad(now.getHours())}:${pad(now.getMinutes())}`;

export const AddExercisePage = () => {
  const navigate = useNavigate();
  const { exerciseId } = useParams();
  const isEditing = Boolean(exerciseId);
  const existing = useExercise(exerciseId);
  const createExercise = useCreateExercise();
  const updateExercise = useUpdateExercise();
  const profile = useProfile();
  const knownWeightKg = profile.data?.currentWeightKg ?? null;
  const [submissionError, setSubmissionError] = useState<string | null>(null);
  const [now] = useState(() => new Date());
  const today = todayValue(now);
  // Reading Wednesday and adding a session means Wednesday.
  const selectedDay = useSelectedDay() ?? today;

  const {
    register,
    handleSubmit,
    reset,
    watch,
    formState: { errors, isSubmitting },
  } = useForm<ExerciseFormValues>({
    resolver: zodResolver(exerciseFormSchema),
    defaultValues: {
      activityName: "",
      durationMinutes: "",
      intensity: "moderate",
      day: selectedDay,
      time: timeValue(now),
      confirmedCalories: "",
      weightKg: "",
      notes: "",
      watch: EMPTY_WATCH,
    },
  });

  /** The day the form is pointed at, which the date field can still change. */
  const writtenDay = watch("day");
  const isAdjusted = watch("watch.adjusted");
  const watchErrors = errors.watch;
  const recorded = existing.data?.watch;
  // Open the watch section when there is something in it.
  const hasWatchData =
    recorded !== undefined &&
    (recorded.durationS !== null || recorded.hrAvg !== null || recorded.adjusted);

  const onSubmit = handleSubmit(async (values) => {
    setSubmissionError(null);

    try {
      if (exerciseId) {
        await updateExercise.mutateAsync({ exerciseId, values });
      } else {
        await createExercise.mutateAsync(values);
      }
      navigate(dashboardPath(values.day, today), { replace: true });
    } catch (error) {
      setSubmissionError(getMealErrorMessage(error));
    }
  });

  // Fill the form from the session being corrected.
  useEffect(() => {
    const exercise = existing.data;
    if (!exercise) {
      return;
    }

    const performedAt = new Date(exercise.performedAt);
    const pad2 = (value: number): string => String(value).padStart(2, "0");

    reset({
      activityName: exercise.activityName,
      durationMinutes: String(exercise.durationMinutes),
      intensity: exercise.intensity,
      day: `${performedAt.getFullYear()}-${pad2(performedAt.getMonth() + 1)}-${pad2(
        performedAt.getDate(),
      )}`,
      time: `${pad2(performedAt.getHours())}:${pad2(performedAt.getMinutes())}`,
      confirmedCalories:
        exercise.confirmedCalories === null ? "" : String(exercise.confirmedCalories),
      weightKg: "",
      notes: exercise.notes ?? "",
      watch: {
        deviceStart:
          exercise.watch.start === null
            ? ""
            : (() => {
                const start = new Date(exercise.watch.start);
                return `${pad2(start.getHours())}:${pad2(start.getMinutes())}`;
              })(),
        deviceDuration: secondsText(exercise.watch.durationS),
        deviceKcalActive: textOf(exercise.watch.kcalActive),
        deviceKcalTotal: textOf(exercise.watch.kcalTotal),
        hrAvg: textOf(exercise.watch.hrAvg),
        hrMax: textOf(exercise.watch.hrMax),
        zoneLight: secondsText(exercise.watch.zones.light),
        zoneIntensive: secondsText(exercise.watch.zones.intensive),
        zoneAerobic: secondsText(exercise.watch.zones.aerobic),
        zoneAnaerobic: secondsText(exercise.watch.zones.anaerobic),
        zoneVo2max: secondsText(exercise.watch.zones.vo2max),
        aerobicTe: effectText(exercise.watch.aerobicTe),
        anaerobicTe: effectText(exercise.watch.anaerobicTe),
        trainingLoad: textOf(exercise.watch.trainingLoad),
        recoveryHours: textOf(exercise.watch.recoveryHours),
        steps: textOf(exercise.steps),
        caloriesKind: exercise.caloriesKind,
        adjusted: exercise.watch.adjusted,
        adjustReason: exercise.watch.adjustReason ?? "",
      },
    });
  }, [existing.data, reset]);

  if (isEditing && existing.isPending) {
    return <PageLoader message="Cargando la sesión…" />;
  }

  return (
    <section className="add-meal">
      <div className="container add-meal__content">
        <div className="add-meal__heading">
          <p className="eyebrow">
            <span aria-hidden="true">✦</span>
            {isEditing ? "Corregir" : "Actividad"}
          </p>
          {writtenDay !== today ? (
            <p className="add-day-notice">Estás registrando el {formatDay(writtenDay)}.</p>
          ) : null}
          <h1>{isEditing ? "Edita la sesión" : "Añade ejercicio"}</h1>
          <p>
            Anota qué has hecho y cuánto ha durado. Estimamos el gasto, pero si tu reloj o la
            máquina te dan otra cifra, la tuya manda.
          </p>
        </div>

        <form className="add-meal__form" onSubmit={(event) => void onSubmit(event)} noValidate>
          {submissionError ? (
            <p className="auth-form__error" role="alert">
              {submissionError}
            </p>
          ) : null}

          <FormField
            label="Actividad"
            type="text"
            placeholder="Brooklyn Fitboxing"
            error={errors.activityName?.message}
            {...register("activityName")}
          />

          <div className="add-meal__when">
            <FormField
              label="Duración (minutos)"
              type="text"
              inputMode="numeric"
              placeholder="47"
              error={errors.durationMinutes?.message}
              {...register("durationMinutes")}
            />

            <div className="form-field">
              <label className="form-field__label" htmlFor="exercise-intensity">
                Intensidad
              </label>
              <select
                className="form-field__input"
                id="exercise-intensity"
                {...register("intensity")}
              >
                {intensityOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>

            <FormField label="Día" type="date" error={errors.day?.message} {...register("day")} />

            <FormField
              label="Hora"
              type="time"
              error={errors.time?.message}
              {...register("time")}
            />
          </div>

          <div className="add-meal__when">
            <FormField
              label="Calorías (opcional)"
              type="text"
              inputMode="decimal"
              hint="Si tu reloj o la máquina te dan una cifra, ponla aquí."
              error={errors.confirmedCalories?.message}
              {...register("confirmedCalories")}
            />

            {knownWeightKg === null ? (
              <FormField
                label="Tu peso en kg"
                type="text"
                inputMode="decimal"
                hint="Sin el peso no podemos estimar el gasto. Se guarda en tu perfil."
                error={errors.weightKg?.message}
                {...register("weightKg")}
              />
            ) : null}
          </div>

          {isEditing ? (
            <>
              <div className="add-meal__when">
                <div className="form-field">
                  <label className="form-field__label" htmlFor="exercise-kind">
                    Las calorías son
                  </label>
                  <select
                    className="form-field__input"
                    id="exercise-kind"
                    {...register("watch.caloriesKind")}
                  >
                    <option value="active">Activas (solo el esfuerzo)</option>
                    <option value="total">Totales (con el reposo)</option>
                  </select>
                </div>
                <FormField
                  label="Pasos de la sesión"
                  type="text"
                  inputMode="numeric"
                  hint="Se descuentan de los pasos del día."
                  error={watchErrors?.steps?.message}
                  {...register("watch.steps")}
                />
              </div>

              <div className="form-field">
                <label className="exercise-adjusted">
                  <input type="checkbox" {...register("watch.adjusted")} />
                  Ajustado: la duración o las calorías no son las del reloj
                </label>
                {isAdjusted ? (
                  <FormField
                    label="Motivo"
                    type="text"
                    placeholder="Reloj parado 7 min tarde"
                    error={watchErrors?.adjustReason?.message}
                    {...register("watch.adjustReason")}
                  />
                ) : null}
              </div>

              <details className="watch-fields" open={hasWatchData}>
                <summary>Lo que grabó el reloj</summary>

                <div className="add-meal__when">
                  <FormField
                    label="Inicio"
                    type="time"
                    error={watchErrors?.deviceStart?.message}
                    {...register("watch.deviceStart")}
                  />
                  <FormField
                    label="Duración (mm:ss)"
                    type="text"
                    inputMode="numeric"
                    placeholder="54:44"
                    error={watchErrors?.deviceDuration?.message}
                    {...register("watch.deviceDuration")}
                  />
                  <FormField
                    label="Kcal activas"
                    type="text"
                    inputMode="numeric"
                    error={watchErrors?.deviceKcalActive?.message}
                    {...register("watch.deviceKcalActive")}
                  />
                  <FormField
                    label="Kcal totales"
                    type="text"
                    inputMode="numeric"
                    error={watchErrors?.deviceKcalTotal?.message}
                    {...register("watch.deviceKcalTotal")}
                  />
                </div>

                <div className="add-meal__when">
                  <FormField
                    label="FC media"
                    type="text"
                    inputMode="numeric"
                    error={watchErrors?.hrAvg?.message}
                    {...register("watch.hrAvg")}
                  />
                  <FormField
                    label="FC máxima"
                    type="text"
                    inputMode="numeric"
                    error={watchErrors?.hrMax?.message}
                    {...register("watch.hrMax")}
                  />
                </div>

                <p className="watch-fields__group">Tiempo en cada zona (mm:ss)</p>
                <div className="add-meal__when">
                  {ZONE_FIELDS.map(([field, label]) => (
                    <FormField
                      key={field}
                      label={label}
                      type="text"
                      inputMode="numeric"
                      placeholder="0:00"
                      error={watchErrors?.[field]?.message}
                      {...register(`watch.${field}`)}
                    />
                  ))}
                </div>

                <div className="add-meal__when">
                  <FormField
                    label="Efecto aeróbico"
                    type="text"
                    inputMode="decimal"
                    placeholder="3,9"
                    error={watchErrors?.aerobicTe?.message}
                    {...register("watch.aerobicTe")}
                  />
                  <FormField
                    label="Efecto anaeróbico"
                    type="text"
                    inputMode="decimal"
                    placeholder="2,1"
                    error={watchErrors?.anaerobicTe?.message}
                    {...register("watch.anaerobicTe")}
                  />
                  <FormField
                    label="Carga (TL)"
                    type="text"
                    inputMode="numeric"
                    error={watchErrors?.trainingLoad?.message}
                    {...register("watch.trainingLoad")}
                  />
                  <FormField
                    label="Recuperación (h)"
                    type="text"
                    inputMode="numeric"
                    error={watchErrors?.recoveryHours?.message}
                    {...register("watch.recoveryHours")}
                  />
                </div>
              </details>
            </>
          ) : null}

          <div className="form-field">
            <label className="form-field__label" htmlFor="exercise-notes">
              Notas
            </label>
            <textarea
              className="form-field__input form-field__input--area"
              id="exercise-notes"
              rows={3}
              placeholder="Clase de los martes, guantes nuevos…"
              {...register("notes")}
            />
            {errors.notes ? (
              <p className="form-field__error" role="alert">
                {errors.notes.message}
              </p>
            ) : null}
          </div>

          <p className="dashboard__disclaimer">
            El gasto es una estimación a partir de la actividad, la intensidad, el tiempo y tu
            peso. No sustituye una medición.
            {knownWeightKg !== null
              ? ` Usamos los ${formatKilos(knownWeightKg)} de tu perfil.`
              : ""}
          </p>

          <div className="add-meal__actions">
            <button className="button button--primary" type="submit" disabled={isSubmitting}>
              {isSubmitting ? "Guardando…" : isEditing ? "Guardar cambios" : "Guardar ejercicio"}
            </button>
            <Link className="text-link" to={dashboardPath(watch("day"), today)}>
              Cancelar
            </Link>
          </div>
        </form>
      </div>
    </section>
  );
};
