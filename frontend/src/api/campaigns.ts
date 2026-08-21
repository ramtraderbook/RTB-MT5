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
  CampaignCreationSchema,
  CampaignResponse,
  CampaignProfileCompatibilityRequest,
  CandidateResponse,
  DesignDossierResponse,
  StoredExecutionProfileResponse,
  ExecutionProfileCompatibilityResponse,
} from "./types";

const isCreationSchema = (value: unknown): value is CampaignCreationSchema => {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return false;
  const schema = value as Record<string, unknown>;
  const kinds = new Set(["string", "integer", "number", "boolean", "collection"]);
  return Number.isInteger(schema.schema_version) && Array.isArray(schema.fields) &&
    schema.fields.every((field) => {
      if (field === null || typeof field !== "object" || Array.isArray(field)) return false;
      const item = field as Record<string, unknown>;
      return typeof item.path === "string" && typeof item.kind === "string" &&
        kinds.has(item.kind) && typeof item.required === "boolean" &&
        typeof item.nullable === "boolean" && typeof item.collection === "boolean" &&
        typeof item.write_once === "boolean";
    });
};

export function getCampaignCreationSchema(): Promise<ApiResult<CampaignCreationSchema>> {
  return apiFetch("/campaigns/creation-schema", undefined, isCreationSchema);
}

const isStoredProfile = (value: unknown): value is StoredExecutionProfileResponse => {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return false;
  const profile = value as Record<string, unknown>;
  return Number.isInteger(profile.id) && typeof profile.profile_sha256 === "string" &&
    (profile.readiness === "READY" || profile.readiness === "INCONCLUSIVE") && Array.isArray(profile.blockers) &&
    profile.blockers.every((item) => typeof item === "string") && profile.fields !== null && typeof profile.fields === "object" && !Array.isArray(profile.fields);
};

export const getExecutionProfiles = (): Promise<ApiResult<StoredExecutionProfileResponse[]>> =>
  apiFetch("/execution-profiles", undefined, isArrayOf(isStoredProfile));

const isProfileCompatibility = (value: unknown): value is ExecutionProfileCompatibilityResponse => {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return false;
  const item = value as Record<string, unknown>;
  return Number.isInteger(item.profile_id) && typeof item.compatible === "boolean" &&
    Array.isArray(item.blockers) && item.blockers.every((blocker) => typeof blocker === "string");
};

export function getExecutionProfileCompatibility(
  scope: CampaignProfileCompatibilityRequest,
): Promise<ApiResult<ExecutionProfileCompatibilityResponse[]>> {
  return apiFetch("/execution-profiles/compatibility", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(scope),
  }, isArrayOf(isProfileCompatibility));
}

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
  rawRobustnessConfig?: string,
): Promise<ApiResult<CampaignResponse>> {
  const body = rawRobustnessConfig === undefined ? JSON.stringify(request) :
    `${JSON.stringify({ ...request, robustness_config: undefined }).slice(0, -1)},` +
      `"robustness_config":${rawRobustnessConfig}}`;
  return apiFetch<CampaignResponse>(
    "/campaigns",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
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
