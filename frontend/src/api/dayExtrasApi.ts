import { z } from "zod";

import { httpClient } from "./httpClient";

export const eventTypeSchema = z.enum([
  "calambre",
  "despertar_nocturno",
  "dolor",
  "sintoma",
  "otro",
]);

const dayEventSchema = z
  .object({
    id: z.string().uuid(),
    log_date: z.string(),
    occurred_at: z.string().nullable(),
    type: eventTypeSchema,
    severity: z.number().int().nullable(),
    body_part: z.string().nullable(),
    notes: z.string().nullable(),
  })
  .passthrough();

const dayWaterSchema = z
  .object({
    log_date: z.string(),
    total_ml: z.number().int(),
    entries: z.array(
      z.object({ id: z.string().uuid(), drunk_at: z.string(), ml: z.number().int() }).passthrough(),
    ),
  })
  .passthrough();

const optionalNumber = z
  .string()
  .nullable()
  .default(null)
  .transform((value) => (value === null ? null : Number(value)));

const weighInSchema = z
  .object({
    id: z.string().uuid(),
    weight_kg: z.string(),
    measured_at: z.string(),
    notes: z.string().nullable(),
    body_fat_pct: optionalNumber,
    muscle_kg: optionalNumber,
    water_pct: optionalNumber,
    visceral_fat: optionalNumber,
    bmr_kcal: z.number().int().nullable().default(null),
    source: z.string().nullable().default(null),
  })
  .passthrough();

export type EventType = z.infer<typeof eventTypeSchema>;

export interface DayEvent {
  readonly id: string;
  readonly occurredAt: string | null;
  readonly type: EventType;
  readonly severity: number | null;
  readonly bodyPart: string | null;
  readonly notes: string | null;
}

export interface DayWater {
  readonly totalMl: number;
  readonly entries: readonly { readonly id: string; readonly drunkAt: string; readonly ml: number }[];
}

export interface WeighIn {
  readonly id: string;
  readonly weightKg: number;
  readonly measuredAt: string;
  readonly bodyFatPct: number | null;
  readonly muscleKg: number | null;
  readonly waterPct: number | null;
  readonly visceralFat: number | null;
  readonly bmrKcal: number | null;
  readonly source: string | null;
}

export const getDayEvents = async (day: string): Promise<DayEvent[]> => {
  const response = await httpClient.get<unknown>("/events", { params: { date: day } });
  return z
    .array(dayEventSchema)
    .parse(response.data)
    .map((event) => ({
      id: event.id,
      occurredAt: event.occurred_at,
      type: event.type,
      severity: event.severity,
      bodyPart: event.body_part,
      notes: event.notes,
    }));
};

export const deleteDayEvent = async (eventId: string): Promise<void> => {
  await httpClient.delete(`/events/${eventId}`);
};

export const getDayWater = async (day: string): Promise<DayWater> => {
  const water = dayWaterSchema.parse(
    (await httpClient.get<unknown>("/water", { params: { date: day } })).data,
  );
  return {
    totalMl: water.total_ml,
    entries: water.entries.map((entry) => ({ id: entry.id, drunkAt: entry.drunk_at, ml: entry.ml })),
  };
};

export const getWeighIns = async (): Promise<WeighIn[]> =>
  z
    .array(weighInSchema)
    .parse((await httpClient.get<unknown>("/weights")).data)
    .map((entry) => ({
      id: entry.id,
      weightKg: Number(entry.weight_kg),
      measuredAt: entry.measured_at,
      bodyFatPct: entry.body_fat_pct,
      muscleKg: entry.muscle_kg,
      waterPct: entry.water_pct,
      visceralFat: entry.visceral_fat,
      bmrKcal: entry.bmr_kcal,
      source: entry.source,
    }));

/** The composition fields a weigh-in carries, if any: the scale may give none. */
export const hasComposition = (entry: WeighIn): boolean =>
  [entry.bodyFatPct, entry.muscleKg, entry.waterPct, entry.visceralFat, entry.bmrKcal].some(
    (value) => value !== null,
  );
