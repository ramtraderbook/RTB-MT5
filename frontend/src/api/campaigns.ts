import { apiFetch, type ApiResult } from "./client";
import { isArrayOf, isCampaignResponse, isCandidateResponse } from "./guards";
import type { CampaignResponse, CandidateResponse } from "./types";

export function getCampaigns(): Promise<ApiResult<CampaignResponse[]>> {
  return apiFetch<CampaignResponse[]>("/campaigns", undefined, isArrayOf(isCampaignResponse));
}

export function getCampaign(campaignId: string): Promise<ApiResult<CampaignResponse>> {
  return apiFetch<CampaignResponse>(
    `/campaigns/${encodeURIComponent(campaignId)}`,
    undefined,
    isCampaignResponse,
  );
}

export function getCampaignCandidates(campaignId: string): Promise<ApiResult<CandidateResponse[]>> {
  return apiFetch<CandidateResponse[]>(
    `/campaigns/${encodeURIComponent(campaignId)}/candidates`,
    undefined,
    isArrayOf(isCandidateResponse),
  );
}
