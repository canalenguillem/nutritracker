import type { FoodSource, Meal } from "../../types/meal";

export const foodSourceLabels: Readonly<Record<FoodSource, string>> = {
  label: "Etiqueta",
  weighed: "Pesado",
  estimated: "Estimado",
  recipe: "Receta",
};

export const foodSourceOptions = [
  { value: "", label: "Sin dato" },
  { value: "label", label: "Etiqueta (de un envase)" },
  { value: "weighed", label: "Pesado (kcal de tabla)" },
  { value: "estimated", label: "Estimado (a ojo o por foto)" },
  { value: "recipe", label: "Receta guardada" },
] as const;

export type SourceShare = { readonly key: FoodSource | "unknown"; readonly label: string; readonly kcal: number };

/** How the day's kcal split by where their figures came from, largest first. */
export const kcalBySource = (meals: readonly Meal[]): SourceShare[] => {
  const totals = new Map<FoodSource | "unknown", number>();
  for (const meal of meals) {
    for (const item of meal.items) {
      const key = item.source ?? "unknown";
      totals.set(key, (totals.get(key) ?? 0) + item.kcal);
    }
  }
  return [...totals.entries()]
    .filter(([, kcal]) => kcal > 0)
    .map(([key, kcal]) => ({
      key,
      label: key === "unknown" ? "Sin dato" : foodSourceLabels[key],
      kcal,
    }))
    .sort((a, b) => b.kcal - a.kcal);
};
