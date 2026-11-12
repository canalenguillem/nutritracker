const STORAGE_KEY = "nutritrack.returnPath";

/** Remember where to come back to across a sign-in that leaves the app. */
export const rememberReturnPath = (path: string): void => {
  try {
    sessionStorage.setItem(STORAGE_KEY, path);
  } catch {
    // Without storage the person simply lands on the dashboard.
  }
};

/** The remembered path, once: reading it forgets it. Only paths inside the app. */
export const takeReturnPath = (): string | null => {
  try {
    const path = sessionStorage.getItem(STORAGE_KEY);
    sessionStorage.removeItem(STORAGE_KEY);
    return path !== null && path.startsWith("/") && !path.startsWith("//") ? path : null;
  } catch {
    return null;
  }
};
