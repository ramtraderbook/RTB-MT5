import { apiFetch, type ApiResult, type BodyGuard } from "./client";
import {
  isFinalResultDetailResponse,
  isFinalResultListResponse,
  isFinalResultsReportResponse,
} from "./guards";
import type {
  FinalResultDetailResponse,
  FinalResultListResponse,
  FinalResultReportResponse,
} from "./types";

export interface FinalResultsQuery {
  verdict?: "approved" | "rejected" | "positive_inconclusive";
  symbol?: string;
  timeframe?: string;
  campaign_id?: string;
  search?: string;
  limit?: number;
  offset?: number;
}

/** The one query-string builder every final-results read shares, so the
 * operational list and the multi-source catalogue cannot drift into two
 * different notions of "empty filter" (an absent key vs. `key=`). */
function querySuffix(query: FinalResultsQuery): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  return params.size > 0 ? `?${params.toString()}` : "";
}

/** The OPERATIONAL catalogue: complete final evaluations in the served
 * database only. Kept for the legacy direct surface; the React catalogue
 * reads `getFinalResultsReport` instead, which is the same membership the
 * standalone report shows. */
export function getFinalResults(query: FinalResultsQuery): Promise<ApiResult<FinalResultListResponse>> {
  return apiFetch(`/final-results${querySuffix(query)}`, undefined, isFinalResultListResponse);
}

/** The MULTI-SOURCE catalogue, exactly what `/reports/final-results.html`
 * reads. Rows carry `source` and `result_key`, so one candidate id present
 * in two sources stays two distinct results. */
export function getFinalResultsReport(
  query: FinalResultsQuery,
): Promise<ApiResult<FinalResultReportResponse>> {
  return apiFetch(
    `/final-results-report${querySuffix(query)}`,
    undefined,
    isFinalResultsReportResponse,
  );
}

/** Operational typed detail, keyed by candidate id alone. It can only
 * answer for the served database, so it stays the operational contract. */
export function getFinalResult(candidateId: string): Promise<ApiResult<FinalResultDetailResponse>> {
  return apiFetch(`/final-results/${encodeURIComponent(candidateId)}`, undefined, isFinalResultDetailResponse);
}

/** The source-aware detail must answer for the candidate this route asked
 * for. `FinalResultDetailResponse` carries no source id, so the candidate id
 * is the only identity the body can be checked against -- and it is worth
 * checking, because a response for another row would otherwise render under
 * this URL as if it were this source's result. */
function matchesRequestedCandidate(candidateId: string): BodyGuard<FinalResultDetailResponse> {
  return (value: unknown): value is FinalResultDetailResponse =>
    isFinalResultDetailResponse(value) && value.candidate_id === candidateId;
}

/** The typed detail of ONE declared source, confined to that source. The
 * backend refuses an unknown or unavailable source, a candidate outside the
 * source's declared campaign scope, and an absent candidate, so a missing
 * result never silently falls back to another source's row. */
export function getFinalResultSourceDetail(
  sourceId: string,
  candidateId: string,
): Promise<ApiResult<FinalResultDetailResponse>> {
  return apiFetch(
    `/final-results/sources/${encodeURIComponent(sourceId)}/${encodeURIComponent(candidateId)}`,
    undefined,
    matchesRequestedCandidate(candidateId),
  );
}

/** The React route for one source-aware result. Source AND candidate are
 * both in the path, which is what keeps two colliding candidate ids apart. */
export function finalResultDetailPath(sourceId: string, candidateId: string): string {
  return `/final-results/${encodeURIComponent(sourceId)}/${encodeURIComponent(candidateId)}`;
}

/** The authoritative standalone narrative, filtered to one source result.
 * Returned as a backend path: the caller prefixes it with `apiHref`, since
 * the report is served by the API rather than by this app. */
export function finalResultsReportHref(sourceId: string, candidateId: string): string {
  const query = new URLSearchParams({ source: sourceId, candidate: candidateId });
  return `/reports/final-results.html?${query.toString()}`;
}
