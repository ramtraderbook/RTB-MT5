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
  const amount = formatDisplayNumber(value, "money");
  const unit = typeof currency === "string" && currency.trim() ? ` ${currency.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;")}` : ' <span class="currency-unavailable" title="Divisa no documentada en la evidencia" aria-label="Divisa no documentada en la evidencia">n/d</span>';
  return `<span class="money-amount" data-currency="${currency && currency.trim() ? "documented" : "unknown"}"><span class="money-value">${prefix}${amount}</span>${unit}</span>`;
}

export function formatSpanishNumber(value, digits = null, groupThousands = false) {
  const options = digits == null ? { maximumFractionDigits: 2 } : { minimumFractionDigits: digits, maximumFractionDigits: digits };
  if (groupThousands) options.useGrouping = "always";
  return new Intl.NumberFormat("es-ES", options).format(value);
}

export function formatEvidenceNumber(value) {
  const text = String(value);
  if (/e/i.test(text)) return text.replace(".", ",");
  const [integer, fraction] = text.split(".");
  const grouped = new Intl.NumberFormat("es-ES").format(BigInt(integer));
  return fraction === undefined ? grouped : `${integer.startsWith("-") && grouped === "0" ? "-" : ""}${grouped},${fraction}`;
}

// Display-only parameter labels; the stored value remains unchanged.
export function formatParameterNumber(value) {
  return formatEvidenceNumber(Number(value.toPrecision(12)));
}

export function formatDisplayNumber(value, kind = "number") {
  const fixed = ["money", "percent", "probability", "ratio", "multiple", "R", "days", "bars"].includes(kind);
  return new Intl.NumberFormat("es-ES", { minimumFractionDigits: fixed ? 2 : 0, maximumFractionDigits: 2, useGrouping: "always" }).format(value);
}
