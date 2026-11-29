import { hasComposition, type WeighIn } from "../api/dayExtrasApi";
import { formatOneDecimal } from "../features/days/formatting";
import { formatMeasuredOn } from "../features/weight/weightLabels";
import { SCALE_MODE_LABELS } from "../features/weight/composition";
import { localDay } from "./WaterAndScale";

const WIDTH = 720;
const HEIGHT = 120;
const PADDING_X = 10;
const PADDING_Y = 14;

interface Reading {
  readonly day: string;
  readonly ordinal: number;
  readonly value: number;
  readonly athlete: boolean;
  /** The mode as a group: readings only join others taken the same way. */
  readonly mode: string;
  /** Worked out from the weight and the fat percentage, not given by the scale. */
  readonly derived: boolean;
}

interface Series {
  readonly key: string;
  readonly title: string;
  readonly unit: string;
  readonly read: (entry: WeighIn) => { value: number; derived: boolean } | null;
}

const SERIES: readonly Series[] = [
  {
    key: "fat-mass",
    title: "Masa grasa",
    unit: "kg",
    read: (entry) => {
      if (entry.fatMassKg !== null) {
        return { value: entry.fatMassKg, derived: false };
      }
      return entry.bodyFatPct !== null
        ? { value: (entry.weightKg * entry.bodyFatPct) / 100, derived: true }
        : null;
    },
  },
  {
    key: "fat-pct",
    title: "Grasa",
    unit: "%",
    read: (entry) =>
      entry.bodyFatPct !== null ? { value: entry.bodyFatPct, derived: false } : null,
  },
  {
    key: "muscle",
    title: "Músculo",
    unit: "kg",
    read: (entry) => (entry.muscleKg !== null ? { value: entry.muscleKg, derived: false } : null),
  },
];

const toOrdinal = (isoDay: string): number => {
  const [year = 0, month = 1, day = 1] = isoDay.split("-").map(Number);
  return Date.UTC(year, month - 1, day) / 86_400_000;
};

/** Runs of consecutive readings in one mode: a line never joins two modes. */
const runs = (readings: readonly Reading[]): Reading[][] =>
  readings.reduce<Reading[][]>((all, reading) => {
    const last = all.at(-1);
    if (last && last[0]?.mode === reading.mode) {
      last.push(reading);
    } else {
      all.push([reading]);
    }
    return all;
  }, []);

const Panel = ({
  series,
  readings,
  apart,
  firstDay,
  daySpan,
}: {
  readonly series: Series;
  /** Readings in the latest mode: the only ones drawn, so the scale fits them. */
  readonly readings: readonly Reading[];
  /** Readings in another mode, listed beside the panel instead of drawn. */
  readonly apart: readonly Reading[];
  readonly firstDay: number;
  readonly daySpan: number;
}) => {
  const values = readings.map((reading) => reading.value);
  const lowest = Math.min(...values);
  const highest = Math.max(...values);
  const valueSpan = Math.max(highest - lowest, 1);
  const middle = (highest + lowest) / 2;
  const bottom = middle - valueSpan / 2;

  const toX = (ordinal: number): number =>
    PADDING_X + ((ordinal - firstDay) / daySpan) * (WIDTH - PADDING_X * 2);
  const toY = (value: number): number =>
    HEIGHT - PADDING_Y - ((value - bottom) / valueSpan) * (HEIGHT - PADDING_Y * 2);

  const latest = readings.at(-1);
  const figure = (value: number) => `${formatOneDecimal(value)} ${series.unit}`;
  const describe = (reading: Reading) =>
    `${formatMeasuredOn(reading.day)}: ${figure(reading.value)}` +
    `${reading.derived ? " (calculada)" : ""}` +
    `${reading.athlete ? `, ${SCALE_MODE_LABELS.athlete.toLowerCase()}` : ""}` +
    `${reading.mode === "unknown" ? ", modo sin indicar" : ""}` +
    `${reading.mode === "normal" && readings[0]?.mode !== "normal" ? ", modo normal" : ""}`;

  return (
    <div className="composition-chart__panel">
      <p className="composition-chart__title">
        <strong>{series.title}</strong>
        {latest ? <span> {figure(latest.value)}</span> : null}
        <span className="composition-chart__range">
          {readings.length > 1 ? ` de ${figure(lowest)} a ${figure(highest)}` : ""}
        </span>
      </p>
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-label={`${series.title}. ${readings.map(describe).join("; ")}.`}
      >
        {runs(readings).map((run) =>
          run.length > 1 ? (
            <path
              key={`${run[0]?.day}-line`}
              className={
                run[0]?.athlete
                  ? "composition-chart__line composition-chart__line--athlete"
                  : "composition-chart__line"
              }
              d={run
                .map(
                  (reading, index) =>
                    `${index === 0 ? "M" : "L"}${toX(reading.ordinal).toFixed(1)} ${toY(reading.value).toFixed(1)}`,
                )
                .join(" ")}
            />
          ) : null,
        )}
        {readings.map((reading) =>
          reading.athlete ? (
            <rect
              key={reading.day}
              className="composition-chart__point composition-chart__point--athlete"
              x={toX(reading.ordinal) - 5}
              y={toY(reading.value) - 5}
              width={10}
              height={10}
            >
              <title>{describe(reading)}</title>
            </rect>
          ) : (
            <circle
              key={reading.day}
              className={
                reading.derived
                  ? "composition-chart__point composition-chart__point--derived"
                  : "composition-chart__point"
              }
              cx={toX(reading.ordinal)}
              cy={toY(reading.value)}
              r={5}
            >
              <title>{describe(reading)}</title>
            </circle>
          ),
        )}
      </svg>
      {apart.length > 0 ? (
        <p className="composition-chart__apart">
          No comparables, aparte: {apart.map(describe).join(" · ")}
        </p>
      ) : null}
    </div>
  );
};

/** Fat in kilos and percent, and muscle, with the athlete-mode readings set apart. */
export const CompositionChart = ({ entries }: { readonly entries: readonly WeighIn[] }) => {
  const measured = entries.filter(hasComposition);
  if (measured.length < 2) {
    return null;
  }

  // The latest mode is the one drawn; fat and muscle from another are not comparable.
  const currentMode = measured.at(-1)?.scaleMode ?? "unknown";
  const panels = SERIES.map((series) => ({
    series,
    all: measured.flatMap((entry): Reading[] => {
      const read = series.read(entry);
      if (read === null) {
        return [];
      }
      const day = localDay(entry.measuredAt);
      return [
        {
          day,
          ordinal: toOrdinal(day),
          value: read.value,
          derived: read.derived,
          athlete: entry.scaleMode === "athlete",
          mode: entry.scaleMode ?? "unknown",
        },
      ];
    }),
  }))
    .map((panel) => ({
      series: panel.series,
      readings: panel.all.filter((reading) => reading.mode === currentMode),
      apart: panel.all.filter((reading) => reading.mode !== currentMode),
    }))
    .filter((panel) => panel.readings.length > 0);
  if (panels.length === 0) {
    return null;
  }

  const ordinals = panels.flatMap((panel) => panel.readings.map((reading) => reading.ordinal));
  const firstDay = Math.min(...ordinals);
  const daySpan = Math.max(Math.max(...ordinals) - firstDay, 1);
  const drawnAthlete = currentMode === "athlete";
  const anyApart = panels.some((panel) => panel.apart.length > 0);
  const anyDerived = panels.some((panel) => panel.readings.some((reading) => reading.derived));
  const firstShown = panels[0]?.readings[0]?.day;
  const lastShown = panels[0]?.readings.at(-1)?.day;

  return (
    <article className="dashboard__card">
      <h2>Evolución de la composición</h2>
      {firstShown && lastShown ? (
        <p className="composition-chart__span">
          Del {formatMeasuredOn(firstShown)} al {formatMeasuredOn(lastShown)}
        </p>
      ) : null}
      <figure className="composition-chart">
        {panels.map((panel) => (
          <Panel
            key={panel.series.key}
            series={panel.series}
            readings={panel.readings}
            apart={panel.apart}
            firstDay={firstDay}
            daySpan={daySpan}
          />
        ))}
        <figcaption>
          {drawnAthlete ? (
            <span className="composition-chart__key composition-chart__key--athlete">
              Modo atleta
            </span>
          ) : (
            <span className="composition-chart__key composition-chart__key--normal">
              {currentMode === "normal" ? "Modo normal" : "Modo sin indicar"}
            </span>
          )}
          {anyApart ? (
            <span>Solo se dibujan los pesajes en el modo del último</span>
          ) : null}
          {anyDerived ? (
            <span className="composition-chart__key composition-chart__key--derived">
              Masa grasa calculada: peso × % de grasa
            </span>
          ) : null}
        </figcaption>
      </figure>
    </article>
  );
};
