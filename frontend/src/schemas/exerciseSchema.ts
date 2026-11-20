import { z } from "zod";

import { parseSeconds } from "../features/days/formatting";
import { parseAmount } from "./mealSchema";

const MAX_CALORIES = 99999.99;
const MAX_MINUTES = 24 * 60;

export const exerciseIntensitySchema = z.enum(["low", "moderate", "high", "very_high"]);

export const exerciseSourceSchema = z.enum(["manual", "device", "imported"]);

export const exerciseResponseSchema = z
  .object({
    id: z.string().uuid(),
    activity_name: z.string(),
    duration_minutes: z.number().int(),
    intensity: exerciseIntensitySchema,
    source: exerciseSourceSchema,
    performed_at: z.string(),
    estimated_calories: z.string().nullable(),
    confirmed_calories: z.string().nullable(),
    counted_calories: z.string(),
    notes: z.string().nullable(),
    calories_kind: z.enum(["total", "active"]).default("total"),
    steps: z.number().int().nullable().default(null),
    hr_avg: z.number().int().nullable().default(null),
    hr_max: z.number().int().nullable().default(null),
    zone_light_s: z.number().int().nullable().default(null),
    zone_intensive_s: z.number().int().nullable().default(null),
    zone_aerobic_s: z.number().int().nullable().default(null),
    zone_anaerobic_s: z.number().int().nullable().default(null),
    zone_vo2max_s: z.number().int().nullable().default(null),
    aerobic_te: z.string().nullable().default(null),
    anaerobic_te: z.string().nullable().default(null),
    training_load: z.number().int().nullable().default(null),
    recovery_hours: z.number().int().nullable().default(null),
    device_start: z.string().nullable().default(null),
    device_duration_s: z.number().int().nullable().default(null),
    device_kcal_active: z.number().int().nullable().default(null),
    device_kcal_total: z.number().int().nullable().default(null),
    adjusted: z.boolean().nullable().default(null),
    adjust_reason: z.string().nullable().default(null),
  })
  .passthrough();

export const exerciseListResponseSchema = z.array(exerciseResponseSchema);

const optionalAmount = (message: string, max: number) =>
  z
    .string()
    .trim()
    .refine((value) => {
      if (value.length === 0) {
        return true;
      }
      const amount = parseAmount(value);
      return Number.isFinite(amount) && amount >= 0 && amount <= max;
    }, message);

const optionalWhole = (message: string, min: number, max: number) =>
  z
    .string()
    .trim()
    .refine((value) => {
      if (value.length === 0) {
        return true;
      }
      const amount = Number(value);
      return Number.isInteger(amount) && amount >= min && amount <= max;
    }, message);

const optionalSeconds = (message: string) =>
  z
    .string()
    .trim()
    .refine((value) => {
      const seconds = parseSeconds(value);
      return seconds === null || (Number.isFinite(seconds) && seconds <= 86_400);
    }, message);

const optionalEffect = z
  .string()
  .trim()
  .refine((value) => {
    if (value.length === 0) {
      return true;
    }
    const effect = parseAmount(value);
    return Number.isFinite(effect) && effect >= 0 && effect <= 5;
  }, "Entre 0 y 5, con un decimal.");

/** What the watch recorded, as text the way it is typed: "54:44", "126", "3,9". */
export const watchFormSchema = z
  .object({
    deviceStart: z.string().trim(),
    deviceDuration: optionalSeconds("Escribe mm:ss, por ejemplo 54:44."),
    deviceKcalActive: optionalWhole("Kcal enteras, hasta 10.000.", 0, 10_000),
    deviceKcalTotal: optionalWhole("Kcal enteras, hasta 10.000.", 0, 10_000),
    hrAvg: optionalWhole("Entre 30 y 230.", 30, 230),
    hrMax: optionalWhole("Entre 30 y 230.", 30, 230),
    zoneLight: optionalSeconds("Escribe mm:ss."),
    zoneIntensive: optionalSeconds("Escribe mm:ss."),
    zoneAerobic: optionalSeconds("Escribe mm:ss."),
    zoneAnaerobic: optionalSeconds("Escribe mm:ss."),
    zoneVo2max: optionalSeconds("Escribe mm:ss."),
    aerobicTe: optionalEffect,
    anaerobicTe: optionalEffect,
    trainingLoad: optionalWhole("Un número entero, hasta 1.000.", 0, 1_000),
    recoveryHours: optionalWhole("Horas enteras, hasta 200.", 0, 200),
    steps: optionalWhole("Pasos enteros.", 0, 200_000),
    caloriesKind: z.enum(["total", "active"]),
    adjusted: z.boolean(),
    adjustReason: z.string().trim().max(200, "El motivo es demasiado largo."),
  })
  .refine(
    (watch) => !watch.hrAvg || !watch.hrMax || Number(watch.hrMax) >= Number(watch.hrAvg),
    { message: "La máxima no puede ser menor que la media.", path: ["hrMax"] },
  );

export const exerciseFormSchema = z.object({
  activityName: z
    .string()
    .trim()
    .min(1, "Escribe la actividad.")
    .max(120, "El nombre es demasiado largo."),
  durationMinutes: z
    .string()
    .trim()
    .min(1, "Indica cuánto duró.")
    .refine((value) => {
      const minutes = parseAmount(value);
      return Number.isInteger(minutes) && minutes > 0 && minutes <= MAX_MINUTES;
    }, "Indica los minutos, entre 1 y 1440."),
  intensity: exerciseIntensitySchema,
  day: z.string().min(1, "Indica el día."),
  time: z.string().min(1, "Indica la hora."),
  confirmedCalories: optionalAmount("Indica unas calorías válidas.", MAX_CALORIES),
  weightKg: optionalAmount("Indica un peso válido.", 500),
  notes: z.string().trim().max(2000, "La nota es demasiado larga."),
  watch: watchFormSchema,
});
