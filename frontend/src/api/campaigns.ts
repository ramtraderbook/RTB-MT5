import { apiFetch, type ApiResult } from "./client";
import {
  isArrayOf,
  isCampaignComparisonResponse,
  isCampaignResponse,
  isCandidateResponse,
  isDesignDossierResponse,
} from "./guards";
import type {
  CampaignComparisonResponse,
  CampaignCreateRequest,
  CampaignResponse,
  CandidateResponse,
  DesignDossierResponse,
} from "./types";

/** Invokes `POST /campaigns` — the ONE writer this module has, and the
 * only way a campaign's write-once robustness config is bound from a
 * client.
 *
 * `created_at_utc` is deliberately NOT a request field: the server mints
 * it, because it is also the `recorded_at_utc` of the immutable config
 * row, and accepting it here would let a caller backdate an immutable
 * record (`rtb.api.routes.campaigns.create_campaign`). This function
 * never invents one.
 *
 * The endpoint answers 201, so no `ok` branch here is a "created
 * nothing" case; a duplicate `campaign_id` comes back as a 409, which
 * `apiFetch` maps to a `backendError` carrying the server's own
 * `campaign_id already exists` detail. */
export function createCampaign(
  request: CampaignCreateRequest,
): Promise<ApiResult<CampaignResponse>> {
  return apiFetch<CampaignResponse>(
    "/campaigns",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    },
    isCampaignResponse,
  );
}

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

export async function getCampaignComparison(
  campaignId: string,
): Promise<ApiResult<CampaignComparisonResponse>> {
  const result = await apiFetch(
    `/campaigns/${encodeURIComponent(campaignId)}/comparison`,
    undefined,
    isCampaignComparisonResponse,
  );
  if (result.kind !== "notFound") return result;
  const candidates = await getCampaignCandidates(campaignId);
  if (candidates.kind !== "ok") return candidates;
  return {
    kind: "ok",
    data: {
      campaign_id: campaignId,
      rows: candidates.data.map((candidate) => ({
        design_id: null,
        candidate_id: candidate.candidate_id,
        outcome: candidate.state,
        reason: "Legacy campaign API: open the candidate dossier for available evidence.",
        metrics: [],
        report_slugs: [candidate.candidate_id],
      })),
    },
  };
}

export function getDesignDossier(designId: string): Promise<ApiResult<DesignDossierResponse>> {
  return apiFetch(
    `/designs/${encodeURIComponent(designId)}/dossier`,
    undefined,
    isDesignDossierResponse,
  );
}
