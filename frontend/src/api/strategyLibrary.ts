import { apiFetch, type ApiResult, type BodyGuard } from "./client";
import {
  hasStrategyLibraryEvaluationLinkIdentityMismatch,
  isArrayOf,
  isStrategyLibraryCatalogueBody,
  isStrategyLibraryCatalogueSummary,
  isStrategyLibraryReusePreviewResponse,
  isStrategyLibraryStrategyResponse,
  isStrategyLibraryVersionDetailResponse,
} from "./guards";
import type {
  StrategyLibraryCatalogueResponse,
  StrategyLibraryCatalogueSummary,
  StrategyLibraryReusePreviewRequest,
  StrategyLibraryReusePreviewResponse,
  StrategyLibraryStrategyResponse,
  StrategyLibraryUnavailableOriginResponse,
  StrategyLibraryVersionDetailResponse,
} from "./types";

/** The legacy list path, verbatim: existing callers depend on this exact URL,
 * so it must never grow the source-health selector by accident. */
const LIBRARY_PATH = "/strategy-library";

/** The canonical catalogue path. `include_sources` is the ONLY extra the
 * envelope needs, so it is stated literally rather than assembled from input. */
const CATALOGUE_PATH = "/strategy-library?include_sources=true";

/** The opt-in a caller states BY NAME. Closed on purpose: the catalogue is a
 * different response CONTRACT, never a filter, so it takes no arguments. */
export interface StrategyLibraryCatalogueOptions {
  includeSources: true;
}

/** A legacy server with no source health answers the opt-in with a bare array.
 * Normalising it must not INVENT healthy origins, so the envelope is explicitly
 * partial and names no origin: nothing was observed about any of them. */
function unavailableLegacySourceHealth(): StrategyLibraryUnavailableOriginResponse {
  return { origin_key: null, reason: "source_health_unavailable" };
}

/** Adds an origin selector to a request, or adds nothing.
 *
 * ONLY `undefined`/`null` mean "no origin was named". An empty or malformed
 * value is still SENT, so the backend's own validation refuses it: dropping it
 * here would silently fall back to the primary origin, and no caller could
 * afterwards tell a named origin from an implicit one. */
function addOriginKey(query: URLSearchParams, originKey: string | null | undefined): void {
  if (originKey === undefined || originKey === null) return;
  query.set("origin_key", originKey);
}

/** The query as a URL suffix, or the EMPTY string so a request that names no
 * origin keeps its primary URL byte-identical to what it issued before. */
function querySuffix(query: URLSearchParams): string {
  const encoded = query.toString();
  return encoded === "" ? "" : `?${encoded}`;
}

type StrategyLibraryCatalogueBody =
  | StrategyLibraryStrategyResponse[]
  | StrategyLibraryCatalogueResponse;

/** A legacy bare array becomes an explicitly partial envelope; a canonical
 * envelope is returned untouched, so the client never re-derives a
 * completeness claim the server already made. */
function normaliseCatalogue(
  body: StrategyLibraryCatalogueBody,
): StrategyLibraryCatalogueResponse {
  if (!Array.isArray(body)) return body;
  return {
    strategies: body,
    unavailable_origins: [unavailableLegacySourceHealth()],
    partial: true,
  };
}

/** The strategy library, in either of the two response contracts.
 *
 * With no argument this is the ORIGINAL array endpoint, unchanged for every
 * existing caller. With `{ includeSources: true }` it is the canonical
 * catalogue envelope, which is a different shape and therefore a different
 * overload: the caller states which contract it wants, and the array is never
 * silently replaced by an envelope at the top level. */
export function getStrategyLibrary(): Promise<ApiResult<StrategyLibraryStrategyResponse[]>>;
export function getStrategyLibrary(
  options: StrategyLibraryCatalogueOptions,
): Promise<ApiResult<StrategyLibraryCatalogueResponse>>;
export async function getStrategyLibrary(
  options?: StrategyLibraryCatalogueOptions,
): Promise<ApiResult<StrategyLibraryStrategyResponse[] | StrategyLibraryCatalogueResponse>> {
  if (options?.includeSources !== true) {
    return apiFetch(LIBRARY_PATH, undefined, isArrayOf(isStrategyLibraryStrategyResponse));
  }
  const result = await apiFetch<StrategyLibraryCatalogueBody>(
    CATALOGUE_PATH,
    undefined,
    isStrategyLibraryCatalogueBody,
  );
  if (result.kind !== "ok") return result;
  return { kind: "ok", data: normaliseCatalogue(result.data) };
}

export async function getStrategyCatalogueSummary(): Promise<ApiResult<{
  catalogue: StrategyLibraryCatalogueSummary;
  deferred: boolean;
}>> {
  const result = await apiFetch("/strategy-library/summary", undefined, isStrategyLibraryCatalogueSummary);
  if (result.kind === "ok") return { kind: "ok", data: { catalogue: result.data, deferred: true } };
  if (result.kind !== "notFound") return result;
  // Rolling upgrade: only an older server without the summary route uses the legacy list.
  const legacy = await getStrategyLibrary({ includeSources: true });
  return legacy.kind === "ok" ? { kind: "ok", data: { catalogue: legacy.data, deferred: false } } : legacy;
}

export function getStrategyLibraryQualification(
  strategyId: string, versionId: string, originKey: string | null,
): Promise<ApiResult<{ version_id: string; qualified: boolean }>> {
  const query = new URLSearchParams();
  addOriginKey(query, originKey);
  type Qualification = { version_id: string; qualified: boolean };
  return apiFetch(
    `/strategy-library/${encodeURIComponent(strategyId)}/versions/${encodeURIComponent(versionId)}/qualification${querySuffix(query)}`,
    undefined,
    (value): value is Qualification => typeof value === "object" && value !== null
      && "version_id" in value && value.version_id === versionId
      && "qualified" in value && typeof value.qualified === "boolean",
  );
}

export async function getStrategyLibraryVersion(
  strategyId: string,
  versionId: string,
  originKey?: string | null,
): Promise<ApiResult<StrategyLibraryVersionDetailResponse>> {
  let evaluationLinkIdentityMismatch = false;
  const matchesRequestedVersion: BodyGuard<StrategyLibraryVersionDetailResponse> =
    (value): value is StrategyLibraryVersionDetailResponse => {
      evaluationLinkIdentityMismatch = hasStrategyLibraryEvaluationLinkIdentityMismatch(value);
      return isStrategyLibraryVersionDetailResponse(value) &&
        value.strategy.library_strategy_id === strategyId &&
        value.version.library_strategy_id === strategyId && value.version.version_id === versionId;
    };
  const originQuery = new URLSearchParams();
  addOriginKey(originQuery, originKey);
  const result = await apiFetch(
    `/strategy-library/${encodeURIComponent(strategyId)}/versions/${encodeURIComponent(versionId)}${querySuffix(originQuery)}`,
    undefined,
    matchesRequestedVersion,
  );
  if (evaluationLinkIdentityMismatch && result.kind === "backendError" &&
    result.message === "Invalid response body") {
    return { ...result, message: "Evaluation link identity is inconsistent with the selected version." };
  }
  return result;
}

export function previewStrategyLibraryReuse(
  strategyId: string,
  versionId: string,
  manifestSha256: string,
  request: StrategyLibraryReusePreviewRequest,
): Promise<ApiResult<StrategyLibraryReusePreviewResponse>> {
  const query = new URLSearchParams({
    expected_manifest_sha256: manifestSha256,
    symbol: request.symbol,
    timeframe: request.timeframe,
    direction: request.direction,
    profile_id: String(request.profile_id),
    requested_capital: String(request.requested_capital),
    inputs_json: request.inputs_json,
    evaluation_windows_json: request.evaluation_windows_json,
  });
  // Appended, never substituted: every request field and the manifest above
  // stay exactly as they were, and an absent selector adds nothing.
  addOriginKey(query, request.origin_key);
  const matchesRequestedSelection: BodyGuard<StrategyLibraryReusePreviewResponse> =
    (value): value is StrategyLibraryReusePreviewResponse =>
    isStrategyLibraryReusePreviewResponse(value) && value.version_id === versionId &&
    value.library_strategy_id === strategyId && value.manifest_sha256 === manifestSha256;
  return apiFetch(
    `/strategy-library/${encodeURIComponent(strategyId)}/versions/${encodeURIComponent(versionId)}/reuse-preview?${query.toString()}`,
    undefined,
    matchesRequestedSelection,
  );
}
