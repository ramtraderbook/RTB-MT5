import { apiFetch, type ApiResult } from "./client";
import { isDivergenceDecisionResponse, isScreeningDecisionResponse } from "./guards";
import type { DivergenceDecisionRequest, DivergenceDecisionResponse, ScreeningDecisionRequest, ScreeningDecisionResponse } from "./types";

interface EvaluationWindow {
  start_utc: string;
  end_exclusive_utc: string;
}

interface CoverageWindow extends EvaluationWindow {
  tradable_minutes: number;
  covered_minutes: number;
  missing_ranges: EvaluationWindow[];
}

type PrerequisiteStatus = "ready" | "missing" | "unknown";

interface UnattendedPrerequisitesPreview {
  status: PrerequisiteStatus;
  oos_spend_authorization: { status: PrerequisiteStatus; reason: string | null };
  required_operator_decisions: { status: PrerequisiteStatus; reason: string | null };
  execution_fidelity: {
    status: PrerequisiteStatus;
    reason: string | null;
    campaign_policy: { status: PrerequisiteStatus; name: string | null };
    selected_profile: { status: PrerequisiteStatus; name: string | null };
  };
}

export interface ReadinessResponse {
  candidate_state: string;
  preview?: {
    complexity: { observed: number; limit: number | null; status: "below" | "equal" | "above" | "unknown" };
    tick_coverage: { status: "covered" | "missing" | "unknown"; windows: CoverageWindow[]; reason: string | null };
    requested: { status: "known" | "unknown"; terminal_id: string | null; profile: string | null; symbol: string | null; period: string | null; windows: EvaluationWindow[] };
    predeclared: {
      immutable_robustness_config_pin: boolean;
      real_tick_admission_policy: string | null;
      screening_opt_in: boolean;
      unattended?: UnattendedPrerequisitesPreview;
    };
  };
  next_stage: string | null;
  binding_matches: boolean;
  ready: boolean;
  blockers: string[];
  powershell_command: string | null;
  processes: {
    pid: number;
    executable_path: string;
    command_line: string;
    blocks_selected_terminal: boolean;
    registered_terminal_id: string | null;
    guard_classification: "FOREIGN" | "REGISTERED_OTHER" | "UNREGISTERED";
  }[];
}

export interface OperatorJobResponse {
  job_id: string;
  kind: "drive" | "export" | "staged_execution";
  state: "queued" | "running" | "succeeded" | "refused" | "failed" | "lost";
  stdout: string | null;
  stderr: string | null;
  error: string | null;
  bundle_root?: string;
  result_path: string | null;
  candidate_id?: string | null;
  campaign_id?: string | null;
  terminal_id?: string | null;
  pid?: number | null;
  exit_code?: number | null;
  action?: string;
  request_id?: string | null;
  idempotency_key?: string | null;
}

export type OperatorJobState = OperatorJobResponse["state"];

export function decideTickDivergence(
  candidateId: string,
  incidentId: number,
  request: DivergenceDecisionRequest,
  operatorToken: string,
): Promise<ApiResult<DivergenceDecisionResponse>> {
  return apiFetch(
    `/candidates/${encodeURIComponent(candidateId)}/tick-divergences/${incidentId}/decision`,
    { method: "POST", headers: {
      "Content-Type": "application/json", "Authorization": `Bearer ${operatorToken}`,
    }, body: JSON.stringify(request) },
    isDivergenceDecisionResponse,
  );
}

export function decideScreening(
  candidateId: string,
  request: ScreeningDecisionRequest,
  operatorToken: string,
): Promise<ApiResult<ScreeningDecisionResponse>> {
  return apiFetch(
    `/candidates/${encodeURIComponent(candidateId)}/screening/decision`,
    { method: "POST", headers: {
      "Content-Type": "application/json", "Authorization": `Bearer ${operatorToken}`,
    }, body: JSON.stringify(request) },
    isScreeningDecisionResponse,
  );
}

export type OperatorJobKind = "drive" | "export" | "staged_execution";
export type OperatorJobResearchOutcome = "oos_passed" | "oos_failed" | "oos_positive_inconclusive" | "insufficient_evidence" | "unknown";

export interface OperatorJobOutcomeFields {
  execution_outcome: "active" | "completed" | "failed" | "lost" | "unknown";
  research_outcome: OperatorJobResearchOutcome;
  research_stage: string | null;
  research_reason: string;
  evaluation_identity: { kind: "oos_result"; id: number } | null;
  family_fingerprint: string | null;
  diagnostic_category: "none" | "present";
}

export interface OperatorJobListItem extends Partial<OperatorJobOutcomeFields> {
  job_id: string;
  kind: OperatorJobKind;
  state: OperatorJobResponse["state"];
  campaign_public_id: string | null;
  candidate_public_id: string | null;
  created_at_utc: string;
  finished_at_utc: string | null;
  exit_code: number | null;
  phase: string | null;
  completed_units: number | null;
  total_units: number | null;
  unit: string | null;
  recorded_at_utc: string | null;
}

export interface OperatorJobOutcomeSummary {
  execution_jobs_total: number;
  execution_state_counts: Record<string, number>;
  execution_outcome_counts: Record<string, number>;
  verified_evaluations_total: number;
  oos_passed: number;
  oos_failed: number;
  oos_positive_inconclusive?: number;
  unknown_jobs: number;
  oos_pass_percent: number | null;
  oos_failed_percent: number | null;
  distinct_candidates: number;
  distinct_families: number;
  unknown_family_jobs: number;
  execution_unit: "operator_job";
  evaluation_unit: "database_local_oos_evaluation";
  family_unit: "advisory_structural_family_fingerprint";
  database_local: true;
  family_is_economic_independence: false;
}

export interface OperatorJobListResponse {
  items: OperatorJobListItem[];
  next_cursor: string | null;
  summary?: OperatorJobOutcomeSummary;
}

export interface OperatorJobListOptions {
  kind?: OperatorJobKind;
  research?: OperatorJobResearchOutcome;
  created_from_utc?: string;
  created_to_utc?: string;
  cursor?: string;
}

export interface AuthoringGuidanceResponse {
  binding_matches: boolean;
  checklist: { label: string; complete: boolean }[];
  recipes: { id: string; summary: string }[];
  brief: string | null;
}

const object = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === "object" && !Array.isArray(value);
const PROCESS_CLASSES = new Set(["FOREIGN", "REGISTERED_OTHER", "UNREGISTERED"]);
const COMPLEXITY_STATUSES = new Set(["below", "equal", "above", "unknown"]);
const COVERAGE_STATUSES = new Set(["covered", "missing", "unknown"]);
const REQUESTED_STATUSES = new Set(["known", "unknown"]);
const PREREQUISITE_STATUSES = new Set(["ready", "missing", "unknown"]);
const nullableString = (value: unknown): boolean => value === null || typeof value === "string";
const evaluationWindow = (value: unknown): value is EvaluationWindow & Record<string, unknown> => object(value) &&
  typeof value.start_utc === "string" && typeof value.end_exclusive_utc === "string";
const coverageWindow = (value: unknown): boolean => evaluationWindow(value) &&
  typeof value.tradable_minutes === "number" && typeof value.covered_minutes === "number" &&
  Array.isArray(value.missing_ranges) && value.missing_ranges.every(evaluationWindow);
const prerequisite = (value: unknown): boolean => object(value) &&
  typeof value.status === "string" && PREREQUISITE_STATUSES.has(value.status) &&
  nullableString(value.reason);
const fidelitySource = (value: unknown): boolean => object(value) &&
  typeof value.status === "string" && PREREQUISITE_STATUSES.has(value.status) &&
  nullableString(value.name);
const unattended = (value: unknown): boolean => object(value) &&
  typeof value.status === "string" && PREREQUISITE_STATUSES.has(value.status) &&
  prerequisite(value.oos_spend_authorization) && prerequisite(value.required_operator_decisions) &&
  object(value.execution_fidelity) && typeof value.execution_fidelity.status === "string" &&
  PREREQUISITE_STATUSES.has(value.execution_fidelity.status) &&
  nullableString(value.execution_fidelity.reason) && fidelitySource(value.execution_fidelity.campaign_policy) &&
  fidelitySource(value.execution_fidelity.selected_profile);
const readinessPreview = (value: unknown): boolean => object(value) &&
  object(value.complexity) && typeof value.complexity.observed === "number" &&
  (value.complexity.limit === null || typeof value.complexity.limit === "number") &&
  typeof value.complexity.status === "string" && COMPLEXITY_STATUSES.has(value.complexity.status) &&
  object(value.tick_coverage) && typeof value.tick_coverage.status === "string" &&
  COVERAGE_STATUSES.has(value.tick_coverage.status) && nullableString(value.tick_coverage.reason) &&
  Array.isArray(value.tick_coverage.windows) && value.tick_coverage.windows.every(coverageWindow) &&
  object(value.requested) && typeof value.requested.status === "string" &&
  REQUESTED_STATUSES.has(value.requested.status) && nullableString(value.requested.terminal_id) &&
  nullableString(value.requested.profile) && nullableString(value.requested.symbol) &&
  nullableString(value.requested.period) && Array.isArray(value.requested.windows) &&
  value.requested.windows.every(evaluationWindow) && object(value.predeclared) &&
  typeof value.predeclared.immutable_robustness_config_pin === "boolean" &&
  nullableString(value.predeclared.real_tick_admission_policy) &&
  typeof value.predeclared.screening_opt_in === "boolean" &&
  (value.predeclared.unattended === undefined || unattended(value.predeclared.unattended));
const processRow = (value: unknown): boolean => object(value) &&
  typeof value.pid === "number" && typeof value.executable_path === "string" &&
  typeof value.command_line === "string" && typeof value.blocks_selected_terminal === "boolean" &&
  nullableString(value.registered_terminal_id) && typeof value.guard_classification === "string" &&
  PROCESS_CLASSES.has(value.guard_classification);
const readiness = (value: unknown): value is ReadinessResponse =>
  object(value) && typeof value.candidate_state === "string" &&
  typeof value.ready === "boolean" && Array.isArray(value.blockers) &&
  value.blockers.every((item) => typeof item === "string") &&
  (value.next_stage === null || typeof value.next_stage === "string") &&
  (value.powershell_command === null || typeof value.powershell_command === "string") &&
  Array.isArray(value.processes) && value.processes.every(processRow) &&
  (value.preview === undefined || readinessPreview(value.preview));
const JOB_KINDS = new Set(["drive", "export", "staged_execution"]);
const JOB_STATES = new Set(["queued", "running", "succeeded", "refused", "failed", "lost"]);
const EXECUTION_OUTCOMES = new Set(["active", "completed", "failed", "lost", "unknown"]);
const RESEARCH_OUTCOMES = new Set(["oos_passed", "oos_failed", "oos_positive_inconclusive", "insufficient_evidence", "unknown"]);
const DIAGNOSTIC_CATEGORIES = new Set(["none", "present"]);
const isNonNegativeInteger = (value: unknown): boolean =>
  typeof value === "number" && Number.isInteger(value) && value >= 0;
const isPositiveInteger = (value: unknown): boolean =>
  typeof value === "number" && Number.isInteger(value) && value > 0;
const isPercentage = (value: unknown): boolean =>
  typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 100;
const operatorJobOutcomeValidators: { [Key in keyof OperatorJobOutcomeFields]: (value: unknown) => boolean } = {
  execution_outcome: (value) => typeof value === "string" && EXECUTION_OUTCOMES.has(value),
  research_outcome: (value) => typeof value === "string" && RESEARCH_OUTCOMES.has(value),
  research_stage: nullableString,
  research_reason: (value) => typeof value === "string",
  evaluation_identity: (value) => value === null || object(value) && value.kind === "oos_result" && isPositiveInteger(value.id),
  family_fingerprint: nullableString,
  diagnostic_category: (value) => typeof value === "string" && DIAGNOSTIC_CATEGORIES.has(value),
};
const hasValidOperatorJobOutcomeFields = (value: Record<string, unknown>): boolean => {
  const keys = Object.keys(operatorJobOutcomeValidators) as (keyof OperatorJobOutcomeFields)[];
  const present = keys.filter((key) => key in value);
  return present.length === 0 || present.length === keys.length && keys.every((key) => operatorJobOutcomeValidators[key](value[key]));
};
const job = (value: unknown): value is OperatorJobResponse =>
  object(value) && typeof value.job_id === "string" && typeof value.kind === "string" &&
  JOB_KINDS.has(value.kind) && typeof value.state === "string" && JOB_STATES.has(value.state) &&
  (value.result_path === null || typeof value.result_path === "string" || value.result_path === undefined) &&
  (value.candidate_id === undefined || value.candidate_id === null || typeof value.candidate_id === "string") &&
  (value.campaign_id === undefined || value.campaign_id === null || typeof value.campaign_id === "string") &&
  (value.terminal_id === undefined || value.terminal_id === null || typeof value.terminal_id === "string") &&
  (value.idempotency_key === undefined || value.idempotency_key === null || typeof value.idempotency_key === "string");
const listedJob = (value: unknown): value is OperatorJobListItem => object(value) &&
  typeof value.job_id === "string" && typeof value.kind === "string" && JOB_KINDS.has(value.kind) &&
  typeof value.state === "string" && JOB_STATES.has(value.state) && nullableString(value.candidate_public_id) &&
  typeof value.created_at_utc === "string" && nullableString(value.campaign_public_id) &&
  nullableString(value.finished_at_utc) && (value.exit_code === null || typeof value.exit_code === "number") &&
  nullableString(value.phase) && (value.completed_units === null || isNonNegativeInteger(value.completed_units)) &&
  (value.total_units === null || isNonNegativeInteger(value.total_units)) && nullableString(value.unit) &&
  nullableString(value.recorded_at_utc) && hasValidOperatorJobOutcomeFields(value);
const countMap = (value: unknown): boolean => object(value) && Object.values(value).every(isNonNegativeInteger);
const summary = (value: unknown): value is OperatorJobOutcomeSummary => object(value) &&
  [value.execution_jobs_total, value.verified_evaluations_total, value.oos_passed, value.oos_failed,
    value.unknown_jobs, value.distinct_candidates, value.distinct_families, value.unknown_family_jobs]
    .every(isNonNegativeInteger) && countMap(value.execution_state_counts) && countMap(value.execution_outcome_counts) &&
  (value.oos_pass_percent === null || isPercentage(value.oos_pass_percent)) &&
  (value.oos_failed_percent === null || isPercentage(value.oos_failed_percent)) &&
  value.execution_unit === "operator_job" && value.evaluation_unit === "database_local_oos_evaluation" &&
  value.family_unit === "advisory_structural_family_fingerprint" && value.database_local === true &&
  value.family_is_economic_independence === false;
const jobList = (value: unknown): value is OperatorJobListResponse => object(value) &&
  Array.isArray(value.items) && value.items.every(listedJob) && nullableString(value.next_cursor) &&
  (value.summary === undefined || summary(value.summary));
const guidance = (value: unknown): value is AuthoringGuidanceResponse =>
  object(value) && typeof value.binding_matches === "boolean" && Array.isArray(value.checklist);

export function getReadiness(
  candidateId: string, terminal: string, profile: string, signal?: AbortSignal,
) {
  const query = new URLSearchParams({ terminal_id: terminal, profile });
  return apiFetch(
    `/candidates/${encodeURIComponent(candidateId)}/readiness?${query}`,
    signal ? { signal } : undefined,
    readiness,
  );
}

export function driveCandidate(
  candidateId: string, terminal: string, profile: string, confirmed: boolean, idempotencyKey?: string,
): Promise<ApiResult<OperatorJobResponse>> {
  return apiFetch(
    `/candidates/${encodeURIComponent(candidateId)}/drive`,
    { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ terminal_id: terminal, profile, oos_spend_confirmed: confirmed,
        ...(idempotencyKey ? { idempotency_key: idempotencyKey } : {}) }) },
    job,
  );
}

export function getOperatorJob(jobId: string, signal?: AbortSignal) {
  return apiFetch(
    `/operator-jobs/${encodeURIComponent(jobId)}`,
    signal ? { signal } : undefined,
    job,
  );
}

export function listOperatorJobs(
  candidate?: string,
  state?: OperatorJobState,
  signal?: AbortSignal,
  limit = 50,
  options: OperatorJobListOptions = {},
) {
  const query = new URLSearchParams({ limit: String(limit) });
  if (candidate) query.set("candidate", candidate);
  if (state) query.set("state", state);
  if (options.kind) query.set("kind", options.kind);
  if (options.research) query.set("research", options.research);
  if (options.created_from_utc) query.set("created_from", options.created_from_utc);
  if (options.created_to_utc) query.set("created_to", options.created_to_utc);
  if (options.cursor) query.set("cursor", options.cursor);
  return apiFetch(
    `/operator-jobs?${query}`,
    signal ? { signal } : undefined,
    jobList,
  );
}

export function bindCampaign(campaignId: string) {
  return apiFetch<Record<string, unknown>>(
    `/campaigns/${encodeURIComponent(campaignId)}/bind`, { method: "POST" }, object,
  );
}

export function getAuthoringGuidance(campaignId: string, recipe?: string) {
  const query = recipe ? `?recipe=${encodeURIComponent(recipe)}` : "";
  return apiFetch(
    `/campaigns/${encodeURIComponent(campaignId)}/authoring-guidance${query}`,
    undefined,
    guidance,
  );
}

export function exportPackage(packageId: number, idempotencyKey?: string) {
  return apiFetch(
    `/approved-packages/${packageId}/export`, { method: "POST",
      ...(idempotencyKey ? { headers: { "Idempotency-Key": idempotencyKey } } : {}) }, job,
  );
}
