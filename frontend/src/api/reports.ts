import { apiFetch, apiHref, type ApiResult } from "./client";
import { isArrayOf, isReportResponse } from "./guards";
import type { ReportResponse } from "./types";

/** Every generated report the backend can see, newest first per group.
 *
 * There is no per-candidate route: `GET /reports` scans the whole tree
 * and the caller filters.
 *
 * The backend deliberately runs TWO scans -- `rtb.api` may not import
 * `rtb.reporting`, so the route reimplements the directory walk rather
 * than reusing `scan_reports()`. What the two SHARE is the filename and
 * sidecar contract in the `rtb.reports_root` leaf, and that is the part
 * this project already paid for once. An earlier draft of this comment
 * claimed one scan answered both, which is the opposite of what the
 * route's own docstring says. */
export function getReports(): Promise<ApiResult<ReportResponse[]>> {
  return apiFetch<ReportResponse[]>("/reports", undefined, isArrayOf(isReportResponse));
}

/** Where a listed report is OPENED, as opposed to fetched.
 *
 * `ReportResponse.url` is composed by the backend against its own route
 * space (`/reports/<slug>/<name>`), so reaching it from the browser needs
 * the same prefix every `apiFetch` call gets. Routed through `apiHref`
 * rather than concatenated here, so the prefix has one definition. */
export function reportHref(report: ReportResponse): string {
  return apiHref(report.url);
}
