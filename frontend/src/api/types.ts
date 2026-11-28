/** Hand-written TypeScript interfaces mirroring `backend/src/rtb/api/models.py`
 * field-for-field: `X | None` -> `X | null`; `dict[str, Any]` ->
 * `Record<string, unknown>`; `list[Any]` -> `unknown[]`; exact snake_case
 * field names. Kept as a thin, dependency-free mirror rather than codegen
 * (design decision "Types") — the contract is small and fully enumerated. */

export interface OosOutcome {
  verdict?: string | null;
  failing_conditions?: string[] | null;
  net_profit?: number | null;
  trade_count?: number | null;
  win_count?: number | null;
  observed_hit_rate_percent?: number | null;
  breakeven_hit_rate_percent?: number | null;
  confidence_low_percent?: number | null;
  confidence_high_percent?: number | null;
  trades_needed_estimate?: number | null;
  reason_es?: string | null;
  positive_inconclusive?: boolean | null;
}

export interface OosSampleAdvisory {
  status?: string | null;
  in_sample_trades?: number | null;
  in_sample_days?: number | null;
  oos_days?: number | null;
  expected_oos_trades?: number | null;
  trades_needed?: number | null;
  in_sample_net_hit_rate_percent?: number | null;
  breakeven_hit_rate_percent?: number | null;
  caveat?: string | null;
}

export interface OosEvidenceFields {
  oos_outcome?: OosOutcome | null;
  oos_sample_advisory?: OosSampleAdvisory | null;
}

export interface CampaignResponse extends OosEvidenceFields {
  activated?: boolean | null;
  id: number;
  campaign_id: string;
  spec: Record<string, unknown>;
  limits: Record<string, unknown>;
  train_start_utc: string;
  train_end_utc: string;
  validation_start_utc: string;
  validation_end_utc: string;
  oos_start_utc: string;
  oos_end_utc: string;
  state: string;
  created_at_utc: string;
  real_tick_admission_policy?: string | null;
  screening_opt_in: boolean;
}

export interface FinalResultArtifactResponse {
  available: boolean;
}

export interface FinalResultAssetCountResponse {
  symbol: string;
  timeframe: string;
  count: number;
}

/** Complete persisted final-OOS evaluation; nullable metrics are unavailable, never zero. */
export interface FinalResultResponse extends OosEvidenceFields {
  candidate_id: string;
  campaign_id: string;
  verdict: "approved" | "rejected" | "positive_inconclusive";
  completion: "complete";
  evidence_integrity: "verified" | "inconclusive";
  final_oos_recorded_at_utc: string;
  strategy_id: string;
  strategy_version: number;
  symbol: string;
  timeframe: string;
  total_net_profit: number;
  profit_factor: number | null;
  return_to_max_drawdown: number | null;
  max_drawdown: number | null;
  max_drawdown_percent: number | null;
  total_trades: number;
}

export interface FinalResultListResponse {
  items: FinalResultResponse[];
  total: number;
  counters: Record<"approved" | "rejected" | "total", number>;
  asset_counts: FinalResultAssetCountResponse[];
  limit: number;
  offset: number;
}

/** Where an APPROVED result's demo package lives (`rtb.approved_location`). */
export interface FinalResultDemoPackage {
  exported: boolean;
  directory: string;
  absolute_directory: string;
  preset_file: string | null;
  /** Null when the source path cannot be written as a shell-portable command. */
  export_command: string | null;
}

export interface FinalResultDetailResponse extends FinalResultResponse {
  /** Backend-owned final-OOS payload; no browser-side financial derivation. */
  final_oos_metrics: Record<string, unknown> | null;
  artifacts: Record<"approved_package" | "final_oos_metrics", FinalResultArtifactResponse>;
  /** Only for an approved verdict; absent from older APIs, null otherwise. */
  demo_package?: FinalResultDemoPackage | null;
}

/** Which declared source a catalogue row came from. `campaign_id` is the
 * source's own declared scope, `null` when the source is not scoped to one
 * campaign -- so it identifies the SOURCE, never the result's campaign. */
export interface FinalResultSourceReference {
  id: string;
  label: string;
  campaign_id: string | null;
}

/** One declared source, available or not.
 *
 * `GET /final-results-report` reports every declared source even when it
 * cannot be read, so `available: false` with a `cause` is the honest
 * "results from here are missing" signal. A catalogue that omitted these
 * entries would make an unreadable pilot indistinguishable from a pilot
 * that recorded nothing.
 *
 * `cause` is `null` for an available source; the values are backend-owned
 * (`missing`, `not_sqlite`, `missing_schema`, `incompatible_schema`,
 * `missing_campaign`, `unreadable`) and deliberately NOT enumerated here,
 * because this app only displays them. */
export interface FinalResultSourceCoverageItem {
  source_id: string;
  label: string;
  available: boolean;
  count: number;
  schema: number | null;
  cause: string | null;
}

/** Headline metrics of one completed final evaluation.
 *
 * Deliberately NOT `FinalResultResponse`: the multi-source catalogue reads
 * these from the report projection's recorded summary, which carries no
 * `total_trades`-independent fields and no `evidence_integrity`. A nullable
 * metric is unavailable, never zero. */
export interface FinalResultReportMetrics {
  total_net_profit: number;
  return_to_max_drawdown: number | null;
  max_drawdown: number | null;
  max_drawdown_percent: number | null;
  profit_factor: number | null;
  total_trades: number;
}

/** One completed result IN ONE SOURCE.
 *
 * `result_key` (`<source_id>:<candidate_id>`) is the identity, not
 * `candidate_id`: the same business candidate id can exist in the
 * operational database and in an isolated pilot, and those are two distinct
 * results. React keys, links and collision handling all key off it. */
export interface FinalResultReportItem extends OosEvidenceFields {
  candidate_id: string;
  campaign_id: string;
  verdict: "approved" | "rejected" | "positive_inconclusive";
  symbol: string;
  timeframe: string;
  strategy_id: string;
  display_name: string;
  design_id: string | null;
  completed_at_utc: string;
  metrics: FinalResultReportMetrics;
  source: FinalResultSourceReference;
  result_key: string;
}

/** `GET /final-results-report` -- the authoritative multi-source catalogue
 * that the standalone `/reports/final-results.html` page also reads.
 *
 * `groups` is the report projection's own symbol/timeframe tally, shaped
 * exactly like `FinalResultAssetCountResponse`, and `counters` totals every
 * AVAILABLE source before filtering (matching the operational list, whose
 * counters are likewise pre-filter). */
export interface FinalResultReportResponse {
  items: FinalResultReportItem[];
  total: number;
  counters: Record<"approved" | "rejected" | "total", number>;
  groups: FinalResultAssetCountResponse[];
  limit: number;
  offset: number;
  source_coverage: FinalResultSourceCoverageItem[];
  /** The schema this API build reads; absent from older APIs. A source below
   * it is upgraded automatically on the next restart; one above it needs a
   * newer program. */
  latest_schema?: number | null;
}

export interface OOSResultResponse {
  id: number;
  campaign_id: number;
  candidate_id: number;
  backtest_id: number | null;
  passed: boolean;
  metrics: Record<string, unknown>;
  recorded_at_utc: string;
}

export interface WalkForwardResultResponse {
  id: number;
  candidate_id: number;
  fold_windows: unknown[];
  fold_metrics: unknown[];
  profitable_fold_fraction: number;
  max_fold_profit_share: number;
  passed: boolean;
  recorded_at_utc: string;
}

export interface SensitivityResultResponse {
  id: number;
  candidate_id: number;
  base_params: Record<string, unknown>;
  grid_points: unknown[];
  grid_metrics: unknown[];
  robust_point_fraction: number;
  baseline_net_profit: number;
  evaluation_from_utc: string;
  evaluation_to_utc: string;
  passed: boolean;
  recorded_at_utc: string;
}

export interface MonteCarloResultResponse {
  id: number;
  candidate_id: number;
  backtest_id: number | null;
  passed: boolean;
  real_max_drawdown: number;
  result: Record<string, unknown>;
  recorded_at_utc: string;
}

export type MonteCarloVisualizationStatus =
  | "available"
  | "legacy_absent"
  | "malformed"
  | "unsupported";

export interface MonteCarloRepresentativePath {
  rank: number;
  simulation_index: number;
  values: number[];
}

export interface MonteCarloVisualizationArtifact {
  schema_version: 1;
  step_axis: number[];
  unit: string;
  observed: number[];
  percentiles: Record<"p05" | "p10" | "p25" | "p50" | "p75" | "p90" | "p95", number[]>;
  representative_paths: MonteCarloRepresentativePath[];
  provenance: {
    seed: number;
    config: Record<string, unknown>;
    input_sha256: string;
    engine_version: string;
    numpy_version: string;
  };
}

export interface MonteCarloVisualizationResponse {
  status: MonteCarloVisualizationStatus;
  artifact: MonteCarloVisualizationArtifact | null;
  reason: string | null;
}

/** `phase-8-round2` R2-F1: mirrors `OptimizationResultResponse` — the
 * fifth persisted evidence stage (`optimization_results`, migration 010).
 * `pass_number` is part of the contract because this is the only
 * MULTI-PASS evidence table; the block carries the pass whose best params
 * the pipeline actually ran on. */
export interface OptimizationResultResponse {
  id: number;
  candidate_id: number;
  pass_number: number;
  base_params: Record<string, unknown>;
  grid_points: unknown[];
  grid_metrics: unknown[];
  scores: unknown[];
  objective_name: string;
  best_index: number;
  best_params: Record<string, unknown>;
  best_score: number;
  evaluation_from_utc: string;
  evaluation_to_utc: string;
  passed: boolean;
  recorded_at_utc: string;
}

export interface CandidateResponse extends OosEvidenceFields {
  id: number;
  campaign_id: number;
  candidate_id: string;
  state: string;
  params: Record<string, unknown>;
  lineage_strategy_id: string | null;
  generation: number;
  optimization_passes: number;
  parameter_count: number;
  complexity_score: number;
  created_at_utc: string;
}

/** `CandidateResponse` plus the 5 independently-nullable evidence blocks,
 * each `null` when the candidate has not reached that gate yet.
 *
 * `phase-8-round2` R2-F1: `optimization_result` is declared LAST, matching
 * the backend model's own field order (optimization precedes OOS in the
 * pipeline, but appending kept the four pre-existing blocks' serialization
 * order stable). */
export interface DivergenceDecisionResponse {
  incident_id: number;
  decision: "continue" | "reject";
  disposition: "resumable" | "rejected";
  actionable: boolean;
}

export interface DivergenceDecisionRequest {
  decision: "continue" | "reject";
  justification: string;
}

interface DivergenceIncidentBase {
  id: number;
  professional_attempt_id: string;
  stage: string;
  ordinal: number;
  is_oos: boolean;
  status: "pending" | "auto_continued" | "continued" | "rejected";
  receipt_sha256: string;
  payload_sha256: string;
  actionable: boolean;
  recorded_at_utc: string;
  source_evidence: Record<string, unknown>;
  active_facts: Record<string, unknown>[];
  decision: Record<string, unknown> | null;
}

export interface OosDivergenceIncidentResponse extends DivergenceIncidentBase {
  projection_kind: "oos";
}

export interface NonOosDivergenceIncidentResponse extends DivergenceIncidentBase {
  projection_kind: "non_oos";
  weights: {
    net_profit_fraction: number | null;
    gross_profit_fraction: number | null;
    gross_loss_fraction: number | null;
  };
}

export type DivergenceIncidentResponse =
  | OosDivergenceIncidentResponse
  | NonOosDivergenceIncidentResponse;

export interface CandidateDetailResponse extends CandidateResponse {
  oos_result: OOSResultResponse | null;
  walk_forward_result: WalkForwardResultResponse | null;
  sensitivity_result: SensitivityResultResponse | null;
  monte_carlo_result: MonteCarloResultResponse | null;
  optimization_result: OptimizationResultResponse | null;
  tick_divergences: DivergenceIncidentResponse[];
}

export type StageStatus = "passed" | "failed" | "inconclusive" | "unavailable" | "not_reached";

export interface MetricProjection {
  label: string;
  value: string | number | boolean | null;
  unit: string | null;
  provenance: string;
  unavailable_reason: string | null;
}

export interface ThresholdProjection {
  label: string;
  value: string | number | boolean;
  unit: string | null;
}

export interface StageProjection {
  key: string;
  status: StageStatus;
  label: string;
  reason: string | null;
  occurred_at_utc: string | null;
  source: string;
  metrics: MetricProjection[];
  thresholds: ThresholdProjection[];
}

export interface OptimizationAttemptProjection {
  pass_number: number;
  verdict: "passed" | "failed";
  objective_name: string;
  top_observed_score: number;
  top_observed_index: number;
  grid_points_evaluated: number;
  evaluation_from_utc: string;
  evaluation_to_utc: string;
  recorded_at_utc: string;
  top_observed_parameters: MetricProjection[];
}

export interface DesignLineageProjection {
  design_id: string;
  campaign_id: string;
  status: string;
  candidate_id: string | null;
  failure_stage: string | null;
  created_at_utc: string;
  finalized_at_utc: string | null;
}

export interface AnalyticalLimitation {
  key: "balance_not_equity" | "monte_carlo_summary_only" | "funnel_global_scope" | "selection_bias" | "swap_drift" | "discard_has_no_calibration" | "m1_never_approves";
  title: string;
  explanation: string;
}

export interface ScreeningDecisionRequest {
  decision: "continue" | "reject";
}

export interface ScreeningDecisionResponse {
  candidate_id: string;
  decision: "continue" | "reject";
  disposition: "resumable" | "rejected";
}

export interface ScreeningProjection {
  state: "not_enabled" | "pending" | "continue" | "reject" | "unavailable";
  actionable: boolean;
  decision: "continue" | "reject" | null;
  recorded_at_utc: string | null;
  continuation_cost: string;
}

export interface FunnelCalibrationProjection {
  scope: "global_by_policy";
  observations: number;
  first_passes: number;
  second_passes: number;
  failures: number;
  first_choice_pass_rate: number | null;
  second_choice_pass_rate: number | null;
  no_pass_rate: number | null;
  status: "CALIBRATING" | "REVIEW_REQUIRED" | "ACCEPTABLE";
}

export interface CandidateDossierResponse extends OosEvidenceFields {
  candidate: CandidateResponse;
  outcome: string;
  outcome_reason: string;
  timeline: StageProjection[];
  optimization_attempts: OptimizationAttemptProjection[];
  design: DesignLineageProjection | null;
  report_slugs: string[];
  limitations: AnalyticalLimitation[];
  screening: ScreeningProjection | null;
  funnel_calibration: FunnelCalibrationProjection | null;
  professional_summary: ProfessionalDecisionSummary | null;
  professional_evidence: ProfessionalEvidenceProjection | null;
  optimization_trials: OptimizationTrialProjection[];
  /** Additive and optional: a backend without the retained-extension read model omits
   * it, and the dossier renders unchanged rather than failing. */
  role_snapshots?: RoleSnapshotsProjection | null;
}

/** One persisted context fact of a retained extension, exactly as persisted. `status`
 * and `reason` carry the contract's own availability vocabulary; a fact the producer
 * could not establish is reported by name and never filled from another role. */
export interface RoleSnapshotFactProjection {
  value: unknown;
  status: string;
  reason: string | null;
  source_ref: string | null;
}

/** One persisted metric, with the basis and unit it was measured under. `value` is
 * `null` exactly when the measurement is unavailable — a null is never a zero. */
export interface RoleSnapshotMetricProjection {
  registry: "native_snapshot" | "rich";
  identifier: string;
  meaning: string;
  unit: string;
  source: string;
  basis: string;
  formula_version: string | null;
  curve_basis: string | null;
  count_basis: string | null;
  window_basis: string | null;
  value: unknown;
  status: string;
  reason: string | null;
  currency: string | null;
  sample_size: number | null;
  sample_basis: string | null;
  quality_flags: string[];
}

export interface RoleSnapshotGroupProjection {
  key: string;
  label: string;
  metrics: RoleSnapshotMetricProjection[];
}

export interface RoleSnapshotSummaryValueProjection {
  field: string;
  value: unknown;
  status: string;
  reason: string | null;
  unit: string;
  basis: string;
  population: string;
  currency: string | null;
}

export interface RoleSnapshotSummaryTimestampProjection {
  field: string;
  value: unknown;
  status: string;
  reason: string | null;
  clock: string | null;
}

export interface RoleSnapshotSummaryProjection {
  available: boolean;
  unavailable_reason: string | null;
  values: RoleSnapshotSummaryValueProjection[];
  timestamps: RoleSnapshotSummaryTimestampProjection[];
  time_context: {
    clock: string | null;
    clock_reason: string | null;
    window_from: unknown;
    window_to: unknown;
    window_status: string;
    window_reason: string | null;
  } | null;
}

export interface RoleSnapshotIdentityProjection {
  candidate_id: string;
  run_identity: string;
  stage: string;
  role: string;
  attempt_identity: string | null;
  schema_version: number;
  calculation_version: string;
  rich_calculation_version: string;
}

export interface RoleSnapshotProjection {
  available: boolean;
  unavailable_reason: string | null;
  unavailable_detail: string | null;
  identity: RoleSnapshotIdentityProjection | null;
  evidence: {
    report_sha256: string | null;
    retained_raw_report: boolean | null;
    raw_report_byte_length: number | null;
    raw_report_sha256: string | null;
    evidence_locator: string | null;
    snapshot_content_sha256: string | null;
    rich_content_sha256: string | null;
    snapshot_created_at_utc: string | null;
    recorded_at_utc: string | null;
    persisted_generations: number | null;
  } | null;
  context: Record<string, RoleSnapshotFactProjection> | null;
  groups: RoleSnapshotGroupProjection[];
  panels: unknown[];
  summary: RoleSnapshotSummaryProjection;
  notes: string[];
}

/** ONE run role: its declared scope, the authenticated attempt it was resolved
 * against, and the extension actually retained for it. `run_identity` and
 * `attempt_identity` describe the extension and are `null` when nothing matched, so a
 * matched identity can never be read out of an absence. */
export interface RoleSnapshotRoleEntryProjection {
  role: string;
  label: string;
  stage: string | null;
  scoped_candidate_db_id: number;
  scoped_candidate_id: string;
  backtest_id: number | null;
  run_identity: string | null;
  attempt_identity: string | null;
  scoped_attempt_identity: string | null;
  availability: "available" | "unavailable";
  unavailable_reason: string | null;
  unavailable_detail: string | null;
  authentication: { available: boolean; status: string; limitation: string | null };
  snapshot: RoleSnapshotProjection;
}

export interface RoleSnapshotsProjection {
  available: boolean;
  label: string;
  note: string;
  columns: Record<string, string>;
  identity_labels: Record<string, string>;
  context_labels: Record<string, string>;
  roles: RoleSnapshotRoleEntryProjection[];
}

export type ProfessionalEvidenceStatus = "PASS" | "FAIL" | "INCONCLUSIVE" | "LEGACY";
export interface ProfessionalDecisionSummary {
  status: ProfessionalEvidenceStatus;
  profile_conformance: ProfessionalEvidenceStatus;
  statistical_sufficiency: ProfessionalEvidenceStatus;
  causality: ProfessionalEvidenceStatus;
  true_walk_forward: ProfessionalEvidenceStatus;
  reproducibility: ProfessionalEvidenceStatus;
  blockers: string[];
}
export interface PersistedEvidenceReference {
  record_id: number; status: ProfessionalEvidenceStatus; sha256: string; recorded_at_utc: string;
}
export interface ProfessionalProfileProjection {
  profile_id: number; profile_sha256: string; model: number;
  status: "PASS" | "INCONCLUSIVE" | "LEGACY"; fields: Record<string, unknown>;
}
export interface ProfessionalAttemptProjection {
  attempt_id: string; stage: string; ordinal: number; state: string; verdict: string | null;
  receipt_sha256: string | null; evidence_valid: boolean;
  dispatched_at_utc: string; committed_at_utc: string | null;
}
export interface WalkForwardCheckpointProjection {
  kind: string; fold_index: number; ordinal: number;
  payload: Record<string, unknown>; payload_sha256: string;
}
export interface StagedSearchAttemptProjection {
  attempt_ordinal: number; category: string; dispatch_id: string; identity_sha256: string;
  point_ordinal: number; outcome_sha256: string | null; receipt_sha256: string | null;
  search_cost_charge: number; status: string;
}
export interface StagedSearchCostProjection {
  integrity: "PASS" | "INCONCLUSIVE" | "LEGACY"; selection_total: number | null;
  categories: Record<string, number>; validation_counts: Record<string, number>;
  roots: Record<string, string | null>; policy: Record<string, unknown> | null;
  shortlist: Record<string, unknown> | null; attempts: StagedSearchAttemptProjection[];
}
export interface ProfessionalEvidenceProjection {
  integrity: "PASS" | "INCONCLUSIVE" | "LEGACY"; next_action: string;
  oos_status: "PASS" | "FAIL" | "NOT_SPENT"; profile: ProfessionalProfileProjection | null;
  causality: PersistedEvidenceReference | null; true_walk_forward: PersistedEvidenceReference | null;
  total_search_cost: number; attempts: ProfessionalAttemptProjection[];
  staged_search: StagedSearchCostProjection;
  walk_forward_checkpoints: WalkForwardCheckpointProjection[]; summary_lineage_sha256: string | null;
}
export interface OptimizationTrialProjection {
  pass_number: number; ordinal: number; parameters: Record<string, unknown>;
  metrics: Record<string, unknown>; verdict: string; tester_receipt_sha256: string;
}

export interface DesignDossierResponse {
  design: DesignLineageProjection;
  outcome: string;
  outcome_reason: string;
  timeline: StageProjection[];
  report_slugs: string[];
  candidate_id: string | null;
}

export interface ComparisonRow extends OosEvidenceFields {
  design_id: string | null;
  candidate_id: string | null;
  outcome: string;
  reason: string;
  metrics: MetricProjection[];
  report_slugs: string[];
}

export interface CampaignComparisonResponse {
  campaign_id: string;
  rows: ComparisonRow[];
}

export type ReportSearchCostVerdict =
  | "unmeasurable"
  | "uncharged"
  | "impossible_count"
  | "clears"
  | "below";

/** Search breadth and confidence stamped when this individual report was
 * written. Every field is nullable because legacy and partially corrupt
 * sidecars remain listable; consumers must not infer missing evidence. */
export interface ReportSearchCostResponse {
  verdict: ReportSearchCostVerdict | null;
  trade_count: number | null;
  trial_count: number | null;
  sharpe_per_trade: number | null;
  undeflated_confidence: number | null;
  selection_bar: number | null;
  deflated_confidence: number | null;
  approximate: boolean | null;
  measurable: boolean | null;
  charged: boolean | null;
  confident: boolean | null;
}

/** One generated operator report, as `GET /reports` lists it.
 *
 * Mirrors `rtb.api.models.ReportResponse`. `stage` is the FULL recorded
 * stage the writer minted into the filename; `stage_base` and `variant`
 * are its split -- `in-sample-ec50` arrives as all three. `phase` is
 * `design` or `candidate`, read off the directory name.
 *
 * Every metric is `| null` for three reasons the listing does not tell
 * apart: no sidecar, an unreadable key, or a genuinely undefined
 * measurement. No single one is the presence signal. */
export interface ReportResponse {
  slug: string;
  name: string;
  stage: string | null;
  stage_base: string | null;
  variant: string | null;
  title: string | null;
  phase: string | null;
  kind: string;
  generated_at: string | null;
  size_bytes: number;
  url: string;
  profit_factor: number | null;
  return_to_max_drawdown: number | null;
  max_drawdown_percent: number | null;
  max_stagnation_days: number | null;
  trade_count: number | null;
  search_cost: ReportSearchCostResponse | null;
}

/** What the NEXT research MCP server start will bind to.
 *
 * Mirrors `rtb.api.models.ResearchBindingResponse`. Every field but
 * `path` is `| null` because the binding file may be absent or partial;
 * `path` is where the server will look either way. */
export interface ResearchBindingResponse {
  path: string;
  campaign_id: string | null;
  symbol: string | null;
  period: string | null;
  from_date: string | null;
  to_date: string | null;
  min_trades: number | null;
  staging_root: string | null;
}

export interface ApprovedPackageResponse {
  id: number;
  candidate_id: number;
  manifest: Record<string, unknown>;
  code_sha256: string;
  package_sha256: string;
  recorded_at_utc: string;
}

export interface StrategyLibrarySupportedInputResponse {
  name: string;
  kind: string;
  required: boolean;
  minimum: number | null;
  maximum: number | null;
}

export interface StrategyLibraryDependencyResponse {
  path: string;
  sha256: string;
}

export interface StrategyLibraryVersionResponse {
  version_id: string;
  library_strategy_id: string;
  description: string;
  created_at_utc: string;
  source_sha256: string;
  manifest_sha256: string;
  provenance_sha256: string | null;
  dependencies: { kernel_version: string; dependencies: StrategyLibraryDependencyResponse[] };
  supported_inputs: StrategyLibrarySupportedInputResponse[];
  checks: Record<string, string> | null;
  qualified: boolean;
  eligible_for_compatibility_execution: boolean;
  technical_qualification: Record<string, unknown> | null;
  subject_symbol: string | null;
  subject_timeframe: string | null;
}

export interface StrategyLibraryPendingResponse {
  pending_id: string;
  library_strategy_id: string;
  design_id: string;
  campaign_id: string;
  candidate_id: string;
  provenance_sha256: string;
  authored_source_sha256: string;
  missing_metadata: string[];
  reason: string;
  created_at_utc: string;
  resolved_version_id: string | null;
}

/** One RUN of a catalogue's own database that used the strategy. No performance
 * figure travels here: `final_verdict` only says a completed final evaluation
 * exists, and `final_results_source` names the report source that serves it. */
export interface StrategyLibraryRunResponse {
  campaign_id: string;
  candidate_id: string | null;
  symbol: string | null;
  timeframe: string | null;
  final_verdict: "approved" | "rejected" | "positive_inconclusive" | null;
  final_results_source: string | null;
}

export interface StrategyLibraryStrategyResponse {
  library_strategy_id: string;
  name: string | null;
  description: string | null;
  created_at_utc: string | null;
  versions: StrategyLibraryVersionResponse[];
  pending_registrations: StrategyLibraryPendingResponse[];
  /** Canonical origin identity (`64` lowercase hex characters) of the source
   * this strategy was read from, or `null` for the primary origin.
   *
   * OPTIONAL because a response from a server that does not select sources
   * predates the field. Absence states nothing about an origin and is never
   * normalised into one: a caller that needs an origin identity must treat an
   * absent value as unknown, not as primary. */
  origin_key?: string | null;
  authorship?: "authored_draft" | "registered" | null;
  /** Validated directory reference, not a file download or OS action. */
  workspace_directory?: string | null;
  /** RUNs recorded for this strategy in THIS catalogue's database. Absent on an
   * older server and `null` when the database could not be read: both mean
   * unknown, never "no RUN". */
  runs?: StrategyLibraryRunResponse[] | null;
}

/** One declared origin whose results could not be read.
 *
 * `origin_key` is the canonical identity of the origin that failed, or `null`
 * when the failure is about the catalogue as a whole (a legacy server with no
 * source health at all). `reason` is the backend's own cause vocabulary and is
 * deliberately NOT enumerated here: a new cause is not a client-side outage. */
export interface StrategyLibraryUnavailableOriginResponse {
  origin_key: string | null;
  reason: string;
}

/** `GET /strategy-library?include_sources=true`.
 *
 * A CANONICAL envelope, never a bare array. `partial` is the catalogue's own
 * completeness claim, and `unavailable_origins` names every origin that could
 * not be read; a strategy absent from the list has NOT been proven healthy.
 * Only `partial: false` with an empty list means nothing was missing. */
export interface StrategyLibraryCatalogueResponse {
  strategies: StrategyLibraryStrategyResponse[];
  unavailable_origins: StrategyLibraryUnavailableOriginResponse[];
  partial: boolean;
}

export type StrategyLibraryCatalogueVersion = Pick<StrategyLibraryVersionResponse,
  "version_id" | "library_strategy_id" | "created_at_utc" | "source_sha256" | "manifest_sha256"
> & Partial<Pick<StrategyLibraryVersionResponse,
  "eligible_for_compatibility_execution" | "subject_symbol" | "subject_timeframe"
>>;

export type StrategyLibraryCatalogueEntry = Omit<StrategyLibraryStrategyResponse, "versions"> & {
  versions: StrategyLibraryCatalogueVersion[];
};

export type StrategyLibraryCatalogueSummary = Omit<StrategyLibraryCatalogueResponse, "strategies"> & {
  strategies: StrategyLibraryCatalogueEntry[];
};

export interface StrategyLibraryEvidenceResponse {
  evidence_id: string;
  check_kind: string;
  state: string;
  observed_at_utc: string;
  recorded_at_utc: string;
  subject_source_sha256: string | null;
  subject_ex5_sha256: string | null;
  design_id: string;
  campaign_id: string;
  candidate_id: string;
  context: Record<string, unknown>;
  detail: Record<string, unknown>;
}

export interface StrategyLibraryEvaluationLinkResponse {
  evaluation_link_id: string;
  version_id: string;
  manifest_sha256: string;
  campaign_id: string | null;
  design_id: string | null;
  candidate_id: string | null;
  symbol: string | null;
  timeframe: string | null;
  effective_inputs: Record<string, unknown>;
  native_result_reference: string | null;
  created_at_utc: string;
}

export interface StrategyLibraryVersionDetailResponse {
  strategy: StrategyLibraryStrategyResponse;
  version: StrategyLibraryVersionResponse;
  evidence: StrategyLibraryEvidenceResponse[];
  evaluation_links: StrategyLibraryEvaluationLinkResponse[];
}

export interface StrategyLibraryPreviewCriterionResponse {
  name: string;
  status: string;
  reason: string;
  evidence: Record<string, unknown>;
}

export interface StrategyLibraryReusePreviewRequested {
  version_id: string | null;
  library_strategy_id: string | null;
  expected_manifest_sha256: string | null;
  symbol: string | null;
  timeframe: string | null;
  direction: string | null;
  profile_id: number | null;
  requested_capital: number | null;
  requested_inputs: Record<string, unknown> | null;
  evaluation_windows: { start_utc: string; end_utc: string }[] | null;
}

export interface StrategyLibraryReusePreviewResponse {
  version_id: string | null;
  library_strategy_id: string | null;
  manifest_sha256: string | null;
  provenance_sha256: string | null;
  source_sha256: string | null;
  status: string;
  qualified: boolean;
  executable: boolean;
  blocked_reason: string | null;
  blockers: string[];
  criteria: StrategyLibraryPreviewCriterionResponse[];
  technical_qualification: Record<string, unknown> | null;
  requested: Record<string, unknown>;
}

export interface StrategyLibraryReusePreviewRequest {
  symbol: string;
  timeframe: string;
  direction: string;
  profile_id: number;
  requested_capital: number;
  inputs_json: string;
  evaluation_windows_json: string;
  /** Origin selector. `undefined`/`null` are the ONLY absent forms; a present
   * value is forwarded verbatim so the backend refuses an unusable selector
   * rather than this client previewing the primary origin instead. */
  origin_key?: string | null;
}

export interface AuditResultResponse {
  id: number;
  approved_package_id: number;
  audit_hash: string;
  deals_sha256: string;
  terminal_id: string;
  account_login: number;
  account_kind: string;
  window_start_utc: string;
  window_end_utc: string;
  verdict: string;
  blocked_reason: string | null;
  comparison: Record<string, unknown> | null;
  threshold_config: Record<string, unknown>;
  deal_count: number;
  recorded_at_utc: string;
}

/** Request body for `POST /audits/run`. `candidate_id` is the NUMERIC
 * row id (`CandidateResponse.id`), distinct from the STRING business
 * `candidate_id` used to navigate to `GET /candidates/{id}` — never
 * conflate the two (design decision "Candidate IDs"). */
export interface AuditRunRequest {
  terminal_id: string;
  candidate_id: number;
  window_start_utc: string;
  window_end_utc: string;
}

/** Request body for `POST /campaigns` — mirrors
 * `rtb.api.models.CampaignCreateRequest`.
 *
 * The three object-valued fields are deliberately typed as open records
 * rather than as a full client-side mirror of the backend's nested
 * `RobustnessConfigRequest` (four sections, ~30 optional numeric fields,
 * two arrays of axis objects). Two reasons, both about not owning a
 * second copy of a contract this app does not validate:
 *
 *   * every one of those optional fields is `exclude_unset` on the
 *     server, so an ABSENT key takes the engine's default while an
 *     explicit `null` is a set value the engine dataclass then rejects.
 *     A mirrored TypeScript interface invites exactly that null, because
 *     an untouched form field is naturally serialized rather than
 *     omitted;
 *   * the defaults and the accepted key set are engine-owned
 *     (`rtb.walkforward.config`, `rtb.sensitivity.config`,
 *     `rtb.robustness.config`, `rtb.optimization.config`). Restating
 *     them here would drift silently the moment an engine gains a field,
 *     and the server's `extra="forbid"` already refuses an unknown key
 *     with a 422 the form surfaces verbatim.
 *
 * So the operator declares this object as JSON and the server remains the
 * single validator — the same division of labour `AuditRunRequest` uses
 * (spec `frontend-shell`, "Audit-trigger form invokes the validated
 * endpoint only"). */
export type OOSPromotionPolicySelection = "professional" | "none";

export interface CampaignCreateRequest {
  campaign_id: string;
  symbol: string;
  timeframe: string;
  spec: Record<string, unknown>;
  limits: Record<string, unknown>;
  train_start_utc: string;
  train_end_utc: string;
  validation_start_utc: string;
  validation_end_utc: string;
  oos_start_utc: string;
  oos_end_utc: string;
  robustness_config: Record<string, unknown>;
  execution_profile_id: number;
  screening_opt_in: boolean;
  oos_promotion_policy?: OOSPromotionPolicySelection;
  execution_fidelity?: Record<string, unknown>;
}

export interface StoredExecutionProfileResponse {
  id: number; schema_version: number; model: number;
  profile_sha256: string; recorded_at_utc: string;
  readiness: "READY" | "INCONCLUSIVE";
  blockers: string[]; fields: Record<string, Record<string, unknown>>;
}

export type CampaignProfileCompatibilityRequest = Omit<
  CampaignCreateRequest,
  "campaign_id" | "spec" | "execution_profile_id" | "screening_opt_in" | "oos_promotion_policy" | "execution_fidelity"
>;

export interface ExecutionProfileCompatibilityResponse {
  profile_id: number;
  compatible: boolean;
  blockers: string[];
}

export interface CampaignCreationField {
  path: string;
  kind: "string" | "integer" | "number" | "boolean" | "collection";
  required: boolean;
  nullable: boolean;
  collection: boolean;
  item_kind?: "string" | "integer" | "number" | "boolean";
  write_once: boolean;
  default?: unknown;
  default_literal?: string;
  /** A value the client sends unchanged and the operator never types (format metadata). */
  fixed?: unknown;
  /** The only values the backend accepts for this field. */
  choices?: number[];
  /** Named, ordered positions of a fixed-length collection (e.g. Monday..Sunday). */
  positions?: string[];
}

export interface CampaignCreationSchema {
  schema_version: number;
  fields: CampaignCreationField[];
}
