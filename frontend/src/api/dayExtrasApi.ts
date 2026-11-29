import { z } from "zod";

import {
  COMPOSITION_FIELDS,
  type Composition,
  type CompositionKey,
  type ScaleMode,
} from "../features/weight/composition";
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

const weighInSchema = z
  .object({
    id: z.string().uuid(),
    weight_kg: z.string(),
    measured_at: z.string(),
    notes: z.string().nullable(),
    source: z.string().nullable().default(null),
    scale_mode: z.enum(["normal", "athlete"]).nullable().default(null),
  })
  .passthrough();

/** Decimals come as strings and whole numbers as numbers; both read as numbers. */
const figureSchema = z.union([z.string(), z.number()]).nullable().optional();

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

export interface WeighIn extends Composition {
  readonly id: string;
  readonly weightKg: number;
  readonly measuredAt: string;
  readonly notes: string | null;
  readonly source: string | null;
  readonly scaleMode: ScaleMode | null;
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

const toComposition = (raw: Record<string, unknown>): Composition => {
  const composition = {} as Record<CompositionKey, number | null>;
  for (const field of COMPOSITION_FIELDS) {
    const value = figureSchema.parse(raw[field.api]);
    composition[field.key] = value === null || value === undefined ? null : Number(value);
  }
  return composition;
};

export const getWeighIns = async (): Promise<WeighIn[]> =>
  z
    .array(weighInSchema)
    .parse((await httpClient.get<unknown>("/weights")).data)
    .map((entry) => ({
      ...toComposition(entry),
      id: entry.id,
      weightKg: Number(entry.weight_kg),
      measuredAt: entry.measured_at,
      notes: entry.notes,
      source: entry.source,
      scaleMode: entry.scale_mode,
    }));

/** Whether the scale said anything beside the weight: it may give nothing else. */
export const hasComposition = (entry: WeighIn): boolean =>
  entry.scaleMode !== null || COMPOSITION_FIELDS.some((field) => entry[field.key] !== null);

/** A partial edit: only what is in `changes` is sent, so the rest stays as stored. */
export const updateWeighIn = async (
  entryId: string,
  changes: Readonly<Record<string, string | number | null>>,
): Promise<void> => {
  await httpClient.patch(`/weights/${entryId}`, changes);
};
