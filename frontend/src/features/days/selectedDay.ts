import { useSearchParams } from "react-router-dom";

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

/**
 * The day being worked on, carried in the address.
 *
 * Someone reading Wednesday and adding a meal means Wednesday, not today. The
 * day travels in the URL so it survives a reload, the camera coming back, and
 * the browser rebuilding the page.
 */
export const useSelectedDay = (): string | null => {
  const [searchParams] = useSearchParams();
  const day = searchParams.get("date");

  return day !== null && ISO_DAY.test(day) ? day : null;
};

/** A path with the day attached, or the plain one when it is today. */
export const withDay = (path: string, day: string | null): string =>
  day === null ? path : `${path}?date=${day}`;

/** Back to the diary, on the day that was being written to. */
export const dashboardPath = (day: string, today: string): string =>
  withDay("/dashboard", day === today ? null : day);
