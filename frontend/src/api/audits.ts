import { apiFetch, isJsonObject, isJsonObjectArray, type ApiResult } from "./client";
import type { AuditResultResponse, AuditRunRequest } from "./types";

export function getAuditResults(): Promise<ApiResult<AuditResultResponse[]>> {
  return apiFetch<AuditResultResponse[]>("/audit-results", undefined, isJsonObjectArray);
}

/** Invokes `POST /audits/run` directly — the form only calls this
 * already-validated endpoint, never duplicates or bypasses its
 * server-side window/mode validation (spec `frontend-shell`, "Audit-
 * trigger form invokes the validated endpoint only"). */
export function runAudit(request: AuditRunRequest): Promise<ApiResult<AuditResultResponse>> {
  return apiFetch<AuditResultResponse>(
    "/audits/run",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    },
    isJsonObject,
  );
}
