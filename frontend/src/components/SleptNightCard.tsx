import { Link } from "react-router-dom";

import { formatMinutes, formatSignedMinutes } from "../features/days/formatting";
import { formatTime } from "../features/meals/mealLabels";
import { formatSleepLength, getQualityLabel } from "../features/sleep/sleepLabels";
import { useDeleteNight, useNight } from "../features/sleep/useSleep";
import type { SleptNight } from "../types/sleep";

interface SleptNightCardProps {
  readonly day: string;
  readonly isToday: boolean;
}

const PHASES = [
  ["light", "Ligero", "lightMinutes"],
  ["deep", "Profundo", "deepMinutes"],
  ["rem", "REM", "remMinutes"],
] as const;

const PhaseBar = ({ night }: { readonly night: SleptNight }) => {
  const phases = PHASES.map(([key, label, field]) => ({
    key,
    label,
    minutes: night.watch[field],
  }));
  const total = phases.reduce((sum, phase) => sum + (phase.minutes ?? 0), 0);
  if (total === 0) {
    return null;
  }

  return (
    <div className="zone-bar">
      <div
        className="zone-bar__track"
        role="img"
        aria-label={phases
          .map((phase) =>
            phase.minutes === null ? `${phase.label} sin datos` : `${phase.label} ${phase.minutes} min`,
          )
          .join(", ")}
      >
        {phases.map((phase) =>
          phase.minutes ? (
            <span
              key={phase.key}
              className={`zone-bar__part sleep-phase--${phase.key}`}
              style={{ flexGrow: phase.minutes }}
            />
          ) : null,
        )}
      </div>
      <ul className="zone-bar__legend">
        {phases.map((phase) => (
          <li key={phase.key}>
            <span className={`zone-bar__dot sleep-phase--${phase.key}`} aria-hidden="true" />
            {phase.label}:{" "}
            {phase.minutes === null
              ? "sin datos"
              : `${formatMinutes(phase.minutes)} (${Math.round((phase.minutes / total) * 100)} %)`}
          </li>
        ))}
      </ul>
    </div>
  );
};

/** "1 despertar (13 min) · FC media 70 · Regularidad −5 min sobre tu media". */
const watchFacts = (night: SleptNight): string | null => {
  const watch = night.watch;
  const parts: string[] = [];
  if (watch.awakeCount !== null) {
    const times =
      watch.awakeCount === 0
        ? "Sin despertares"
        : `${watch.awakeCount} ${watch.awakeCount === 1 ? "despertar" : "despertares"}`;
    parts.push(watch.awakeMinutes ? `${times} (${watch.awakeMinutes} min)` : times);
  }
  if (watch.hrAvg !== null) {
    parts.push(`FC media ${watch.hrAvg}`);
  }
  if (watch.regularityOffsetMin !== null) {
    parts.push(`Regularidad ${formatSignedMinutes(watch.regularityOffsetMin)} sobre tu media`);
  }
  return parts.length ? parts.join(" · ") : null;
};

export const SleptNightCard = ({ day, isToday }: SleptNightCardProps) => {
  const night = useNight(day);
  const deleteNight = useDeleteNight();

  if (night.isPending) {
    return null;
  }

  if (!night.data) {
    return (
      <div className="sleep sleep--empty">
        <p className="sleep__label">Sueño</p>
        <p className="sleep__detail">
          {isToday
            ? "No has apuntado cuánto dormiste anoche."
            : "No apuntaste el sueño de esa noche."}{" "}
          {isToday ? <Link to="/sleep/new">Añadirlo</Link> : null}
        </p>
      </div>
    );
  }

  const slept = night.data;
  const asleep = slept.watch.asleepMinutes;
  const facts = watchFacts(slept);
  const device = [slept.watch.label ? `«${slept.watch.label}»` : null, slept.watch.source]
    .filter(Boolean)
    .join(" · ");

  return (
    <div className="sleep">
      <div className="sleep__head">
        <div>
          <p className="sleep__label">Sueño</p>
          <p className="sleep__value">
            {asleep !== null ? formatMinutes(asleep) : formatSleepLength(slept.hours)}
          </p>
        </div>
        {slept.quality ? (
          <span
            className={`sleep__quality sleep__quality--${slept.quality}`}
            title="Cómo dijiste que dormiste"
          >
            Según tú: {getQualityLabel(slept.quality)}
          </span>
        ) : null}
      </div>

      <p className="sleep__detail">
        De las {formatTime(slept.startedAt)} a las {formatTime(slept.endedAt)}.{" "}
        {asleep !== null
          ? `En la cama ${formatSleepLength(slept.hours)}, dormido ${formatMinutes(asleep)}.`
          : `${formatSleepLength(slept.hours)} en la cama.`}
      </p>

      <PhaseBar night={slept} />

      {facts ? <p className="sleep__detail">{facts}</p> : null}
      {device ? <p className="sleep__detail">Reloj: {device}</p> : null}

      {slept.notes ? <p className="sleep__notes">{slept.notes}</p> : null}

      <div className="sleep__actions">
        <Link className="meal-card__edit" to={`/sleep/${slept.id}/edit`}>
          Editar
        </Link>
        <button
          className="sleep__remove"
          type="button"
          onClick={() => deleteNight.mutate(slept.id)}
          disabled={deleteNight.isPending}
        >
          {deleteNight.isPending ? "Borrando…" : "Borrar"}
        </button>
      </div>
    </div>
  );
};
