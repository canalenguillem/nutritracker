import { hasComposition } from "../api/dayExtrasApi";
import { formatDay } from "../features/meals/mealLabels";
import { useWeighIns } from "../features/days/useDayExtras";
import { compositionLine } from "./WaterAndScale";

/** The last weigh-in that came with body composition, if the scale ever gave one. */
export const LatestComposition = () => {
  const weighIns = useWeighIns();
  const latest = (weighIns.data ?? []).filter(hasComposition).at(-1);
  if (!latest) {
    return null;
  }
  const moment = new Date(latest.measuredAt);
  const pad = (value: number): string => String(value).padStart(2, "0");
  const day = `${moment.getFullYear()}-${pad(moment.getMonth() + 1)}-${pad(moment.getDate())}`;

  return (
    <article className="dashboard__card">
      <h2>Composición corporal</h2>
      <p>{compositionLine(latest)}</p>
      <p className="dashboard__disclaimer">
        Báscula de bioimpedancia{latest.source ? ` (${latest.source})` : ""}, {formatDay(day)}. Son
        estimaciones que se mueven con el agua: mira la tendencia, no un día suelto.
      </p>
    </article>
  );
};
