import { apiFetch, type ApiResult } from "./client";
import type { CampaignResponse, CandidateResponse } from "./types";

export function getCampaigns(): Promise<ApiResult<CampaignResponse[]>> {
  return apiFetch<CampaignResponse[]>("/campaigns");
}

export function getCampaign(campaignId: string): Promise<ApiResult<CampaignResponse>> {
  return apiFetch<CampaignResponse>(`/campaigns/${encodeURIComponent(campaignId)}`);
}

export function getCampaignCandidates(campaignId: string): Promise<ApiResult<CandidateResponse[]>> {
  return apiFetch<CandidateResponse[]>(`/campaigns/${encodeURIComponent(campaignId)}/candidates`);
}
