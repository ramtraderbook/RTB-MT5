import { apiFetch, type ApiResult } from "./client";
import { isCandidateDetailResponse } from "./guards";
import type { CandidateDetailResponse } from "./types";

/** `candidateId` is the STRING business id (`Candidate.candidate_id`),
 * used to navigate `GET /candidates/{id}` — distinct from the NUMERIC
 * row id (`CandidateResponse.id`) the audit-trigger form submits as
 * `AuditRunRequest.candidate_id` (design decision "Candidate IDs"). */
export function getCandidate(candidateId: string): Promise<ApiResult<CandidateDetailResponse>> {
  return apiFetch<CandidateDetailResponse>(
    `/candidates/${encodeURIComponent(candidateId)}`,
    undefined,
    isCandidateDetailResponse,
  );
}
