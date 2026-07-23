/** Contract-complete response fixtures.
 *
 * `phase-8-round2`: the API modules now validate 2xx bodies against the
 * required FIELDS of each response interface, not merely "is it an object".
 * A test that mocks a two-field stand-in for a 15-field response model is
 * therefore no longer exercising a body the backend could ever produce — it
 * would just exercise the rejection path by accident.
 *
 * Each builder returns a body that satisfies its interface in full (the
 * return type makes TypeScript enforce that, so a field added to
 * `api/types.ts` breaks compilation here rather than silently producing an
 * invalid fixture) and takes an override object for the fields a given test
 * actually cares about. Tests that want to exercise a CONTRACT VIOLATION
 * build it explicitly and locally, so the violation is visible in the test
 * that depends on it. */

import type {
  ApprovedPackageResponse,
  AuditResultResponse,
  CampaignResponse,
  CandidateDetailResponse,
  CandidateResponse,
} from "../api/types";

export function campaignResponse(overrides: Partial<CampaignResponse> = {}): CampaignResponse {
  return {
    id: 1,
    campaign_id: "camp-1",
    spec: {},
    limits: {},
    train_start_utc: "2026-01-01T00:00:00Z",
    train_end_utc: "2026-02-01T00:00:00Z",
    validation_start_utc: "2026-02-01T00:00:00Z",
    validation_end_utc: "2026-03-01T00:00:00Z",
    oos_start_utc: "2026-03-01T00:00:00Z",
    oos_end_utc: "2026-04-01T00:00:00Z",
    state: "IDEA",
    created_at_utc: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

export function candidateResponse(overrides: Partial<CandidateResponse> = {}): CandidateResponse {
  return {
    id: 5,
    campaign_id: 1,
    candidate_id: "cand-5",
    state: "APPROVED_FOR_DEMO",
    params: { fast_ma: 10 },
    lineage_strategy_id: null,
    generation: 0,
    optimization_passes: 1,
    parameter_count: 2,
    complexity_score: 1.5,
    created_at_utc: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

export function candidateDetailResponse(
  overrides: Partial<CandidateDetailResponse> = {},
): CandidateDetailResponse {
  return {
    ...candidateResponse(),
    oos_result: null,
    walk_forward_result: null,
    sensitivity_result: null,
    monte_carlo_result: null,
    optimization_result: null,
    ...overrides,
  };
}

export function approvedPackageResponse(
  overrides: Partial<ApprovedPackageResponse> = {},
): ApprovedPackageResponse {
  return {
    id: 3,
    candidate_id: 9,
    manifest: {},
    code_sha256: "a".repeat(64),
    package_sha256: "b".repeat(64),
    recorded_at_utc: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

export function auditResultResponse(
  overrides: Partial<AuditResultResponse> = {},
): AuditResultResponse {
  return {
    id: 1,
    approved_package_id: 3,
    audit_hash: "c".repeat(64),
    deals_sha256: "d".repeat(64),
    terminal_id: "audit-1",
    account_login: 123456,
    account_kind: "demo",
    window_start_utc: "2026-01-01T00:00:00Z",
    window_end_utc: "2026-01-02T00:00:00Z",
    verdict: "OK",
    blocked_reason: null,
    comparison: {},
    threshold_config: {},
    deal_count: 0,
    recorded_at_utc: "2026-01-02T00:00:00Z",
    ...overrides,
  };
}
