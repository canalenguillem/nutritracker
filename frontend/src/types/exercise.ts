import type { z } from "zod";

import type {
  exerciseFormSchema,
  exerciseResponseSchema,
} from "../schemas/exerciseSchema";

export type ExerciseResponse = z.infer<typeof exerciseResponseSchema>;

export type ExerciseFormValues = z.infer<typeof exerciseFormSchema>;

export type ExerciseIntensity = ExerciseResponse["intensity"];

export interface Exercise {
  readonly id: string;
  readonly activityName: string;
  readonly durationMinutes: number;
  readonly intensity: ExerciseIntensity;
  readonly performedAt: string;
  readonly estimatedCalories: number | null;
  readonly confirmedCalories: number | null;
  readonly countedCalories: number;
  readonly notes: string | null;
  readonly caloriesKind: "total" | "active";
  readonly source: ExerciseResponse["source"];
  readonly steps: number | null;
  readonly watch: ExerciseWatch;
}

/** What the watch recorded about the session; every figure may be missing. */
export interface ExerciseWatch {
  readonly hrAvg: number | null;
  readonly hrMax: number | null;
  readonly zones: Readonly<Record<HeartZone, number | null>>;
  readonly aerobicTe: number | null;
  readonly anaerobicTe: number | null;
  readonly trainingLoad: number | null;
  readonly recoveryHours: number | null;
  readonly start: string | null;
  readonly durationS: number | null;
  readonly kcalActive: number | null;
  readonly kcalTotal: number | null;
  readonly adjusted: boolean;
  readonly adjustReason: string | null;
}

export type HeartZone = "light" | "intensive" | "aerobic" | "anaerobic" | "vo2max";
