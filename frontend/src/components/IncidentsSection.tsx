import type { EventType } from "../api/dayExtrasApi";
import { useDayEvents, useDeleteDayEvent } from "../features/days/useDayExtras";
import { formatTime } from "../features/meals/mealLabels";

const EVENT_LABELS: Readonly<Record<EventType, string>> = {
  calambre: "Calambre",
  despertar_nocturno: "Despertar nocturno",
  dolor: "Dolor",
  sintoma: "Síntoma",
  otro: "Otro",
};

interface IncidentsSectionProps {
  readonly day: string;
}

/** Cramps, wakings in the night, pains: only shown when there are any. */
export const IncidentsSection = ({ day }: IncidentsSectionProps) => {
  const events = useDayEvents(day);
  const remove = useDeleteDayEvent(day);

  if (!events.data || events.data.length === 0) {
    return null;
  }

  return (
    <div className="dashboard__meals">
      <h2>Incidencias</h2>
      {events.data.map((event) => (
        <article className="meal-card incident" key={event.id}>
          <header className="meal-card__header">
            <div>
              <p className="meal-card__type">{EVENT_LABELS[event.type]}</p>
              <p className="meal-card__time">
                {[
                  event.occurredAt ? formatTime(event.occurredAt) : "Sin hora",
                  event.bodyPart,
                  event.severity !== null ? `Intensidad ${event.severity}/5` : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </div>
          </header>
          {event.notes ? <p className="exercise-card__notes">{event.notes}</p> : null}
          <footer className="meal-card__footer">
            <span />
            <div className="meal-card__actions">
              <button
                className="meal-card__delete"
                type="button"
                onClick={() => remove.mutate(event.id)}
                disabled={remove.isPending}
              >
                {remove.isPending && remove.variables === event.id ? "Borrando…" : "Borrar"}
              </button>
            </div>
          </footer>
        </article>
      ))}
    </div>
  );
};
