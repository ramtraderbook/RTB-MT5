import { apiFetch, type ApiResult } from "./client";

export type ExecutionMode = "AUTOMATIC" | "STAGED";
export type ResearchStage = "CLARIFICATION_REQUIRED" | "REQUEST_VALIDATED" | "READY_FOR_AUTHORING";
export type ResearchOutcome = "CLARIFICATION_REQUIRED" | "CHECKPOINT_COMMITTED";

export interface StrategyRequestInput {
  symbol: string;
  timeframe: string;
  directions: ("long" | "short")[];
  reference_capital: number;
  position_sizing: { mode: "fixed_lot"; fixed_lot: number } | { mode: "cash_risk"; cash_risk: number };
  execution: { evaluate_on: "closed_bar" | "tick"; max_positions: number };
  logic: string;
}

export interface ResearchRequestCreate {
  instruction: string;
  execution_mode: ExecutionMode;
  normalized_request: StrategyRequestInput;
  design?: Record<string, unknown>;
  assumptions: string[];
  ambiguities: string[];
  provider_metadata?: Record<string, unknown>;
  idempotency_key: string;
}

export interface ResearchRequestProjection {
  request_id: string; campaign_id: string; candidate_id: string | null; design_id: string | null;
  execution_mode: ExecutionMode; stage: ResearchStage; outcome: ResearchOutcome;
  assumptions: string[]; ambiguities: string[]; instruction_sha256: string;
  job_id: string; action: "CREATE" | "ADVANCE";
}

function isProjection(value: unknown): value is ResearchRequestProjection {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const v = value as Record<string, unknown>;
  return typeof v.request_id === "string" && typeof v.campaign_id === "string" &&
    (v.candidate_id === null || typeof v.candidate_id === "string") &&
    (v.design_id === null || typeof v.design_id === "string") &&
    (v.execution_mode === "AUTOMATIC" || v.execution_mode === "STAGED") &&
    ["CLARIFICATION_REQUIRED", "REQUEST_VALIDATED", "READY_FOR_AUTHORING"].includes(String(v.stage)) &&
    ["CLARIFICATION_REQUIRED", "CHECKPOINT_COMMITTED"].includes(String(v.outcome)) &&
    Array.isArray(v.assumptions) && v.assumptions.every((x) => typeof x === "string") &&
    Array.isArray(v.ambiguities) && v.ambiguities.every((x) => typeof x === "string") &&
    typeof v.instruction_sha256 === "string" && /^[0-9a-f]{64}$/.test(v.instruction_sha256) &&
    typeof v.job_id === "string" && (v.action === "CREATE" || v.action === "ADVANCE");
}

export function createResearchRequest(campaignId: string, request: ResearchRequestCreate): Promise<ApiResult<ResearchRequestProjection>> {
  return apiFetch(`/campaigns/${encodeURIComponent(campaignId)}/research-requests`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(request),
  }, isProjection);
}

export function getResearchRequest(requestId: string): Promise<ApiResult<ResearchRequestProjection>> {
  return apiFetch(`/research-requests/${encodeURIComponent(requestId)}`, undefined, isProjection);
}

export function advanceResearchRequest(requestId: string, idempotencyKey: string): Promise<ApiResult<ResearchRequestProjection>> {
  return apiFetch(`/research-requests/${encodeURIComponent(requestId)}/advance`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ idempotency_key: idempotencyKey }),
  }, isProjection);
}
