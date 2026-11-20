import type { z } from "zod";

import type { sleepFormSchema, sleptNightResponseSchema } from "../schemas/sleepSchema";

export type SleptNightResponse = z.infer<typeof sleptNightResponseSchema>;

export type SleepFormValues = z.infer<typeof sleepFormSchema>;

export type SleepQuality = NonNullable<SleptNightResponse["quality"]>;

export interface SleptNight {
  readonly id: string;
  readonly startedAt: string;
  readonly endedAt: string;
  readonly quality: SleepQuality | null;
  readonly notes: string | null;
  readonly hours: number;
  /** What the watch measured; all of it missing on nights logged by hand. */
  readonly watch: {
    readonly asleepMinutes: number | null;
    readonly lightMinutes: number | null;
    readonly deepMinutes: number | null;
    readonly remMinutes: number | null;
    readonly awakeCount: number | null;
    readonly awakeMinutes: number | null;
    readonly hrAvg: number | null;
    readonly regularityOffsetMin: number | null;
    readonly label: string | null;
    readonly source: string | null;
  };
}
