import {
  exerciseListResponseSchema,
  exerciseResponseSchema,
} from "../schemas/exerciseSchema";
import { parseAmount } from "../schemas/mealSchema";
import type { Exercise, ExerciseFormValues, ExerciseResponse } from "../types/exercise";
import { parseSeconds } from "../features/days/formatting";
import { httpClient } from "./httpClient";
import { toInstant } from "./mealsApi";

const toExercise = (response: ExerciseResponse): Exercise => ({
  id: response.id,
  activityName: response.activity_name,
  durationMinutes: response.duration_minutes,
  intensity: response.intensity,
  performedAt: response.performed_at,
  estimatedCalories:
    response.estimated_calories === null ? null : Number(response.estimated_calories),
  confirmedCalories:
    response.confirmed_calories === null ? null : Number(response.confirmed_calories),
  countedCalories: Number(response.counted_calories),
  notes: response.notes,
  caloriesKind: response.calories_kind,
  source: response.source,
  steps: response.steps,
  watch: {
    hrAvg: response.hr_avg,
    hrMax: response.hr_max,
    zones: {
      light: response.zone_light_s,
      intensive: response.zone_intensive_s,
      aerobic: response.zone_aerobic_s,
      anaerobic: response.zone_anaerobic_s,
      vo2max: response.zone_vo2max_s,
    },
    aerobicTe: response.aerobic_te === null ? null : Number(response.aerobic_te),
    anaerobicTe: response.anaerobic_te === null ? null : Number(response.anaerobic_te),
    trainingLoad: response.training_load,
    recoveryHours: response.recovery_hours,
    start: response.device_start,
    durationS: response.device_duration_s,
    kcalActive: response.device_kcal_active,
    kcalTotal: response.device_kcal_total,
    adjusted: response.adjusted === true,
    adjustReason: response.adjust_reason,
  },
});

const wholeOrNull = (value: string): number | null =>
  value.trim() === "" ? null : Number(value.trim());

const effectOrNull = (value: string): string | null =>
  value.trim() === "" ? null : parseAmount(value).toFixed(1);

/**
 * The watch's figures as the API takes them. Every field is sent, so a value
 * emptied in the form is cleared; fields the form does not have are never sent.
 */
const toWatchPayload = (values: ExerciseFormValues) => {
  const watch = values.watch;
  return {
    calories_kind: watch.caloriesKind,
    steps: wholeOrNull(watch.steps),
    device_start: watch.deviceStart ? toInstant(values.day, watch.deviceStart) : null,
    device_duration_s: parseSeconds(watch.deviceDuration),
    device_kcal_active: wholeOrNull(watch.deviceKcalActive),
    device_kcal_total: wholeOrNull(watch.deviceKcalTotal),
    hr_avg: wholeOrNull(watch.hrAvg),
    hr_max: wholeOrNull(watch.hrMax),
    zone_light_s: parseSeconds(watch.zoneLight),
    zone_intensive_s: parseSeconds(watch.zoneIntensive),
    zone_aerobic_s: parseSeconds(watch.zoneAerobic),
    zone_anaerobic_s: parseSeconds(watch.zoneAnaerobic),
    zone_vo2max_s: parseSeconds(watch.zoneVo2max),
    aerobic_te: effectOrNull(watch.aerobicTe),
    anaerobic_te: effectOrNull(watch.anaerobicTe),
    training_load: wholeOrNull(watch.trainingLoad),
    recovery_hours: wholeOrNull(watch.recoveryHours),
    adjusted: watch.adjusted,
    adjust_reason: watch.adjusted ? watch.adjustReason.trim() || null : null,
  };
};

const optionalAmount = (value: string): string | null => {
  const trimmed = value.trim();
  return trimmed.length === 0 ? null : parseAmount(trimmed).toFixed(2);
};

export const getExercises = async (day: string): Promise<Exercise[]> => {
  const response = await httpClient.get<unknown>("/exercises", { params: { date: day } });

  return exerciseListResponseSchema.parse(response.data).map(toExercise);
};

export const createExercise = async (values: ExerciseFormValues): Promise<Exercise> => {
  const response = await httpClient.post<unknown>("/exercises", {
    activity_name: values.activityName.trim(),
    duration_minutes: Math.round(parseAmount(values.durationMinutes)),
    intensity: values.intensity,
    performed_at: toInstant(values.day, values.time),
    confirmed_calories: optionalAmount(values.confirmedCalories),
    weight_kg: optionalAmount(values.weightKg),
    notes: values.notes.trim() || null,
  });

  return toExercise(exerciseResponseSchema.parse(response.data));
};

export const getExercise = async (exerciseId: string): Promise<Exercise> => {
  const response = await httpClient.get<unknown>(`/exercises/${exerciseId}`);

  return toExercise(exerciseResponseSchema.parse(response.data));
};

export const updateExercise = async ({
  exerciseId,
  values,
}: {
  readonly exerciseId: string;
  readonly values: ExerciseFormValues;
}): Promise<Exercise> => {
  const response = await httpClient.patch<unknown>(`/exercises/${exerciseId}`, {
    activity_name: values.activityName.trim(),
    duration_minutes: Math.round(parseAmount(values.durationMinutes)),
    intensity: values.intensity,
    performed_at: toInstant(values.day, values.time),
    confirmed_calories: optionalAmount(values.confirmedCalories),
    notes: values.notes.trim() || null,
    ...toWatchPayload(values),
  });

  return toExercise(exerciseResponseSchema.parse(response.data));
};

export const deleteExercise = async (exerciseId: string): Promise<void> => {
  await httpClient.delete(`/exercises/${exerciseId}`);
};
