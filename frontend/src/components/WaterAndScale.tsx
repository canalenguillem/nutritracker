import { Link } from "react-router-dom";

import { hasComposition } from "../api/dayExtrasApi";
import { formatOneDecimal, formatThousands } from "../features/days/formatting";
import { useDayWater, useWeighIns } from "../features/days/useDayExtras";
import { formatTime } from "../features/meals/mealLabels";
import { CompositionFigures } from "./CompositionFigures";

export const localDay = (instant: string): string => {
  const moment = new Date(instant);
  const pad = (value: number): string => String(value).padStart(2, "0");
  return `${moment.getFullYear()}-${pad(moment.getMonth() + 1)}-${pad(moment.getDate())}`;
};

interface DayProps {
  readonly day: string;
}

/** The day's water; nothing at all when none was logged. */
export const WaterCard = ({ day }: DayProps) => {
  const water = useDayWater(day);
  if (!water.data || water.data.totalMl === 0) {
    return null;
  }
  return (
    <div className="sleep">
      <p className="sleep__label">Agua</p>
      <p className="sleep__value">{formatThousands(water.data.totalMl)} ml</p>
      <p className="sleep__detail">
        {water.data.entries
          .map((entry) => `${formatTime(entry.drunkAt)} ${formatThousands(entry.ml)} ml`)
          .join(" · ")}
      </p>
    </div>
  );
};

/** What the bioimpedance scale said that morning; nothing when it said nothing. */
export const ScaleCard = ({ day }: DayProps) => {
  const weighIns = useWeighIns();
  const entry = (weighIns.data ?? []).filter((item) => localDay(item.measuredAt) === day).at(-1);
  if (!entry || !hasComposition(entry)) {
    return null;
  }
  return (
    <div className="sleep">
      <p className="sleep__label">Báscula</p>
      <p className="sleep__value">{formatOneDecimal(entry.weightKg)} kg</p>
      <CompositionFigures entry={entry} />
      {entry.source ? <p className="sleep__notes">{entry.source}</p> : null}
      {entry.notes ? <p className="sleep__notes">{entry.notes}</p> : null}
      <div className="sleep__actions">
        <Link className="meal-card__edit" to={`/weights/${entry.id}/edit`}>
          Editar
        </Link>
      </div>
    </div>
  );
};
