/** Shared Spanish formats for what the watch and the scale record. */

/** 3284 → "54:44"; past an hour, "1:02:05". */
export const formatSeconds = (seconds: number): string => {
  const total = Math.max(0, Math.round(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = total % 60;
  const pad = (value: number): string => String(value).padStart(2, "0");
  return hours > 0 ? `${hours}:${pad(minutes)}:${pad(rest)}` : `${minutes}:${pad(rest)}`;
};

/** "54:44" or "54" (minutes) → seconds; null when blank, NaN when unreadable. */
export const parseSeconds = (value: string): number | null => {
  const trimmed = value.trim();
  if (!trimmed) {
    return null;
  }
  const parts = trimmed.split(":").map((part) => Number(part));
  if (parts.some((part) => !Number.isInteger(part) || part < 0)) {
    return Number.NaN;
  }
  if (parts.length === 1) {
    return (parts[0] ?? 0) * 60;
  }
  if (parts.length === 2) {
    const [minutes = 0, seconds = 0] = parts;
    return seconds < 60 ? minutes * 60 + seconds : Number.NaN;
  }
  const [hours = 0, minutes = 0, seconds = 0] = parts;
  return minutes < 60 && seconds < 60 ? hours * 3600 + minutes * 60 + seconds : Number.NaN;
};

/** 425 minutes → "7 h 5 min". */
export const formatMinutes = (minutes: number): string => {
  const hours = Math.floor(minutes / 60);
  const rest = Math.round(minutes % 60);
  if (hours === 0) {
    return `${rest} min`;
  }
  return rest === 0 ? `${hours} h` : `${hours} h ${rest} min`;
};

/** One decimal, with the comma: 6,5. */
export const formatOneDecimal = (value: number): string =>
  new Intl.NumberFormat("es-ES", { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(
    value,
  );

/** Thousands with a dot, as written here: 1.234. Intl leaves four digits alone. */
export const formatThousands = (value: number): string => {
  const rounded = Math.round(value);
  const sign = rounded < 0 ? "−" : "";
  return sign + String(Math.abs(rounded)).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
};

/** −5 → "−5 min", 12 → "+12 min". */
export const formatSignedMinutes = (minutes: number): string =>
  minutes === 0 ? "0 min" : `${minutes > 0 ? "+" : "−"}${Math.abs(minutes)} min`;

export const percent = (part: number, whole: number): number =>
  whole > 0 ? Math.round((part / whole) * 100) : 0;
