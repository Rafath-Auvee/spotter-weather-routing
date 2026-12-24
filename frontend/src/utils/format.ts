export function getLocalTimeZoneLabel(): string {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const shortPart = new Intl.DateTimeFormat(undefined, {
      timeZoneName: "short",
    })
      .formatToParts(new Date())
      .find((p) => p.type === "timeZoneName")?.value;
    return shortPart ? `${tz} (${shortPart})` : tz;
  } catch {
    return "Local Time";
  }
}

export function getShortTimeZoneName(): string {
  try {
    return (
      new Intl.DateTimeFormat(undefined, { timeZoneName: "short" })
        .formatToParts(new Date())
        .find((p) => p.type === "timeZoneName")?.value ?? "Local"
    );
  } catch {
    return "Local";
  }
}

export function toDateTimeLocalInput(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`;
}

export function formatDuration(seconds: number): string {
  const totalMins = Math.max(1, Math.round(seconds / 60));
  const hrs = Math.floor(totalMins / 60);
  const mins = totalMins % 60;
  if (hrs === 0) return `${mins}m`;
  if (mins === 0) return `${hrs}h`;
  return `${hrs}h ${mins}m`;
}

export function formatMiles(miles: number): string {
  if (miles >= 100) return `${Math.round(miles).toLocaleString()} mi`;
  return `${miles.toFixed(1)} mi`;
}

export function formatEta(isoUtc: string): string {
  const d = new Date(isoUtc);
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(d);
}

export function formatForecastClock(baseIsoUtc: string, offsetHours: number): string {
  const baseMs = new Date(baseIsoUtc).getTime();
  const dt = new Date(baseMs + offsetHours * 3600 * 1000);
  return new Intl.DateTimeFormat(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(dt);
}
