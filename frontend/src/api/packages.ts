import { apiFetch, type ApiResult } from "./client";
import type { ApprovedPackageResponse, AuditResultResponse } from "./types";

export function getPackages(): Promise<ApiResult<ApprovedPackageResponse[]>> {
  return apiFetch<ApprovedPackageResponse[]>("/approved-packages");
}

export function getPackageAudits(approvedPackageId: number): Promise<ApiResult<AuditResultResponse[]>> {
  return apiFetch<AuditResultResponse[]>(`/approved-packages/${approvedPackageId}/audits`);
}
