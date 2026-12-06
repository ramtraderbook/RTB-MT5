import { parseUtcTime } from "./format.mjs";

// reduce instead of Math.min(...values): spreading a long series exceeds the
// engine's argument limit and throws RangeError.
export const minOf = (values, floor = Infinity) => values.reduce((low, value) => value < low ? value : low, floor);
export const maxOf = (values, floor = -Infinity) => values.reduce((high, value) => value > high ? value : high, floor);

export function apiPrefix(pathname = globalThis.location?.pathname ?? "/") {
  return pathname.startsWith("/api/reports/") ? "/api" : "";
}

const SECTION_ANCHORS = new Set(["resultado", "ejecuciones", "como-opera", "recorrido", "evidencia"]);

export function routeFromUrl(url) {
  const parsed = new URL(url, "http://local");
  const query = new URLSearchParams(parsed.search);
  const sourceId = query.get("source");
  const candidateId = query.get("candidate");
  query.delete("source");
  query.delete("candidate");
  const hash = parsed.hash || "";
  const fragment = decodeURIComponent(hash.slice(1));
  const legacyId = hash && !SECTION_ANCHORS.has(fragment) && !(candidateId && fragment.startsWith("etapa-"))
    ? fragment : null;
  return { sourceId, candidateId, detailId: sourceId && candidateId ? null : legacyId, hash, query };
}

export function requestPath(pathname, query, candidateId = null, sourceId = null) {
  const suffix = query.toString();
  const resource = candidateId
    ? sourceId
      ? `/final-results-report/sources/${encodeURIComponent(sourceId)}/${encodeURIComponent(candidateId)}`
      : `/final-results-report/${encodeURIComponent(candidateId)}`
    : "/final-results-report";
  return `${apiPrefix(pathname)}${resource}${suffix ? `?${suffix}` : ""}`;
}

export function catalogueQuery(form, current = new URLSearchParams()) {
  const query = new URLSearchParams(current);
  for (const key of ["search", "symbol", "timeframe", "verdict"]) {
    const value = String(form.get(key) ?? "").trim();
    if (value) query.set(key, value);
    else query.delete(key);
  }
  query.delete("offset");
  return query;
}

export function mergePage(existing, incoming) {
  const key = (item) => item.result_key || item.candidate_id;
  const seen = new Set(existing.map(key));
  return existing.concat(incoming.filter((item) => {
    if (seen.has(key(item))) return false;
    seen.add(key(item));
    return true;
  }));
}

export function facets(groups) {
  return {
    symbols: [...new Set(groups.map((group) => group.symbol).filter(Boolean))].sort(),
    timeframes: [...new Set(groups.map((group) => group.timeframe).filter(Boolean))].sort(),
  };
}

export function nearestInRange(series, instant, timeParser = (sample) => parseUtcTime(sample.time_utc)) {
  if (!series.length) return null;
  const first = timeParser(series[0]);
  const last = timeParser(series.at(-1));
  if (instant < first || instant > last) return null;
  return series.reduce((nearest, point) => (
    Math.abs(timeParser(point) - instant) < Math.abs(timeParser(nearest) - instant)
      ? point
      : nearest
  ), series[0]);
}

export function selectCombinedSegment(segments, instant, timeParser = (sample) => parseUtcTime(sample.time_utc), previousSegment = null) {
  const candidates = segments.map((segment) => ({ segment, point: nearestInRange(segment.samples, instant, timeParser) }))
    .filter(({ point }) => point != null);
  if (!candidates.length) return null;
  const distance = ({ point }) => Math.abs(timeParser(point) - instant);
  const minimum = minOf(candidates.map(distance));
  const nearest = candidates.filter((candidate) => distance(candidate) === minimum);
  // Repeated taps on coincident samples cycle the phase; moving the pointer still
  // picks the nearest observed sample on either compatible run.
  return nearest.find(({ segment }) => segment !== previousSegment) || nearest[0];
}

export function clampTooltip(left, width, viewportWidth) {
  return Math.max(0, Math.min(left, Math.max(0, viewportWidth - width)));
}

export function escapeState(key) {
  return { hidden: key === "Escape" };
}
