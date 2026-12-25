const STORAGE_KEY = "user_timezone";

export function browserTimezone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

/** Remember the timezone saved in the user's settings ("UTC" means unset). */
export function rememberUserTimezone(tz?: string | null): void {
  if (tz && tz !== "UTC") localStorage.setItem(STORAGE_KEY, tz);
  else localStorage.removeItem(STORAGE_KEY);
}

/** The user's chosen timezone, falling back to the browser's. Sent to the API on every request. */
export function currentTimezone(): string {
  return localStorage.getItem(STORAGE_KEY) || browserTimezone();
}

/**
 * YYYY-MM-DD for a date in the user's timezone.
 * `toISOString().split("T")[0]` gives the UTC date, which is yesterday for
 * users east of UTC shortly after midnight (e.g. India before 05:30).
 */
export function localDateString(d: Date = new Date(), tz: string = currentTimezone()): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: tz,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(d);
}
