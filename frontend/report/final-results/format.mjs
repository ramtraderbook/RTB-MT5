export function parseUtcTime(value) {
  // Legacy *_utc fields may omit Z. Never reinterpret them in browser local time.
  const normalized = typeof value === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(value) && !/(?:Z|[+-]\d\d:\d\d)$/i.test(value)
    ? `${value}Z` : value;
  return Date.parse(normalized);
}

export function formatSpanishDate(value) {
  if (!value) return "Fecha no disponible";
  const date = new Date(parseUtcTime(value));
  if (Number.isNaN(date.valueOf())) return String(value);
  return new Intl.DateTimeFormat("es-ES", {
    day: "2-digit", month: "short", year: "numeric", timeZone: "UTC",
  }).format(date).replace(".", "");
}

export function formatSpanishNumber(value) {
  return new Intl.NumberFormat("es-ES", { maximumFractionDigits: 2 }).format(value);
}
