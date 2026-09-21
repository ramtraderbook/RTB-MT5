import { apiFetch, type ApiResult } from "./client";
import { isFinalResultDetailResponse, isFinalResultListResponse } from "./guards";
import type { FinalResultDetailResponse, FinalResultListResponse } from "./types";

export interface FinalResultsQuery {
  verdict?: "approved" | "rejected";
  symbol?: string;
  timeframe?: string;
  campaign_id?: string;
  search?: string;
  limit?: number;
  offset?: number;
}

export function getFinalResults(query: FinalResultsQuery): Promise<ApiResult<FinalResultListResponse>> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  const suffix = params.size > 0 ? `?${params.toString()}` : "";
  return apiFetch(`/final-results${suffix}`, undefined, isFinalResultListResponse);
}

export function getFinalResult(candidateId: string): Promise<ApiResult<FinalResultDetailResponse>> {
  return apiFetch(`/final-results/${encodeURIComponent(candidateId)}`, undefined, isFinalResultDetailResponse);
}
