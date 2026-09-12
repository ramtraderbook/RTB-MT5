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

export interface OperatorJobListItem {
  job_id: string;
  kind: "drive" | "export" | "staged_execution";
  state: OperatorJobResponse["state"];
  campaign_public_id: string | null;
  candidate_public_id: string;
  created_at_utc: string;
  finished_at_utc: string | null;
  exit_code: number | null;
  phase: string | null;
  completed_units: number | null;
  total_units: number | null;
  unit: string | null;
  recorded_at_utc: string | null;
}

export interface OperatorJobListResponse {
  items: OperatorJobListItem[];
  next_cursor: string | null;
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
const job = (value: unknown): value is OperatorJobResponse =>
  object(value) && typeof value.job_id === "string" && typeof value.kind === "string" &&
  JOB_KINDS.has(value.kind) && typeof value.state === "string" && JOB_STATES.has(value.state) &&
  (value.result_path === null || typeof value.result_path === "string" || value.result_path === undefined) &&
  (value.candidate_id === undefined || value.candidate_id === null || typeof value.candidate_id === "string") &&
  (value.campaign_id === undefined || value.campaign_id === null || typeof value.campaign_id === "string") &&
  (value.terminal_id === undefined || value.terminal_id === null || typeof value.terminal_id === "string") &&
  (value.idempotency_key === undefined || value.idempotency_key === null || typeof value.idempotency_key === "string");
const listedJob = (value: unknown): value is OperatorJobListItem => object(value) &&
  typeof value.job_id === "string" && typeof value.kind === "string" &&
  JOB_KINDS.has(value.kind) &&
  typeof value.state === "string" && JOB_STATES.has(value.state) &&
  typeof value.candidate_public_id === "string" && typeof value.created_at_utc === "string" &&
  (value.campaign_public_id === null || typeof value.campaign_public_id === "string") &&
  (value.finished_at_utc === null || typeof value.finished_at_utc === "string") &&
  (value.exit_code === null || typeof value.exit_code === "number") &&
  (value.phase === null || typeof value.phase === "string") &&
  (value.completed_units === null || typeof value.completed_units === "number") &&
  (value.total_units === null || typeof value.total_units === "number") &&
  (value.unit === null || typeof value.unit === "string") &&
  (value.recorded_at_utc === null || typeof value.recorded_at_utc === "string");
const jobList = (value: unknown): value is OperatorJobListResponse => object(value) &&
  Array.isArray(value.items) && value.items.every(listedJob) &&
  (value.next_cursor === null || typeof value.next_cursor === "string");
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
  candidate?: string, state?: OperatorJobState, signal?: AbortSignal, limit = 50,
) {
  const query = new URLSearchParams({ limit: String(limit) });
  if (candidate) query.set("candidate", candidate);
  if (state) query.set("state", state);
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
