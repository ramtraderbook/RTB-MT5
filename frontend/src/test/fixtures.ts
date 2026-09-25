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
  ReportResponse,
  ResearchBindingResponse,
  StrategyLibraryStrategyResponse,
  StrategyLibraryVersionDetailResponse,
  StrategyLibraryReusePreviewResponse,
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
    screening_opt_in: false,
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
    tick_divergences: [],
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

export function reportResponse(overrides: Partial<ReportResponse> = {}): ReportResponse {
  return {
    slug: "20260805-eurusd-h4-turtle-donchian-c001",
    name: "in-sample-20260805-120000.html",
    stage: "in-sample",
    stage_base: "in-sample",
    variant: null,
    title: "2026-08-05 · EURUSD H4 · turtle-donchian",
    phase: "candidate",
    kind: "pipeline",
    generated_at: "2026-08-05 12:00:00",
    size_bytes: 128_000,
    url: "/reports/20260805-eurusd-h4-turtle-donchian-c001/in-sample-20260805-120000.html",
    profit_factor: 1.06,
    return_to_max_drawdown: 0.84,
    max_drawdown_percent: 1.9,
    max_stagnation_days: 1474.3,
    trade_count: 841,
    search_cost: null,
    ...overrides,
  };
}

export function researchBindingResponse(
  overrides: Partial<ResearchBindingResponse> = {},
): ResearchBindingResponse {
  return {
    path: "C:/repo/config/active-research.json",
    campaign_id: "20260805-eurusd-h4-turtle-donchian-001",
    symbol: "EURUSD",
    period: "H4",
    from_date: "2017-10-10",
    to_date: "2025-01-01",
    min_trades: 30,
    staging_root: "C:/MT5/Research-01/MQL5/Experts",
    ...overrides,
  };
}

export function strategyLibraryResponse(
  overrides: Partial<StrategyLibraryStrategyResponse> = {},
): StrategyLibraryStrategyResponse {
  return {
    library_strategy_id: "library-turtle",
    name: "Turtle",
    description: "Donchian breakout strategy",
    created_at_utc: "2026-09-23T00:00:00Z",
    versions: [{
      version_id: "version-1",
      library_strategy_id: "library-turtle",
      description: "Original H1 release",
      created_at_utc: "2026-09-23T00:00:00Z",
      source_sha256: "a".repeat(64),
      manifest_sha256: "b".repeat(64),
      provenance_sha256: "c".repeat(64),
      dependencies: { kernel_version: "1.0", dependencies: [{ path: "Include/RTB/StrategyContext.mqh", sha256: "d".repeat(64) }] },
      supported_inputs: [{ name: "InpRiskPerTrade", kind: "number", required: true, minimum: 1, maximum: 50 }],
      checks: { compile: "passed", static: "passed", smoke: "passed", semantic: "passed" },
      qualified: true,
      eligible_for_compatibility_execution: true,
      technical_qualification: { qualified: true },
      subject_symbol: "XAUUSD",
      subject_timeframe: "H1",
    }],
    pending_registrations: [],
    ...overrides,
  };
}

export function strategyVersionDetailResponse(
  overrides: Partial<StrategyLibraryVersionDetailResponse> = {},
): StrategyLibraryVersionDetailResponse {
  const strategy = strategyLibraryResponse();
  const version = strategy.versions[0];
  return {
    strategy,
    version,
    evidence: [{
      evidence_id: "evidence-compile", check_kind: "compile", state: "passed",
      observed_at_utc: "2026-09-23T00:00:00Z", recorded_at_utc: "2026-09-23T00:00:01Z",
      subject_source_sha256: version.source_sha256, subject_ex5_sha256: "e".repeat(64),
      design_id: "design-1", campaign_id: "campaign-1", candidate_id: "candidate-1",
      context: { symbol: "XAUUSD", timeframe: "H1", kernel_version: "1.0" },
      detail: { passed: true },
    }],
    evaluation_links: [{
      evaluation_link_id: "evaluation-1", version_id: version.version_id,
      manifest_sha256: version.manifest_sha256, campaign_id: "campaign-2",
      design_id: "design-2", candidate_id: "candidate-2", symbol: "EURUSD", timeframe: "H1",
      effective_inputs: { InpRiskPerTrade: 25 }, native_result_reference: "final-oos-2",
      created_at_utc: "2026-09-24T00:00:00Z",
    }],
    ...overrides,
  };
}

export function strategyReusePreviewResponse(
  overrides: Partial<StrategyLibraryReusePreviewResponse> = {},
): StrategyLibraryReusePreviewResponse {
  return {
    version_id: "version-1", library_strategy_id: "library-turtle",
    manifest_sha256: "b".repeat(64), provenance_sha256: "c".repeat(64), source_sha256: "a".repeat(64),
    status: "compatible", qualified: true, executable: true, blocked_reason: null,
    blockers: [], criteria: [{ name: "profile", status: "compatible", reason: "Profile covers the requested evaluation.", evidence: { profile_id: 7 } }],
    technical_qualification: { qualified: true },
    requested: { symbol: "EURUSD", timeframe: "H1", direction: "LONG", profile_id: 7, requested_capital: 10000, requested_inputs: { InpRiskPerTrade: 25 }, evaluation_windows: [["2024-01-01T00:00:00Z", "2025-01-01T00:00:00Z"]] },
    ...overrides,
  };
}
