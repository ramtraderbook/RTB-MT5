import { apiFetch, type ApiResult } from "./client";

export interface ReadinessResponse {
  candidate_state: string;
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
  kind: "drive" | "export";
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

export interface AuthoringGuidanceResponse {
  binding_matches: boolean;
  checklist: { label: string; complete: boolean }[];
  recipes: { id: string; summary: string }[];
  brief: string | null;
}

const object = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === "object" && !Array.isArray(value);
const PROCESS_CLASSES = new Set(["FOREIGN", "REGISTERED_OTHER", "UNREGISTERED"]);
const processRow = (value: unknown): boolean => object(value) &&
  typeof value.pid === "number" && typeof value.executable_path === "string" &&
  typeof value.command_line === "string" && typeof value.blocks_selected_terminal === "boolean" &&
  typeof value.guard_classification === "string" && PROCESS_CLASSES.has(value.guard_classification);
const readiness = (value: unknown): value is ReadinessResponse =>
  object(value) && typeof value.candidate_state === "string" &&
  typeof value.ready === "boolean" && Array.isArray(value.blockers) &&
  value.blockers.every((item) => typeof item === "string") &&
  (value.next_stage === null || typeof value.next_stage === "string") &&
  (value.powershell_command === null || typeof value.powershell_command === "string") &&
  Array.isArray(value.processes) && value.processes.every(processRow);
const JOB_KINDS = new Set(["drive", "export"]);
const JOB_STATES = new Set(["queued", "running", "succeeded", "refused", "failed", "lost"]);
const job = (value: unknown): value is OperatorJobResponse =>
  object(value) && typeof value.job_id === "string" && typeof value.kind === "string" &&
  JOB_KINDS.has(value.kind) && typeof value.state === "string" && JOB_STATES.has(value.state) &&
  (value.result_path === null || typeof value.result_path === "string" || value.result_path === undefined) &&
  (value.candidate_id === undefined || value.candidate_id === null || typeof value.candidate_id === "string") &&
  (value.campaign_id === undefined || value.campaign_id === null || typeof value.campaign_id === "string") &&
  (value.terminal_id === undefined || value.terminal_id === null || typeof value.terminal_id === "string") &&
  (value.idempotency_key === undefined || value.idempotency_key === null || typeof value.idempotency_key === "string");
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
