import { useEffect, useRef, useState, type PointerEvent } from "react";

import { formatKilos, formatMeasuredOn } from "../features/weight/weightLabels";
import type { WeightPoint } from "../types/weight";

const WIDTH = 720;
const HEIGHT = 240;
const PADDING_X = 8;
const PADDING_Y = 18;

interface WeightChartProps {
  readonly points: readonly WeightPoint[];
  readonly targetWeightKg: number | null;
  /** The day the trend would meet the target, drawn as a dashed continuation. */
  readonly reachesTargetOn: string | null;
}

const toOrdinal = (isoDay: string): number => {
  const [year = 0, month = 1, day = 1] = isoDay.split("-").map(Number);

  return Date.UTC(year, month - 1, day) / 86_400_000;
};

/** Where a pointer is across the plot, from 0 at its left edge to 1 at its right. */
const shareOf = (clientX: number, box: DOMRect): number => {
  const x = ((clientX - box.left) / box.width) * WIDTH;
  return Math.min(Math.max((x - PADDING_X) / (WIDTH - PADDING_X * 2), 0), 1);
};

const monthName = new Intl.DateTimeFormat("es-ES", { month: "short", timeZone: "UTC" });

interface MonthBand {
  readonly key: string;
  readonly start: number;
  readonly end: number;
  readonly label: string;
  readonly year: number;
  readonly january: boolean;
}

/** The calendar months the chart spans, cut to its first and last day. */
const monthsBetween = (firstDay: number, lastDay: number): MonthBand[] => {
  const bands: MonthBand[] = [];
  const first = new Date(firstDay * 86_400_000);
  let year = first.getUTCFullYear();
  let month = first.getUTCMonth();
  for (;;) {
    const start = Date.UTC(year, month, 1) / 86_400_000;
    if (start > lastDay) {
      break;
    }
    const end = Date.UTC(year, month + 1, 1) / 86_400_000;
    bands.push({
      key: `${year}-${month}`,
      start: Math.max(start, firstDay),
      end: Math.min(end, lastDay),
      label: monthName.format(new Date(start * 86_400_000)).replace(".", ""),
      year,
      january: month === 0,
    });
    month += 1;
    if (month === 12) {
      month = 0;
      year += 1;
    }
  }
  return bands;
};

/**
 * Every other Monday-to-Sunday week, shaded. Weeks run on across a month's
 * end, as a calendar's do; the months are marked by their own lines.
 */
const shadedWeeks = (firstDay: number, lastDay: number): { start: number; end: number }[] => {
  // Day 0 (1 January 1970) was a Thursday, so Mondays fall at -3 + 7n.
  const firstMonday = firstDay - ((((firstDay + 3) % 7) + 7) % 7);
  const weeks: { start: number; end: number }[] = [];
  for (let monday = firstMonday; monday <= lastDay; monday += 7) {
    // The same weeks stay shaded however the range moves.
    if (Math.floor((monday + 3) / 7) % 2 === 0) {
      weeks.push({ start: Math.max(monday, firstDay), end: Math.min(monday + 7, lastDay) });
    }
  }
  return weeks;
};

/** A window of days on the horizontal axis. */
interface View {
  readonly start: number;
  readonly end: number;
}

/** Closest the chart zooms in, in days. */
const MIN_SPAN = 7;

const PRESETS = [
  ["1 mes", 31],
  ["3 meses", 92],
  ["6 meses", 183],
] as const;

/** Kept inside the whole range and no narrower than a week. */
const clampView = (view: View, full: View): View => {
  const fullSpan = full.end - full.start;
  if (fullSpan <= MIN_SPAN) {
    return full;
  }
  const span = Math.min(Math.max(view.end - view.start, MIN_SPAN), fullSpan);
  const start = Math.min(Math.max(view.start, full.start), full.end - span);
  return { start, end: start + span };
};

/** The pointers on the chart: one drags it sideways, two pinch it. */
interface Gesture {
  readonly pointers: Map<number, number>;
  readonly from: View;
  /** Where the gesture started, as a share of the plot's width. */
  readonly anchor: number;
  /** Between the two fingers when a pinch started, in pixels. */
  readonly distance: number | null;
  readonly startX: number;
  moved: boolean;
}

export const WeightChart = ({ points, targetWeightKg, reachesTargetOn }: WeightChartProps) => {
  // The reading under the pointer, shown in a floating label.
  const [active, setActive] = useState<number | null>(null);
  // null shows everything; a zoom or a drag sets a window of days.
  const [view, setView] = useState<View | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const gesture = useRef<Gesture | null>(null);
  // The wheel handler is added once; it reads the latest zoom through this.
  const zoomRef = useRef<(factor: number, share: number) => void>(() => undefined);

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) {
      return undefined;
    }
    // A trackpad pinch arrives as a wheel with ctrlKey; a plain wheel keeps
    // scrolling the page.
    const onWheel = (event: WheelEvent) => {
      if (!event.ctrlKey && !event.metaKey) {
        return;
      }
      event.preventDefault();
      const box = svg.getBoundingClientRect();
      zoomRef.current(Math.exp(event.deltaY * 0.01), shareOf(event.clientX, box));
    };
    svg.addEventListener("wheel", onWheel, { passive: false });
    return () => svg.removeEventListener("wheel", onWheel);
  });

  if (points.length === 0) {
    return null;
  }

  const days = points.map((point) => toOrdinal(point.measuredOn));
  const lastReadingDay = days[days.length - 1] ?? 0;
  const latest = points[points.length - 1];

  // The projection extends the horizontal range, so the meeting point fits.
  const projectedDay =
    reachesTargetOn !== null && targetWeightKg !== null ? toOrdinal(reachesTargetOn) : null;
  const full: View = {
    start: days[0] ?? 0,
    end: projectedDay !== null ? Math.max(lastReadingDay, projectedDay) : lastReadingDay,
  };
  const shownView = view ? clampView(view, full) : full;
  const firstDay = shownView.start;
  const lastDay = shownView.end;
  const daySpan = Math.max(lastDay - firstDay, 1);
  const zoomed = view !== null && (shownView.start > full.start || shownView.end < full.end);

  // The vertical scale fits what is in view, so zooming in shows the detail.
  const visible = points.filter((_, index) => {
    const day = days[index] ?? 0;
    return day >= firstDay && day <= lastDay;
  });
  const values = (visible.length > 0 ? visible : latest ? [latest] : []).flatMap((point) => [
    point.weightKg,
    point.trendKg,
  ]);
  if (targetWeightKg !== null && projectedDay !== null && projectedDay <= lastDay) {
    values.push(targetWeightKg);
  } else if (targetWeightKg !== null && view === null) {
    values.push(targetWeightKg);
  }
  const lowest = Math.min(...values);
  const highest = Math.max(...values);
  // A flat series would divide by zero, and a hair of range keeps it centred.
  const valueSpan = Math.max(highest - lowest, 0.5);

  const toX = (day: number): number =>
    PADDING_X + ((day - firstDay) / daySpan) * (WIDTH - PADDING_X * 2);
  const months = monthsBetween(firstDay, lastDay);
  const weeks = shadedWeeks(firstDay, lastDay);
  // A month too narrow for its name keeps its band but not its label.
  const labelled = (band: MonthBand): boolean => (band.end - band.start) / daySpan > 0.06;

  const toY = (value: number): number =>
    HEIGHT - PADDING_Y - ((value - lowest) / valueSpan) * (HEIGHT - PADDING_Y * 2);

  const trendPath = points
    .map((point, index) => {
      const command = index === 0 ? "M" : "L";
      const x = toX(days[index] ?? firstDay).toFixed(1);

      return `${command}${x} ${toY(point.trendKg).toFixed(1)}`;
    })
    .join(" ");

  const summary =
    `Evolución del peso entre ${points[0]?.measuredOn} y ` +
    `${latest?.measuredOn}, de ${lowest.toFixed(1)} a ${highest.toFixed(1)} kilos.` +
    (reachesTargetOn !== null ? ` La tendencia alcanzaría el objetivo el ${reachesTargetOn}.` : "");

  const zoomFrom = (from: View, factor: number, share: number) => {
    const span = from.end - from.start;
    const anchorDay = from.start + share * span;
    const nextSpan = span * factor;
    const next = clampView(
      { start: anchorDay - share * nextSpan, end: anchorDay - share * nextSpan + nextSpan },
      full,
    );
    setView(next.start <= full.start && next.end >= full.end ? null : next);
  };
  zoomRef.current = (factor, share) => zoomFrom(shownView, factor, share);

  const showLast = (spanDays: number) => {
    setActive(null);
    // A few days past the last reading, so it is not on the very edge.
    const end = Math.min(lastReadingDay + 3, full.end);
    zoomFrom({ start: end - spanDays, end }, 1, 1);
  };

  // The nearest reading in view along the horizontal axis, so a dot need not be hit exactly.
  const pick = (clientX: number) => {
    const box = svgRef.current?.getBoundingClientRect();
    if (!box) {
      return;
    }
    const x = ((clientX - box.left) / box.width) * WIDTH;
    let nearest: number | null = null;
    days.forEach((day, index) => {
      if (day < firstDay || day > lastDay) {
        return;
      }
      if (nearest === null || Math.abs(toX(day) - x) < Math.abs(toX(days[nearest] ?? 0) - x)) {
        nearest = index;
      }
    });
    setActive(nearest);
  };

  const onPointerDown = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const pointers = new Map(gesture.current?.pointers ?? []);
    pointers.set(event.pointerId, event.clientX);
    const [first, second] = [...pointers.values()];
    const pinch = pointers.size >= 2 && first !== undefined && second !== undefined;
    gesture.current = {
      pointers,
      from: shownView,
      anchor: shareOf(pinch ? (first + second) / 2 : event.clientX, box),
      distance: pinch ? Math.max(Math.abs(first - second), 1) : null,
      startX: event.clientX,
      moved: false,
    };
    if (pinch) {
      setActive(null);
    } else {
      pick(event.clientX);
    }
  };

  const onPointerMove = (event: PointerEvent<SVGSVGElement>) => {
    const current = gesture.current;
    if (!current || !current.pointers.has(event.pointerId)) {
      // Just hovering with a mouse.
      if (event.pointerType === "mouse") {
        pick(event.clientX);
      }
      return;
    }
    current.pointers.set(event.pointerId, event.clientX);
    const box = event.currentTarget.getBoundingClientRect();
    const [first, second] = [...current.pointers.values()];
    if (current.distance !== null && first !== undefined && second !== undefined) {
      const distance = Math.max(Math.abs(first - second), 1);
      zoomFrom(current.from, current.distance / distance, current.anchor);
      return;
    }
    const dx = event.clientX - current.startX;
    if (!current.moved && Math.abs(dx) < 5) {
      pick(event.clientX);
      return;
    }
    current.moved = true;
    setActive(null);
    const span = current.from.end - current.from.start;
    const shift = (-dx / (box.width * (1 - (2 * PADDING_X) / WIDTH))) * span;
    const next = clampView(
      { start: current.from.start + shift, end: current.from.end + shift },
      full,
    );
    setView(view === null && span >= full.end - full.start ? null : next);
  };

  const onPointerEnd = (event: PointerEvent<SVGSVGElement>) => {
    const current = gesture.current;
    if (!current) {
      return;
    }
    current.pointers.delete(event.pointerId);
    if (current.pointers.size === 0) {
      gesture.current = null;
    } else {
      // From a pinch back to one finger: carry on from where the view is now.
      const [left] = [...current.pointers.values()];
      gesture.current = {
        pointers: current.pointers,
        from: shownView,
        anchor: current.anchor,
        distance: null,
        startX: left ?? event.clientX,
        moved: true,
      };
    }
  };

  const shown = active !== null ? points[active] : undefined;
  const shownX = active !== null ? toX(days[active] ?? firstDay) : 0;
  const shownY = shown ? toY(shown.weightKg) : 0;

  return (
    <figure className="weight-chart">
      <div className="weight-chart__zoom" role="group" aria-label="Zoom de la gráfica">
        {PRESETS.map(([label, span]) =>
          full.end - full.start > span ? (
            <button
              key={label}
              type="button"
              className="weight-chart__zoom-button"
              onClick={() => showLast(span)}
            >
              {label}
            </button>
          ) : null,
        )}
        <button
          type="button"
          className="weight-chart__zoom-button"
          onClick={() => {
            setActive(null);
            setView(null);
          }}
          disabled={!zoomed}
        >
          Todo
        </button>
        <span className="weight-chart__zoom-steps">
          <button
            type="button"
            className="weight-chart__zoom-button"
            aria-label="Acercar"
            onClick={() => zoomFrom(shownView, 0.5, 0.5)}
            disabled={daySpan <= MIN_SPAN}
          >
            +
          </button>
          <button
            type="button"
            className="weight-chart__zoom-button"
            aria-label="Alejar"
            onClick={() => zoomFrom(shownView, 2, 0.5)}
            disabled={!zoomed}
          >
            −
          </button>
        </span>
      </div>
      <div className="weight-chart__months" aria-hidden="true">
        {months.filter(labelled).map((band, index) => (
          <span
            key={band.key}
            className="weight-chart__month"
            style={{ left: `${(toX((band.start + band.end) / 2) / WIDTH) * 100}%` }}
          >
            {/* The year on the first name shown and on every January. */}
            {index === 0 || band.january ? <small>{band.year}</small> : null}
            {band.label}
          </span>
        ))}
      </div>
      <div className="weight-chart__plot">
        <svg
          ref={svgRef}
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          role="img"
          aria-label={summary}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerEnd}
          onPointerCancel={onPointerEnd}
          onDoubleClick={() => setView(null)}
          // A finger lifting also "leaves"; keep the label until the next touch.
          onPointerLeave={(event) => {
            if (event.pointerType !== "touch") {
              onPointerEnd(event);
              setActive(null);
            }
          }}
        >
          {weeks.map((week) => (
            <rect
              key={week.start}
              className="weight-chart__week"
              x={toX(week.start)}
              y={0}
              width={Math.max(toX(week.end) - toX(week.start), 0)}
              height={HEIGHT}
            />
          ))}
          {months.slice(1).map((band) => (
            <line
              key={`${band.key}-edge`}
              className="weight-chart__month-edge"
              x1={toX(band.start)}
              x2={toX(band.start)}
              y1={0}
              y2={HEIGHT}
            />
          ))}

          {targetWeightKg !== null ? (
            <line
              className="weight-chart__target"
              x1={PADDING_X}
              x2={WIDTH - PADDING_X}
              y1={toY(targetWeightKg)}
              y2={toY(targetWeightKg)}
            />
          ) : null}

          {points.length > 1 ? <path className="weight-chart__trend" d={trendPath} /> : null}

          {projectedDay !== null && targetWeightKg !== null && latest ? (
            <>
              <line
                className="weight-chart__projection"
                x1={toX(lastReadingDay)}
                y1={toY(latest.trendKg)}
                x2={toX(projectedDay)}
                y2={toY(targetWeightKg)}
              />
              <circle
                className="weight-chart__goal"
                cx={toX(projectedDay)}
                cy={toY(targetWeightKg)}
                r={5}
              />
            </>
          ) : null}

          {points.map((point, index) => (
            <circle
              key={point.measuredOn}
              className="weight-chart__reading"
              cx={toX(days[index] ?? firstDay)}
              cy={toY(point.weightKg)}
              r={3}
            />
          ))}

          {shown ? (
            <>
              <line
                className="weight-chart__guide"
                x1={shownX}
                x2={shownX}
                y1={PADDING_Y / 2}
                y2={HEIGHT - PADDING_Y / 2}
              />
              <circle className="weight-chart__active" cx={shownX} cy={shownY} r={5} />
            </>
          ) : null}
        </svg>
        {shown ? (
          <div
            className={
              shownX > WIDTH * 0.75
                ? "weight-chart__tooltip weight-chart__tooltip--left"
                : shownX < WIDTH * 0.25
                  ? "weight-chart__tooltip weight-chart__tooltip--right"
                  : shownY < HEIGHT * 0.35
                    ? "weight-chart__tooltip weight-chart__tooltip--below"
                    : "weight-chart__tooltip"
            }
            style={{ left: `${(shownX / WIDTH) * 100}%`, top: `${(shownY / HEIGHT) * 100}%` }}
            aria-hidden="true"
          >
            <span className="weight-chart__tooltip-day">{formatMeasuredOn(shown.measuredOn)}</span>
            <strong>{formatKilos(shown.weightKg)}</strong>
            <span className="weight-chart__tooltip-trend">
              tendencia {formatKilos(shown.trendKg)}
            </span>
          </div>
        ) : null}
      </div>
      <figcaption>
        <span className="weight-chart__key weight-chart__key--trend">Tendencia</span>
        <span className="weight-chart__key weight-chart__key--reading">
          Lo que marcó la báscula
        </span>
        {targetWeightKg !== null ? (
          <span className="weight-chart__key weight-chart__key--target">Objetivo</span>
        ) : null}
        {projectedDay !== null ? (
          <span className="weight-chart__key weight-chart__key--projection">A este ritmo</span>
        ) : null}
      </figcaption>
    </figure>
  );
};
