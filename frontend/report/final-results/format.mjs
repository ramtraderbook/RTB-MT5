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

export function moneyHtml(value, currency = null, prefix = "") {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  const amount = new Intl.NumberFormat("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: "always" }).format(value);
  const unit = typeof currency === "string" && currency.trim() ? ` ${currency.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;")}` : ' <span class="currency-unavailable" title="Divisa no documentada en la evidencia" aria-label="Divisa no documentada en la evidencia">n/d</span>';
  return `<span class="money-value">${prefix}${amount}</span>${unit}`;
}

export function formatSpanishNumber(value) {
  return new Intl.NumberFormat("es-ES", { maximumFractionDigits: 2 }).format(value);
}
