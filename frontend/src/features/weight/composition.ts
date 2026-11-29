import { formatOneDecimal, formatThousands } from "../days/formatting";

/** How the scale read the body: the athlete mode reports far less fat. */
export type ScaleMode = "normal" | "athlete";

export const SCALE_MODE_LABELS: Readonly<Record<ScaleMode, string>> = {
  normal: "Modo normal",
  athlete: "Modo atleta",
};

export type CompositionKey =
  | "bodyFatPct"
  | "fatMassKg"
  | "subcutaneousFatPct"
  | "visceralFat"
  | "muscleKg"
  | "musclePct"
  | "skeletalMusclePct"
  | "fatFreeMassKg"
  | "waterPct"
  | "waterMassKg"
  | "boneMassKg"
  | "proteinPct"
  | "proteinMassKg"
  | "bmi"
  | "bmrKcal"
  | "bodyAge"
  | "recommendedWeightKg";

export interface CompositionField {
  readonly key: CompositionKey;
  /** The name in the API. */
  readonly api: string;
  /** As Fitdays names it, so the screen and the app read the same. */
  readonly label: string;
  readonly unit: "%" | "kg" | "kcal" | "años" | "";
  readonly min: number;
  readonly max: number;
  readonly integer?: boolean;
  /** Decimals the API keeps. */
  readonly places: 0 | 1 | 2;
}

const share = (key: CompositionKey, api: string, label: string): CompositionField => ({
  key,
  api,
  label,
  unit: "%",
  min: 1,
  max: 90,
  places: 1,
});

const kilos = (key: CompositionKey, api: string, label: string): CompositionField => ({
  key,
  api,
  label,
  unit: "kg",
  min: 0.5,
  max: 250,
  places: 2,
});

/** Grouped as one reads the scale: fat, muscle, the rest, then the summaries. */
export const COMPOSITION_GROUPS: readonly {
  readonly title: string;
  readonly fields: readonly CompositionField[];
}[] = [
  {
    title: "Grasa",
    fields: [
      {
        key: "bodyFatPct",
        api: "body_fat_pct",
        label: "Grasa",
        unit: "%",
        min: 3,
        max: 75,
        places: 1,
      },
      kilos("fatMassKg", "fat_mass_kg", "Masa grasa"),
      share("subcutaneousFatPct", "subcutaneous_fat_pct", "Grasa subcutánea"),
      {
        key: "visceralFat",
        api: "visceral_fat",
        label: "Grasa visceral",
        unit: "",
        min: 1,
        max: 60,
        places: 1,
      },
    ],
  },
  {
    title: "Músculo",
    fields: [
      {
        key: "muscleKg",
        api: "muscle_kg",
        label: "Músculo",
        unit: "kg",
        min: 10,
        max: 200,
        places: 2,
      },
      share("musclePct", "muscle_pct", "Ritmo muscular"),
      share("skeletalMusclePct", "skeletal_muscle_pct", "Músculo esquelético"),
      kilos("fatFreeMassKg", "fat_free_mass_kg", "Peso sin grasa"),
    ],
  },
  {
    title: "Agua, hueso y proteína",
    fields: [
      {
        key: "waterPct",
        api: "water_pct",
        label: "Agua",
        unit: "%",
        min: 20,
        max: 80,
        places: 1,
      },
      kilos("waterMassKg", "water_mass_kg", "Peso del agua"),
      kilos("boneMassKg", "bone_mass_kg", "Masa ósea"),
      share("proteinPct", "protein_pct", "Proteína"),
      kilos("proteinMassKg", "protein_mass_kg", "Masa proteica"),
    ],
  },
  {
    title: "Resumen",
    fields: [
      {
        key: "bmi",
        api: "bmi",
        label: "IMC",
        unit: "",
        min: 10,
        max: 80,
        places: 1,
      },
      {
        key: "bmrKcal",
        api: "bmr_kcal",
        label: "Metabolismo basal",
        unit: "kcal",
        min: 500,
        max: 5000,
        integer: true,
        places: 0,
      },
      {
        key: "bodyAge",
        api: "body_age",
        label: "Edad corporal",
        unit: "años",
        min: 10,
        max: 100,
        integer: true,
        places: 0,
      },
      kilos("recommendedWeightKg", "recommended_weight_kg", "Peso recomendado"),
    ],
  },
];

export const COMPOSITION_FIELDS: readonly CompositionField[] = COMPOSITION_GROUPS.flatMap(
  (group) => group.fields,
);

export type Composition = Readonly<Record<CompositionKey, number | null>>;

/** "36,1 %", "38,2 kg", "1.967 kcal", "57 años", "18,4". */
export const formatFigure = (field: CompositionField, value: number): string => {
  const number = field.integer ? formatThousands(value) : formatOneDecimal(value);
  return field.unit ? `${number} ${field.unit}` : number;
};

/** In a form field, with a decimal comma and no thousands separator. */
export const fieldText = (value: number | null): string =>
  value === null ? "" : String(value).replace(".", ",");

/** Why a typed figure is refused, or null when it is fine (blank included). */
export const figureError = (field: CompositionField, text: string): string | null => {
  const trimmed = text.trim();
  if (trimmed === "") {
    return null;
  }
  const value = Number(trimmed.replace(",", "."));
  if (!Number.isFinite(value) || value < field.min || value > field.max) {
    return `Entre ${fieldText(field.min)} y ${fieldText(field.max)}.`;
  }
  if (field.integer && !Number.isInteger(value)) {
    return "Sin decimales.";
  }
  return null;
};

/** As the API wants it: a string with the decimals it keeps, a whole number, or null. */
export const toApiFigure = (field: CompositionField, text: string): string | number | null => {
  const trimmed = text.trim();
  if (trimmed === "") {
    return null;
  }
  const value = Number(trimmed.replace(",", "."));
  return field.integer ? value : value.toFixed(field.places);
};
