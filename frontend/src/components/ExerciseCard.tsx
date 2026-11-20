import { Link } from "react-router-dom";

import {
  formatOneDecimal,
  formatSeconds,
  formatThousands,
} from "../features/days/formatting";
import { formatDuration, getIntensityLabel } from "../features/exercises/exerciseLabels";
import { formatEnergy, formatTime } from "../features/meals/mealLabels";
import type { Exercise, HeartZone } from "../types/exercise";

interface ExerciseCardProps {
  readonly exercise: Exercise;
  readonly onDelete: (exerciseId: string) => void;
  readonly isDeleting: boolean;
}

/** Mi Fitness names, lightest effort first. */
const ZONES: readonly (readonly [HeartZone, string])[] = [
  ["light", "Ligero"],
  ["intensive", "Intensivo"],
  ["aerobic", "Aeróbico"],
  ["anaerobic", "Anaeróbico"],
  ["vo2max", "VO2 max"],
];

/** Where the calories that count came from, said plainly. */
const caloriesOrigin = (exercise: Exercise): string => {
  const kind = exercise.caloriesKind === "active" ? "Kcal activas" : "Kcal totales";
  if (exercise.confirmedCalories !== null) {
    if (exercise.watch.adjusted) {
      return `${kind}: ajustadas`;
    }
    return `${kind}: ${exercise.source === "device" ? "del reloj" : "tuyas"}`;
  }
  return exercise.estimatedCalories !== null
    ? "Kcal estimadas"
    : "Sin estimar: falta tu peso";
};

/** "Reloj: 08:35 · 54:44 · 546 activas / 641 totales · FC 126/168". */
const watchLine = (exercise: Exercise): string | null => {
  const watch = exercise.watch;
  const parts: string[] = [];
  if (watch.start) {
    parts.push(formatTime(watch.start));
  }
  if (watch.durationS !== null) {
    parts.push(formatSeconds(watch.durationS));
  }
  const kcal = [
    watch.kcalActive !== null ? `${formatThousands(watch.kcalActive)} activas` : null,
    watch.kcalTotal !== null ? `${formatThousands(watch.kcalTotal)} totales` : null,
  ].filter(Boolean);
  if (kcal.length) {
    parts.push(kcal.join(" / "));
  }
  if (watch.hrAvg !== null || watch.hrMax !== null) {
    parts.push(`FC ${watch.hrAvg ?? "–"}/${watch.hrMax ?? "–"}`);
  }
  return parts.length ? `Reloj: ${parts.join(" · ")}` : null;
};

const effortLine = (exercise: Exercise): string | null => {
  const watch = exercise.watch;
  const parts = [
    watch.aerobicTe !== null ? `Efecto aeróbico ${formatOneDecimal(watch.aerobicTe)}` : null,
    watch.anaerobicTe !== null ? `anaeróbico ${formatOneDecimal(watch.anaerobicTe)}` : null,
    watch.trainingLoad !== null ? `Carga ${watch.trainingLoad}` : null,
    watch.recoveryHours !== null ? `Recuperación ${watch.recoveryHours} h` : null,
    exercise.steps !== null ? `${formatThousands(exercise.steps)} pasos` : null,
  ].filter((part): part is string => part !== null);
  return parts.length ? parts.join(" · ") : null;
};

const ZoneBar = ({ exercise }: { readonly exercise: Exercise }) => {
  const zones = ZONES.map(([zone, label]) => ({
    zone,
    label,
    seconds: exercise.watch.zones[zone] ?? 0,
  }));
  const total = zones.reduce((sum, zone) => sum + zone.seconds, 0);
  if (total === 0) {
    return null;
  }

  return (
    <div className="zone-bar">
      <div
        className="zone-bar__track"
        role="img"
        aria-label={zones.map((zone) => `${zone.label} ${formatSeconds(zone.seconds)}`).join(", ")}
      >
        {zones.map((zone) =>
          zone.seconds > 0 ? (
            <span
              key={zone.zone}
              className={`zone-bar__part zone-bar__part--${zone.zone}`}
              style={{ flexGrow: zone.seconds }}
            />
          ) : null,
        )}
      </div>
      <ul className="zone-bar__legend">
        {zones.map((zone) => (
          <li key={zone.zone}>
            <span className={`zone-bar__dot zone-bar__part--${zone.zone}`} aria-hidden="true" />
            {zone.label} {formatSeconds(zone.seconds)}
          </li>
        ))}
      </ul>
    </div>
  );
};

export const ExerciseCard = ({ exercise, onDelete, isDeleting }: ExerciseCardProps) => {
  const recorded = watchLine(exercise);
  const effort = effortLine(exercise);

  return (
    <article className="meal-card">
      <header className="meal-card__header">
        <div>
          <p className="meal-card__type">{exercise.activityName}</p>
          <p className="meal-card__time">
            {formatTime(exercise.performedAt)} · {formatDuration(exercise.durationMinutes)} ·{" "}
            {getIntensityLabel(exercise.intensity)}
          </p>
          {recorded ? <p className="exercise-card__watch">{recorded}</p> : null}
        </div>
        <div className="meal-card__energy">
          {/* Nothing spent reads as "0", never as "−0". */}
          <strong>
            {exercise.countedCalories === 0
              ? "0"
              : `−${formatEnergy(exercise.countedCalories)}`}
          </strong>
          <span>kcal</span>
        </div>
      </header>

      {exercise.watch.adjusted ? (
        <p className="exercise-card__adjusted">
          <span className="tag tag--warning">Ajustado</span>
          {exercise.watch.adjustReason ? ` ${exercise.watch.adjustReason}` : null}
        </p>
      ) : null}

      <ZoneBar exercise={exercise} />

      {effort ? <p className="exercise-card__effort">{effort}</p> : null}

      {exercise.notes ? <p className="exercise-card__notes">{exercise.notes}</p> : null}

      <footer className="meal-card__footer">
        <p className="meal-card__macros">{caloriesOrigin(exercise)}</p>
        <div className="meal-card__actions">
          <Link className="meal-card__edit" to={`/exercises/${exercise.id}/edit`}>
            Editar
          </Link>
          <button
            className="meal-card__delete"
            type="button"
            onClick={() => onDelete(exercise.id)}
            disabled={isDeleting}
          >
            {isDeleting ? "Borrando…" : "Borrar"}
          </button>
        </div>
      </footer>
    </article>
  );
};
