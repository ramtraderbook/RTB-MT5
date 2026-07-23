import { apiFetch, type ApiResult } from "./client";
import { isApprovedPackageResponse, isArrayOf, isAuditResultResponse } from "./guards";
import type { ApprovedPackageResponse, AuditResultResponse } from "./types";

export function getPackages(): Promise<ApiResult<ApprovedPackageResponse[]>> {
  return apiFetch<ApprovedPackageResponse[]>(
    "/approved-packages",
    undefined,
    isArrayOf(isApprovedPackageResponse),
  );
}

export function getPackageAudits(approvedPackageId: number): Promise<ApiResult<AuditResultResponse[]>> {
  return apiFetch<AuditResultResponse[]>(
    `/approved-packages/${approvedPackageId}/audits`,
    undefined,
    isArrayOf(isAuditResultResponse),
  );
}
