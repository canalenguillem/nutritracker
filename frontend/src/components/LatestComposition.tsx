import { Link } from "react-router-dom";

import { hasComposition } from "../api/dayExtrasApi";
import { formatDay } from "../features/meals/mealLabels";
import { useWeighIns } from "../features/days/useDayExtras";
import { CompositionFigures } from "./CompositionFigures";
import { localDay } from "./WaterAndScale";

/** The last weigh-in that came with body composition, if the scale ever gave one. */
export const LatestComposition = () => {
  const weighIns = useWeighIns();
  const latest = (weighIns.data ?? []).filter(hasComposition).at(-1);
  if (!latest) {
    return null;
  }

  return (
    <article className="dashboard__card">
      <h2>Composición corporal</h2>
      <CompositionFigures entry={latest} />
      <p className="dashboard__disclaimer">
        Báscula de bioimpedancia{latest.source ? ` (${latest.source})` : ""},{" "}
        {formatDay(localDay(latest.measuredAt))}. Son estimaciones que se mueven con el agua: mira
        la tendencia, no un día suelto.{" "}
        <Link className="meal-card__edit" to={`/weights/${latest.id}/edit`}>
          Editar este pesaje
        </Link>
      </p>
    </article>
  );
};
