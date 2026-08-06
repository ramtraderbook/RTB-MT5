import { apiFetch, apiHref, type ApiResult } from "./client";
import { isArrayOf, isReportResponse } from "./guards";
import type { ApprovedPackageResponse, ReportResponse } from "./types";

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

/** The package's candidate id AS TEXT, dug out of its manifest.
 *
 * `ApprovedPackageResponse.candidate_id` is the NUMERIC row id, while a
 * report directory is named after the candidate's TEXT business id --
 * and `GET /candidates/{id}` takes the text one too, so the number
 * cannot be resolved through the API either. The manifest is the only
 * place both live together (`manifest.candidate.candidate_id`).
 *
 * DEFENSIVE, because `manifest` is `dict[str, Any]` on the backend and
 * `jsonObject` here -- deliberately untyped, since it is owned by
 * `rtb.campaign` and retyping it in this shell would duplicate an
 * ownership that already drifted once. Anything unexpected returns
 * `null` and the caller simply draws no link, which is the honest
 * outcome: a wrong link into another candidate's evidence is far worse
 * than an absent one.
 */
export function candidateIdFromManifest(pkg: ApprovedPackageResponse): string | null {
  const candidate: unknown = (pkg.manifest as Record<string, unknown>)?.candidate;
  if (typeof candidate !== "object" || candidate === null) return null;
  const id: unknown = (candidate as Record<string, unknown>).candidate_id;
  return typeof id === "string" && id.length > 0 ? id : null;
}

/** The approval summary for one package, if one was generated.
 *
 * `approved-for-demo` is the TERMINAL stage -- the summary the driver
 * writes when a candidate reaches `APPROVED_FOR_DEMO`, and the last
 * artefact before an operator moves a strategy to a demo account.
 *
 * MATCHED ON THE FULL STAGE AND ON `kind`, never on `stage_base`. A first
 * version used the base, which is the reserved-name PREFIX: `--stage` is
 * free text, so a hand-driven `approved-for-demo-v2` splits to the base
 * `approved-for-demo` and would have been labelled "Approval report" --
 * the exact misrepresentation this function exists to prevent. `kind` is
 * the field the backend computes for that question, on the FULL stage,
 * and it answers `exploratory` for that variant while the genuine
 * emission answers `pipeline`. Both conditions, because either alone is
 * a weaker statement than "the driver wrote this after a gate".
 */
export function approvalReportFor(
  pkg: ApprovedPackageResponse,
  reports: ReportResponse[],
): ReportResponse | null {
  const candidateId = candidateIdFromManifest(pkg);
  if (candidateId === null) return null;
  return (
    reports.find(
      (report) =>
        report.slug === candidateId &&
        report.stage === "approved-for-demo" &&
        report.kind === "pipeline",
    ) ?? null
  );
}
