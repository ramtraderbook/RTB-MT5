/** Hand-written response-CONTRACT guards, one per response interface in
 * `./types.ts`.
 *
 * `phase-8-round2`: the first round of this hardening shipped only
 * `isJsonObject` / `isJsonObjectArray`, which asserted `value is T` from
 * nothing but "it is an object". That is a SHAPE check, not a CONTRACT
 * check, and it let `{}` through as a valid `CandidateDetailResponse` — so
 * a structurally wrong 200 still reached a view, where reading a missing
 * field threw a TypeError and the whole tree was unmounted by
 * `AppErrorBoundary` instead of showing the localized
 * "Invalid response body" error the guards were added to produce.
 *
 * These predicates check every field the corresponding TypeScript
 * interface declares REQUIRED, with its declared primitive kind. They are
 * deliberately ONE LEVEL DEEP and this module does not pretend otherwise:
 *
 *   - `Record<string, unknown>` fields (`spec`, `params`, `manifest`,
 *     `comparison`, ...) are checked as "is a JSON object", never
 *     field-by-field. They mirror `dict[str, Any]` on the backend, which
 *     has no field-level contract to mirror.
 *   - `unknown[]` fields (`fold_windows`, `grid_points`, ...) are checked
 *     as "is an array", never element-by-element, for the same reason.
 *   - The five nullable evidence blocks on `CandidateDetailResponse` are
 *     checked as "null or a JSON object". Their fields are NOT validated
 *     because no code path reads a named field of them: `EvidenceBlock`
 *     renders whatever `Object.entries` yields. Validating them deeper
 *     would add contract surface without preventing any defect.
 *
 * No schema library and no runtime dependency: the whole contract is
 * every response model in `types.ts`, with fully enumerated fields --
 * a COUNT here goes stale on the next model and did twice, so the rule
 * names the source rather than a number.
 *
 * Mirrors `types.ts` exactly like
 * itself (design decision "Types" — a thin hand-written mirror). */

import type { BodyGuard } from "./client";
import type {
  ApprovedPackageResponse,
  AuditResultResponse,
  CampaignResponse,
  CampaignComparisonResponse,
  CandidateDossierResponse,
  CandidateDetailResponse,
  CandidateResponse,
  DivergenceDecisionResponse,
  ScreeningDecisionResponse,
  MonteCarloVisualizationArtifact,
  MonteCarloVisualizationResponse,
  DesignDossierResponse,
  ReportResponse,
  ResearchBindingResponse,
  FinalResultArtifactResponse,
  FinalResultAssetCountResponse,
  FinalResultDetailResponse,
  FinalResultListResponse,
  FinalResultReportResponse,
  FinalResultResponse,
  FinalResultSourceCoverageItem,
  StrategyLibraryCatalogueResponse,
  StrategyLibraryCatalogueSummary,
  StrategyLibraryReusePreviewResponse,
  StrategyLibraryStrategyResponse,
  StrategyLibraryVersionDetailResponse,
} from "./types";

/** True for a JSON object (`{...}`) — explicitly NOT for `null` (whose
 * `typeof` is also `"object"`) and NOT for an array. */
export function isJsonObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** A single-field check. Returns `boolean` rather than a type predicate:
 * the narrowing is asserted once, per response model, by the exported
 * `is*Response` predicates below. */
type FieldCheck = (value: unknown) => boolean;

const num: FieldCheck = (value) => typeof value === "number";
const finiteNum: FieldCheck = (value) => typeof value === "number" && Number.isFinite(value);
const integer: FieldCheck = (value) => typeof value === "number" && Number.isInteger(value);
const bool: FieldCheck = (value) => typeof value === "boolean";
const str: FieldCheck = (value) => typeof value === "string";
const nonEmptyStr: FieldCheck = (value) => typeof value === "string" && value.length > 0;
const scalar: FieldCheck = (value) =>
  value === null || ["string", "number", "boolean"].includes(typeof value);
/** `Record<string, unknown>` / `dict[str, Any]` — object-ness only.
 * (No `boolean` or `unknown[]` check exists here because no TOP-LEVEL
 * field of any response model has those kinds; the `passed` /
 * `fold_windows` fields live inside the evidence blocks, which this module
 * deliberately does not descend into — see the module comment.) */
const jsonObject: FieldCheck = (value) => isJsonObject(value);
/** `X | null` / `X | None`. `undefined` (a MISSING field) still fails —
 * an absent field is a contract violation, not a null value. */
const nullable =
  (check: FieldCheck): FieldCheck =>
  (value) =>
    value === null || check(value);

type FieldSpec = Record<string, FieldCheck>;

/** True when `value` is a JSON object and every field in `spec` is present
 * with the declared kind. Extra fields are ALLOWED on purpose: a backend
 * that adds a field is not breaking any view, and rejecting it would turn
 * a forward-compatible deploy into a client-side outage. */
function matchesSpec(value: unknown, spec: FieldSpec): boolean {
  if (!isJsonObject(value)) return false;
  return Object.entries(spec).every(([field, check]) => check(value[field]));
}

const CAMPAIGN_FIELDS: FieldSpec = {
  id: num,
  campaign_id: str,
  spec: jsonObject,
  limits: jsonObject,
  train_start_utc: str,
  train_end_utc: str,
  validation_start_utc: str,
  validation_end_utc: str,
  oos_start_utc: str,
  oos_end_utc: str,
  state: str,
  created_at_utc: str,
  screening_opt_in: bool,
};

const CANDIDATE_FIELDS: FieldSpec = {
  id: num,
  campaign_id: num,
  candidate_id: str,
  state: str,
  params: jsonObject,
  lineage_strategy_id: nullable(str),
  generation: num,
  optimization_passes: num,
  parameter_count: num,
  complexity_score: num,
  created_at_utc: str,
};

const CANDIDATE_DETAIL_FIELDS: FieldSpec = {
  ...CANDIDATE_FIELDS,
  oos_result: nullable(jsonObject),
  walk_forward_result: nullable(jsonObject),
  sensitivity_result: nullable(jsonObject),
  monte_carlo_result: nullable(jsonObject),
  // `phase-8-round2` R2-F1: the fifth evidence block. Required and
  // nullable exactly like the four above it — a response that OMITS it is
  // a contract violation, not a candidate without optimization evidence.
  optimization_result: nullable(jsonObject),
  tick_divergences: (value) => Array.isArray(value) && value.every(divergenceIncident),
};

const APPROVED_PACKAGE_FIELDS: FieldSpec = {
  id: num,
  candidate_id: num,
  manifest: jsonObject,
  code_sha256: str,
  package_sha256: str,
  recorded_at_utc: str,
};

const AUDIT_RESULT_FIELDS: FieldSpec = {
  id: num,
  approved_package_id: num,
  audit_hash: str,
  deals_sha256: str,
  terminal_id: str,
  account_login: num,
  account_kind: str,
  window_start_utc: str,
  window_end_utc: str,
  verdict: str,
  blocked_reason: nullable(str),
  comparison: nullable(jsonObject),
  threshold_config: jsonObject,
  deal_count: num,
  recorded_at_utc: str,
};

const SEARCH_COST_VERDICTS = new Set([
  "unmeasurable",
  "uncharged",
  "impossible_count",
  "clears",
  "below",
]);

const REPORT_SEARCH_COST_FIELDS: FieldSpec = {
  verdict: nullable((value) => typeof value === "string" && SEARCH_COST_VERDICTS.has(value)),
  trade_count: nullable(integer),
  trial_count: nullable(integer),
  sharpe_per_trade: nullable(finiteNum),
  undeflated_confidence: nullable(finiteNum),
  selection_bar: nullable(finiteNum),
  deflated_confidence: nullable(finiteNum),
  approximate: nullable(bool),
  measurable: nullable(bool),
  charged: nullable(bool),
  confident: nullable(bool),
};

const reportSearchCost: FieldCheck = (value) =>
  matchesSpec(value, REPORT_SEARCH_COST_FIELDS);

export function isCampaignResponse(value: unknown): value is CampaignResponse {
  return matchesSpec(value, CAMPAIGN_FIELDS);
}

export function isCandidateResponse(value: unknown): value is CandidateResponse {
  return matchesSpec(value, CANDIDATE_FIELDS);
}

const DIVERGENCE_STATUSES = new Set(["pending", "auto_continued", "continued", "rejected"]);
const divergenceWeights: FieldCheck = (value) => matchesSpec(value, {
  net_profit_fraction: nullable(finiteNum),
  gross_profit_fraction: nullable(finiteNum),
  gross_loss_fraction: nullable(finiteNum),
});
const OOS_HIDDEN_RESULT_KEYS = new Set([
  "weights", "net_profit", "gross_profit", "gross_loss",
  "net_profit_fraction", "gross_profit_fraction", "gross_loss_fraction",
  "net_profit_weight", "gross_profit_weight", "gross_loss_weight",
  "performance", "performance_metrics", "result", "result_metrics",
]);
const divergenceIncident: FieldCheck = (value) => {
  if (!isJsonObject(value) || !matchesSpec(value, {
    id: integer,
    professional_attempt_id: str,
    stage: str,
    ordinal: integer,
    is_oos: bool,
    status: (item) => typeof item === "string" && DIVERGENCE_STATUSES.has(item),
    receipt_sha256: str,
    payload_sha256: str,
    actionable: bool,
    recorded_at_utc: str,
    source_evidence: jsonObject,
    active_facts: (item) => Array.isArray(item) && item.every(isJsonObject),
    decision: nullable(jsonObject),
    projection_kind: (item) => item === "oos" || item === "non_oos",
  })) return false;
  if (value.projection_kind === "oos") return value.is_oos === true &&
    !Object.keys(value).some((key) => OOS_HIDDEN_RESULT_KEYS.has(key));
  return value.is_oos === false && divergenceWeights(value.weights);
};

export function isCandidateDetailResponse(value: unknown): value is CandidateDetailResponse {
  return matchesSpec(value, CANDIDATE_DETAIL_FIELDS);
}

export function isScreeningDecisionResponse(value: unknown): value is ScreeningDecisionResponse {
  if (!isJsonObject(value) || !matchesSpec(value, {
    candidate_id: nonEmptyStr,
    decision: (item) => item === "continue" || item === "reject",
    disposition: (item) => item === "resumable" || item === "rejected",
  })) return false;
  return (value.decision === "continue" && value.disposition === "resumable") ||
    (value.decision === "reject" && value.disposition === "rejected");
}

export function isDivergenceDecisionResponse(value: unknown): value is DivergenceDecisionResponse {
  if (!isJsonObject(value) || !matchesSpec(value, {
    incident_id: integer,
    decision: (item) => item === "continue" || item === "reject",
    disposition: (item) => item === "resumable" || item === "rejected",
    actionable: bool,
  })) return false;
  return (value.decision === "continue" && value.disposition === "resumable") ||
    (value.decision === "reject" && value.disposition === "rejected");
}

const percentileKeys = ["p05", "p10", "p25", "p50", "p75", "p90", "p95"] as const;
const finiteArray = (value: unknown): value is number[] =>
  Array.isArray(value) && value.every((item) => typeof item === "number" && Number.isFinite(item));
const finiteJson = (value: unknown): boolean =>
  value === null || typeof value === "string" || typeof value === "boolean" ||
  (typeof value === "number" && Number.isFinite(value)) ||
  (Array.isArray(value) && value.every(finiteJson)) ||
  (isJsonObject(value) && Object.values(value).every(finiteJson));

function isVisualizationArtifact(value: unknown): value is MonteCarloVisualizationArtifact {
  if (!isJsonObject(value) || value.schema_version !== 1 || !nonEmptyStr(value.unit)) return false;
  const axis = value.step_axis;
  const percentiles = value.percentiles;
  if (!finiteArray(axis) || axis.length === 0 || axis.length > 4096) return false;
  if (!axis.every((step, index) => Number.isInteger(step) && step === index)) return false;
  if (!finiteArray(value.observed) || value.observed.length !== axis.length) return false;
  if (!isJsonObject(percentiles) || !percentileKeys.every((key) => {
    const curve = percentiles[key];
    return finiteArray(curve) && curve.length === axis.length;
  })) return false;
  if (!Array.isArray(value.representative_paths) ||
    value.representative_paths.length < 20 || value.representative_paths.length > 25) return false;
  if (!value.representative_paths.every((path) => isJsonObject(path) &&
    Number.isInteger(path.rank) && Number(path.rank) >= 0 &&
    Number.isInteger(path.simulation_index) && Number(path.simulation_index) >= 0 &&
    finiteArray(path.values) && path.values.length === axis.length)) return false;
  if (!isJsonObject(value.provenance) || !Number.isInteger(value.provenance.seed) ||
    !isJsonObject(value.provenance.config) || !finiteJson(value.provenance.config) ||
    !nonEmptyStr(value.provenance.engine_version) ||
    !nonEmptyStr(value.provenance.numpy_version) || typeof value.provenance.input_sha256 !== "string" ||
    !/^[0-9a-f]{64}$/.test(value.provenance.input_sha256)) return false;
  const points = value.observed.length + percentileKeys.reduce((sum, key) =>
    sum + (percentiles[key] as number[]).length, 0) + value.representative_paths.reduce((sum, path) => sum + path.values.length, 0);
  return points <= 135168;
}

export function isMonteCarloVisualizationResponse(
  value: unknown,
): value is MonteCarloVisualizationResponse {
  if (!isJsonObject(value) || !nullable(str)(value.reason)) return false;
  if (value.status === "available") {
    return isVisualizationArtifact(value.artifact) &&
      new TextEncoder().encode(JSON.stringify(value.artifact)).length <= 2 * 1024 * 1024;
  }
  return ["legacy_absent", "malformed", "unsupported"].includes(String(value.status)) &&
    value.artifact === null && typeof value.reason === "string" && value.reason.length > 0;
}

const arrayOf = (check: FieldCheck): FieldCheck =>
  (value) => Array.isArray(value) && value.every(check);
const stringArray: FieldCheck = arrayOf(str);
const STAGE_STATUSES = new Set(["passed", "failed", "inconclusive", "unavailable", "not_reached"]);
const metric: FieldCheck = (value) =>
  matchesSpec(value, {
    label: nonEmptyStr,
    value: scalar,
    unit: nullable(str),
    provenance: nonEmptyStr,
    unavailable_reason: nullable(str),
  });
const threshold: FieldCheck = (value) =>
  matchesSpec(value, { label: nonEmptyStr, value: scalar, unit: nullable(str) }) &&
  isJsonObject(value) && value.value !== null;
const stage: FieldCheck = (value) =>
  matchesSpec(value, {
    key: nonEmptyStr,
    status: (item) => typeof item === "string" && STAGE_STATUSES.has(item),
    label: nonEmptyStr,
    reason: nullable(str),
    occurred_at_utc: nullable(str),
    source: nonEmptyStr,
    metrics: arrayOf(metric),
    thresholds: arrayOf(threshold),
  });
const design: FieldCheck = (value) =>
  matchesSpec(value, {
    design_id: nonEmptyStr,
    campaign_id: nonEmptyStr,
    status: nonEmptyStr,
    candidate_id: nullable(str),
    failure_stage: nullable(str),
    created_at_utc: str,
    finalized_at_utc: nullable(str),
  });
const attempt: FieldCheck = (value) =>
  matchesSpec(value, {
    pass_number: integer,
    verdict: (item) => item === "passed" || item === "failed",
    objective_name: nonEmptyStr,
    top_observed_score: finiteNum,
    top_observed_index: integer,
    grid_points_evaluated: integer,
    evaluation_from_utc: str,
    evaluation_to_utc: str,
    recorded_at_utc: str,
    top_observed_parameters: arrayOf(metric),
  });
const limitation: FieldCheck = (value) =>
  matchesSpec(value, {
    key: (item) => ["balance_not_equity", "monte_carlo_summary_only", "funnel_global_scope", "selection_bias", "swap_drift", "discard_has_no_calibration", "m1_never_approves"].includes(String(item)),
    title: nonEmptyStr,
    explanation: nonEmptyStr,
  });
const PROFESSIONAL_STATUSES = new Set(["PASS", "FAIL", "INCONCLUSIVE", "LEGACY"]);
const professionalStatus: FieldCheck = (value) => typeof value === "string" && PROFESSIONAL_STATUSES.has(value);
const professionalSummary: FieldCheck = (value) => matchesSpec(value, {
  status: professionalStatus, profile_conformance: professionalStatus,
  statistical_sufficiency: professionalStatus, causality: professionalStatus,
  true_walk_forward: professionalStatus, reproducibility: professionalStatus,
  blockers: stringArray,
});
const evidenceReference: FieldCheck = (value) => matchesSpec(value, {
  record_id: integer, status: professionalStatus, sha256: nonEmptyStr, recorded_at_utc: str,
});
const professionalProfile: FieldCheck = (value) => matchesSpec(value, {
  profile_id: integer, profile_sha256: nonEmptyStr, model: integer,
  status: professionalStatus, fields: jsonObject,
});
const professionalAttempt: FieldCheck = (value) => matchesSpec(value, {
  attempt_id: nonEmptyStr, stage: nonEmptyStr, ordinal: integer, state: nonEmptyStr,
  verdict: nullable(str), receipt_sha256: nullable(str), evidence_valid: bool,
  dispatched_at_utc: str, committed_at_utc: nullable(str),
});
const walkForwardCheckpoint: FieldCheck = (value) => matchesSpec(value, {
  kind: nonEmptyStr, fold_index: integer, ordinal: integer, payload: jsonObject,
  payload_sha256: nonEmptyStr,
});
const stagedSearchAttempt: FieldCheck = (value) => matchesSpec(value, {
  attempt_ordinal: integer, category: nonEmptyStr, dispatch_id: nonEmptyStr,
  identity_sha256: nonEmptyStr, point_ordinal: integer, outcome_sha256: nullable(str),
  receipt_sha256: nullable(str), search_cost_charge: integer, status: nonEmptyStr,
});
const stagedSearch: FieldCheck = (value) => matchesSpec(value, {
  integrity: professionalStatus, selection_total: nullable(integer),
  categories: (item) => isJsonObject(item) && Object.values(item).every(integer),
  validation_counts: (item) => isJsonObject(item) && Object.values(item).every(integer),
  roots: (item) => isJsonObject(item) && Object.values(item).every(nullable(str)),
  policy: nullable(jsonObject), shortlist: nullable(jsonObject),
  attempts: arrayOf(stagedSearchAttempt),
});
const professionalEvidence: FieldCheck = (value) => matchesSpec(value, {
  integrity: professionalStatus, next_action: nonEmptyStr,
  oos_status: (item) => item === "PASS" || item === "FAIL" || item === "NOT_SPENT",
  profile: nullable(professionalProfile), causality: nullable(evidenceReference),
  true_walk_forward: nullable(evidenceReference), total_search_cost: integer,
  staged_search: stagedSearch,
  attempts: arrayOf(professionalAttempt), walk_forward_checkpoints: arrayOf(walkForwardCheckpoint),
  summary_lineage_sha256: nullable(str),
});
const optimizationTrial: FieldCheck = (value) => matchesSpec(value, {
  pass_number: integer, ordinal: integer, parameters: jsonObject, metrics: jsonObject,
  verdict: nonEmptyStr, tester_receipt_sha256: nonEmptyStr,
});
const screening: FieldCheck = (value) => matchesSpec(value, {
  state: (item) => ["not_enabled", "pending", "continue", "reject", "unavailable"].includes(String(item)),
  actionable: bool, decision: nullable((item) => item === "continue" || item === "reject"),
  recorded_at_utc: nullable(str), continuation_cost: str,
});
const funnelCalibration: FieldCheck = (value) => matchesSpec(value, {
  scope: (item) => item === "global_by_policy", observations: integer, first_passes: integer,
  second_passes: integer, failures: integer, first_choice_pass_rate: nullable(finiteNum),
  second_choice_pass_rate: nullable(finiteNum), no_pass_rate: nullable(finiteNum),
  status: (item) => ["CALIBRATING", "REVIEW_REQUIRED", "ACCEPTABLE"].includes(String(item)),
});

export function isCandidateDossierResponse(value: unknown): value is CandidateDossierResponse {
  return matchesSpec(value, {
    candidate: (item) => isCandidateResponse(item),
    outcome: nonEmptyStr,
    outcome_reason: str,
    timeline: arrayOf(stage),
    optimization_attempts: arrayOf(attempt),
    design: nullable(design),
    report_slugs: stringArray,
    limitations: arrayOf(limitation),
    screening: nullable(screening),
    funnel_calibration: nullable(funnelCalibration),
    professional_summary: nullable(professionalSummary),
    professional_evidence: nullable(professionalEvidence),
    optimization_trials: arrayOf(optimizationTrial),
  });
}

export function isDesignDossierResponse(value: unknown): value is DesignDossierResponse {
  return matchesSpec(value, {
    design,
    outcome: nonEmptyStr,
    outcome_reason: str,
    timeline: arrayOf(stage),
    report_slugs: stringArray,
    candidate_id: nullable(str),
  });
}

const comparisonRow: FieldCheck = (value) =>
  matchesSpec(value, {
    design_id: nullable(str),
    candidate_id: nullable(str),
    outcome: nonEmptyStr,
    reason: str,
    metrics: arrayOf(metric),
    report_slugs: stringArray,
  });

export function isCampaignComparisonResponse(value: unknown): value is CampaignComparisonResponse {
  return matchesSpec(value, { campaign_id: nonEmptyStr, rows: arrayOf(comparisonRow) });
}

export function isApprovedPackageResponse(value: unknown): value is ApprovedPackageResponse {
  return matchesSpec(value, APPROVED_PACKAGE_FIELDS);
}

export function isAuditResultResponse(value: unknown): value is AuditResultResponse {
  return matchesSpec(value, AUDIT_RESULT_FIELDS);
}

const REPORT_FIELDS: FieldSpec = {
  slug: str,
  name: str,
  stage: nullable(str),
  stage_base: nullable(str),
  variant: nullable(str),
  title: nullable(str),
  phase: nullable(str),
  kind: str,
  generated_at: nullable(str),
  size_bytes: num,
  url: str,
  profit_factor: nullable(num),
  return_to_max_drawdown: nullable(num),
  max_drawdown_percent: nullable(num),
  max_stagnation_days: nullable(num),
  trade_count: nullable(num),
  search_cost: nullable(reportSearchCost),
};

export function isReportResponse(value: unknown): value is ReportResponse {
  return matchesSpec(value, REPORT_FIELDS);
}

const FINAL_RESULT_FIELDS: FieldSpec = {
  candidate_id: nonEmptyStr,
  campaign_id: nonEmptyStr,
  verdict: (value) => value === "approved" || value === "rejected" || value === "positive_inconclusive",
  completion: (value) => value === "complete",
  evidence_integrity: (value) => value === "verified" || value === "inconclusive",
  final_oos_recorded_at_utc: str,
  strategy_id: nonEmptyStr,
  strategy_version: integer,
  symbol: nonEmptyStr,
  timeframe: nonEmptyStr,
  total_net_profit: finiteNum,
  profit_factor: nullable(finiteNum),
  return_to_max_drawdown: nullable(finiteNum),
  max_drawdown: nullable(finiteNum),
  max_drawdown_percent: nullable(finiteNum),
  total_trades: integer,
};

export function isFinalResultResponse(value: unknown): value is FinalResultResponse {
  return matchesSpec(value, FINAL_RESULT_FIELDS);
}

export function isFinalResultAssetCountResponse(value: unknown): value is FinalResultAssetCountResponse {
  return matchesSpec(value, { symbol: nonEmptyStr, timeframe: nonEmptyStr, count: integer });
}

export function isFinalResultArtifactResponse(value: unknown): value is FinalResultArtifactResponse {
  return matchesSpec(value, { available: bool });
}

export function isFinalResultListResponse(value: unknown): value is FinalResultListResponse {
  return matchesSpec(value, {
    items: arrayOf(isFinalResultResponse),
    total: integer,
    counters: (item) => matchesSpec(item, { approved: integer, rejected: integer, total: integer }),
    asset_counts: arrayOf(isFinalResultAssetCountResponse),
    limit: integer,
    offset: integer,
  });
}

export function isFinalResultDetailResponse(value: unknown): value is FinalResultDetailResponse {
  return matchesSpec(value, {
    ...FINAL_RESULT_FIELDS,
    final_oos_metrics: nullable(jsonObject),
    artifacts: (item) => isJsonObject(item) &&
      isFinalResultArtifactResponse(item.approved_package) &&
      isFinalResultArtifactResponse(item.final_oos_metrics),
    demo_package: (item) => item === undefined || item === null || matchesSpec(item, {
      exported: bool,
      directory: str,
      absolute_directory: str,
      preset_file: nullable(str),
      export_command: nullable(str),
    }),
  });
}

const FINAL_RESULT_REPORT_METRIC_FIELDS: FieldSpec = {
  total_net_profit: finiteNum,
  return_to_max_drawdown: nullable(finiteNum),
  max_drawdown: nullable(finiteNum),
  max_drawdown_percent: nullable(finiteNum),
  profit_factor: nullable(finiteNum),
  total_trades: integer,
};

/** One declared source and whether its results could be read.
 *
 * `cause` is checked as a nullable string, not against an enumerated set:
 * the backend owns that vocabulary and a new cause is not a client-side
 * outage. What IS required is `available` and the presence of `cause` (null
 * when available), because the catalogue uses exactly those to warn.
 * `schema` is `number | null` on purpose -- SQLite's `user_version` is an
 * integer, and `Number.isInteger` on a boolean `true` is false, so a
 * boolean cannot slip through as `1`. */
export function isFinalResultSourceCoverageItem(
  value: unknown,
): value is FinalResultSourceCoverageItem {
  return matchesSpec(value, {
    source_id: nonEmptyStr,
    label: nonEmptyStr,
    available: bool,
    count: integer,
    schema: nullable(integer),
    cause: nullable(str),
  });
}

/** The source-aware identity of one catalogue row. Validated because the
 * LIST is built from it: a missing `source` or `result_key` would make two
 * colliding candidate ids render as one row with a fallback key, which is
 * exactly the defect this contract exists to prevent. */
const finalResultReportItem: FieldCheck = (value) =>
  matchesSpec(value, {
    candidate_id: nonEmptyStr,
    campaign_id: nonEmptyStr,
    verdict: (item) => item === "approved" || item === "rejected" || item === "positive_inconclusive",
    symbol: nonEmptyStr,
    timeframe: nonEmptyStr,
    strategy_id: nonEmptyStr,
    display_name: nonEmptyStr,
    design_id: nullable(str),
    completed_at_utc: str,
    metrics: (item) => matchesSpec(item, FINAL_RESULT_REPORT_METRIC_FIELDS),
    source: (item) => matchesSpec(item, {
      id: nonEmptyStr,
      label: nonEmptyStr,
      campaign_id: nullable(str),
    }),
    result_key: nonEmptyStr,
  });

export function isFinalResultsReportResponse(
  value: unknown,
): value is FinalResultReportResponse {
  if (!matchesSpec(value, FINAL_RESULTS_REPORT_FIELDS)) return false;
  if (!isJsonObject(value) || !Array.isArray(value.items)) return false;
  return hasUniqueSourceAwareIdentities(value.items);
}

const FINAL_RESULTS_REPORT_FIELDS: FieldSpec = {
  items: arrayOf(finalResultReportItem),
  total: integer,
  counters: (item) => matchesSpec(item, { approved: integer, rejected: integer, total: integer }),
  groups: arrayOf(isFinalResultAssetCountResponse),
  limit: integer,
  offset: integer,
  source_coverage: arrayOf(isFinalResultSourceCoverageItem),
  // Optional: a response from an older API omits it.
  latest_schema: (value) => value === undefined || value === null || integer(value),
};

/** `result_key` must BE the row's own source-qualified identity, and no two
 * rows in one response may share one.
 *
 * Both halves are load-bearing on the client, which is why they are checked
 * here rather than trusted:
 *
 *   - the LIST keys its rows by `result_key` and builds each link from
 *     `source.id` + `candidate_id`. A key that disagrees with those fields
 *     means the row is claiming an identity it does not have, so the two
 *     sources that share a candidate id stop being two rows;
 *   - a REPEATED key is a response the backend cannot legitimately produce
 *     (`<source>:<candidate>` is unique per source) and React would silently
 *     drop one of the duplicates, hiding a completed result.
 *
 * A candidate id appearing twice with DIFFERENT source ids stays valid: that
 * is the collision this contract exists to keep visible. */
function hasUniqueSourceAwareIdentities(items: unknown[]): boolean {
  const seen = new Set<string>();
  for (const item of items) {
    if (!isJsonObject(item)) return false;
    const { candidate_id: candidateId, result_key: resultKey, source } = item;
    if (!isJsonObject(source)) return false;
    if (typeof candidateId !== "string" || typeof resultKey !== "string") return false;
    const sourceId = source.id;
    if (typeof sourceId !== "string" || resultKey !== `${sourceId}:${candidateId}`) return false;
    if (seen.has(resultKey)) return false;
    seen.add(resultKey);
  }
  return true;
}

const RESEARCH_BINDING_FIELDS: FieldSpec = {
  path: str,
  campaign_id: nullable(str),
  symbol: nullable(str),
  period: nullable(str),
  from_date: nullable(str),
  to_date: nullable(str),
  min_trades: nullable(num),
  staging_root: nullable(str),
};

export function isResearchBindingResponse(value: unknown): value is ResearchBindingResponse {
  return matchesSpec(value, RESEARCH_BINDING_FIELDS);
}

/** Lifts an element guard to a list guard for the list endpoints. An EMPTY
 * array stays valid — an empty result is a legitimate 200 and must keep
 * reaching the views' empty state, never an error banner. */
export function isArrayOf<T>(isElement: BodyGuard<T>): BodyGuard<T[]> {
  return (value: unknown): value is T[] =>
    Array.isArray(value) && value.every((item) => isElement(item));
}

const nullableFinite: FieldCheck = nullable(finiteNum);
const supportedInput: FieldCheck = (value) => matchesSpec(value, {
  name: nonEmptyStr, kind: nonEmptyStr, required: bool,
  minimum: nullableFinite, maximum: nullableFinite,
});
const libraryDependency: FieldCheck = (value) => matchesSpec(value, {
  path: nonEmptyStr, sha256: nonEmptyStr,
});
const libraryVersion: FieldCheck = (value) => matchesSpec(value, {
  version_id: nonEmptyStr, library_strategy_id: nonEmptyStr, description: str,
  created_at_utc: str, source_sha256: nonEmptyStr, manifest_sha256: nonEmptyStr,
  provenance_sha256: nullable(str),
  dependencies: (item) => matchesSpec(item, {
    kernel_version: nonEmptyStr, dependencies: arrayOf(libraryDependency),
  }),
  supported_inputs: arrayOf(supportedInput),
  checks: nullable(jsonObject), qualified: bool,
  eligible_for_compatibility_execution: bool,
  technical_qualification: nullable(jsonObject),
  subject_symbol: nullable(str), subject_timeframe: nullable(str),
});
const libraryPending: FieldCheck = (value) => matchesSpec(value, {
  pending_id: nonEmptyStr, library_strategy_id: nonEmptyStr, design_id: nonEmptyStr,
  campaign_id: nonEmptyStr, candidate_id: nonEmptyStr, provenance_sha256: nonEmptyStr,
  authored_source_sha256: nonEmptyStr, missing_metadata: stringArray, reason: nonEmptyStr,
  created_at_utc: str, resolved_version_id: nullable(str),
});

/** A canonical origin identity: exactly `64` lowercase hex characters.
 *
 * Checked as a PATTERN rather than a non-empty string because this value
 * SELECTS a source: a truncated or upper-cased key must not reach a request,
 * where the backend would have to guess which origin was meant. */
const originKey: FieldCheck = (value) =>
  typeof value === "string" && /^[0-9a-f]{64}$/.test(value);

/** `X | null`, where the FIELD ITSELF may also be absent.
 *
 * `matchesSpec` requires every declared field to be present, so a field a
 * legacy response legitimately omits cannot be declared there. Absence is not
 * a value and is never rewritten into a `null` that would claim a fact the
 * response never stated. */
const optionalNullable =
  (check: FieldCheck): FieldCheck =>
  (value) =>
    value === undefined || value === null || check(value);

const libraryRun: FieldCheck = (value) => matchesSpec(value, {
  campaign_id: nonEmptyStr, candidate_id: nullable(str), symbol: nullable(str), timeframe: nullable(str),
  final_verdict: nullable((item) => item === "approved" || item === "rejected" || item === "positive_inconclusive"),
  final_results_source: nullable(nonEmptyStr),
});

const libraryStrategyWithVersions = (versions: FieldCheck): FieldCheck => (value) =>
  matchesSpec(value, {
    library_strategy_id: nonEmptyStr, name: nullable(str), description: nullable(str),
    created_at_utc: nullable(str), versions: arrayOf(versions),
    pending_registrations: arrayOf(libraryPending),
  }) && isJsonObject(value) && optionalNullable(originKey)(value.origin_key)
    && optionalNullable((state) => state === "authored_draft" || state === "registered")(value.authorship)
    && optionalNullable(nonEmptyStr)(value.workspace_directory)
    && optionalNullable(arrayOf(libraryRun))(value.runs);

const libraryStrategy = libraryStrategyWithVersions(libraryVersion);
const catalogueVersionIdentity: FieldCheck = (value) => {
  const fields = { version_id: nonEmptyStr, library_strategy_id: nonEmptyStr,
    created_at_utc: str, manifest_sha256: nonEmptyStr, source_sha256: nonEmptyStr };
  return isJsonObject(value) && hasExactKeys(value, Object.keys(fields)) && matchesSpec(value, fields);
};
const catalogueSummaryEntry = libraryStrategyWithVersions(catalogueVersionIdentity);

const libraryEvidence: FieldCheck = (value) => matchesSpec(value, {
  evidence_id: nonEmptyStr, check_kind: nonEmptyStr, state: nonEmptyStr,
  observed_at_utc: str, recorded_at_utc: str, subject_source_sha256: nullable(str),
  subject_ex5_sha256: nullable(str), design_id: nonEmptyStr, campaign_id: nonEmptyStr,
  candidate_id: nonEmptyStr, context: jsonObject, detail: jsonObject,
});
const libraryEvaluationLink: FieldCheck = (value) => matchesSpec(value, {
  evaluation_link_id: nonEmptyStr, version_id: nonEmptyStr, manifest_sha256: nonEmptyStr,
  campaign_id: nullable(str), design_id: nullable(str), candidate_id: nullable(str),
  symbol: nullable(str), timeframe: nullable(str), effective_inputs: jsonObject,
  native_result_reference: nullable(str), created_at_utc: str,
});
const libraryPreviewCriterion: FieldCheck = (value) => matchesSpec(value, {
  name: nonEmptyStr, status: (item) => item === "compatible" || item === "incompatible" || item === "unknown",
  reason: nonEmptyStr, evidence: jsonObject,
});
const libraryPreviewWindow: FieldCheck = (value) => matchesSpec(value, {
  start_utc: str, end_utc: str,
});
const libraryPreviewRequested: FieldCheck = (value) => isJsonObject(value) &&
  hasExactKeys(value, [
    "direction", "expected_manifest_sha256", "library_strategy_id", "profile_id",
    "requested_capital", "requested_inputs", "symbol", "timeframe", "version_id",
    "evaluation_windows",
  ]) && matchesSpec(value, {
    version_id: nullable(str), library_strategy_id: nullable(str),
    expected_manifest_sha256: nullable(str), symbol: nullable(str), timeframe: nullable(str),
    direction: nullable(str), profile_id: nullable(integer), requested_capital: nullable(finiteNum),
    requested_inputs: nullable(jsonObject), evaluation_windows: nullable(arrayOf(libraryPreviewWindow)),
  });
const libraryPreview: FieldCheck = (value) => matchesSpec(value, {
  version_id: nullable(str), library_strategy_id: nullable(str), manifest_sha256: nullable(str),
  provenance_sha256: nullable(str), source_sha256: nullable(str),
  status: (item) => item === "compatible" || item === "incompatible" || item === "unknown",
  qualified: bool, executable: bool, blocked_reason: nullable(str), blockers: stringArray,
  criteria: arrayOf(libraryPreviewCriterion), technical_qualification: nullable(jsonObject),
  requested: libraryPreviewRequested,
});

function hasExactKeys(value: Record<string, unknown>, expected: string[]): boolean {
  const actualKeys = Object.keys(value).sort();
  const expectedKeys = [...expected].sort();
  return actualKeys.length === expectedKeys.length &&
    actualKeys.every((key, index) => key === expectedKeys[index]);
}

export function isStrategyLibraryStrategyResponse(value: unknown): value is StrategyLibraryStrategyResponse {
  return libraryStrategy(value);
}

/** One unavailable origin in the catalogue envelope. `origin_key` is a REQUIRED
 * key that may be `null`: the canonical envelope always names the failure,
 * either with an origin identity or with an explicit "no origin" value. */
const unavailableOrigin: FieldCheck = (value) =>
  matchesSpec(value, { origin_key: nullable(originKey), reason: nonEmptyStr });

/** The canonical `?include_sources=true` envelope.
 *
 * `partial` is validated as a BOOLEAN, not co-erced: a truthy string is a
 * contract violation, and accepting it would let the client decide for itself
 * whether a catalogue is complete. */
export function isStrategyLibraryCatalogueResponse(
  value: unknown,
): value is StrategyLibraryCatalogueResponse {
  return matchesSpec(value, {
    strategies: arrayOf(libraryStrategy),
    unavailable_origins: arrayOf(unavailableOrigin),
    partial: bool,
  });
}

export function isStrategyLibraryCatalogueSummary(value: unknown): value is StrategyLibraryCatalogueSummary {
  return matchesSpec(value, {
    strategies: arrayOf((item) => isJsonObject(item) && nullable(originKey)(item.origin_key)
      && catalogueSummaryEntry(item)),
    unavailable_origins: arrayOf(unavailableOrigin),
    partial: bool,
  });
}

/** The body of `GET /strategy-library?include_sources=true`, which is allowed
 * to be EITHER the canonical envelope or the legacy bare array.
 *
 * Keeping both arms in ONE guard is what stops a malformed envelope from being
 * mistaken for a legacy reply: an object that is not a valid envelope matches
 * NEITHER arm, so it is refused as an invalid body instead of being normalised
 * into a partial catalogue that claims a shape the server never sent. */
export function isStrategyLibraryCatalogueBody(
  value: unknown,
): value is StrategyLibraryStrategyResponse[] | StrategyLibraryCatalogueResponse {
  return isArrayOf(isStrategyLibraryStrategyResponse)(value) ||
    isStrategyLibraryCatalogueResponse(value);
}

const STRATEGY_LIBRARY_VERSION_DETAIL_FIELDS: FieldSpec = {
  strategy: libraryStrategy, version: libraryVersion,
  evidence: arrayOf(libraryEvidence), evaluation_links: arrayOf(libraryEvaluationLink),
};

export function hasStrategyLibraryEvaluationLinkIdentityMismatch(value: unknown): boolean {
  if (!matchesSpec(value, STRATEGY_LIBRARY_VERSION_DETAIL_FIELDS) || !isJsonObject(value) ||
    !isJsonObject(value.version) || !Array.isArray(value.evaluation_links)) return false;
  const version = value.version;
  return value.evaluation_links.some((link) => isJsonObject(link) &&
    (link.version_id !== version.version_id ||
      link.manifest_sha256 !== version.manifest_sha256));
}

export function isStrategyLibraryVersionDetailResponse(value: unknown): value is StrategyLibraryVersionDetailResponse {
  return matchesSpec(value, STRATEGY_LIBRARY_VERSION_DETAIL_FIELDS) &&
    !hasStrategyLibraryEvaluationLinkIdentityMismatch(value);
}

export function isStrategyLibraryReusePreviewResponse(value: unknown): value is StrategyLibraryReusePreviewResponse {
  if (!libraryPreview(value) || !isJsonObject(value) || !Array.isArray(value.criteria) || value.criteria.length === 0) return false;
  const criteria = value.criteria;
  const expectedStatus = criteria.some((criterion) => isJsonObject(criterion) && criterion.status === "incompatible")
    ? "incompatible"
    : criteria.some((criterion) => isJsonObject(criterion) && criterion.status === "unknown")
      ? "unknown"
      : "compatible";
  const executable = expectedStatus === "compatible" && value.qualified === true;
  const hasNoBlockers = Array.isArray(value.blockers) && value.blockers.length === 0;
  return value.status === expectedStatus && value.executable === executable &&
    (!executable || (hasNoBlockers && value.blocked_reason === null));
}
