import { apiFetch, isJsonObject, isJsonObjectArray, type ApiResult } from "./client";
import type { CampaignResponse, CandidateResponse } from "./types";

export function getCampaigns(): Promise<ApiResult<CampaignResponse[]>> {
  return apiFetch<CampaignResponse[]>("/campaigns", undefined, isJsonObjectArray);
}

export function getCampaign(campaignId: string): Promise<ApiResult<CampaignResponse>> {
  return apiFetch<CampaignResponse>(
    `/campaigns/${encodeURIComponent(campaignId)}`,
    undefined,
    isJsonObject,
  );
}

export function getCampaignCandidates(campaignId: string): Promise<ApiResult<CandidateResponse[]>> {
  return apiFetch<CandidateResponse[]>(
    `/campaigns/${encodeURIComponent(campaignId)}/candidates`,
    undefined,
    isJsonObjectArray,
  );
}
