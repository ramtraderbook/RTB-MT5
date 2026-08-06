import { Link } from "react-router-dom";
import { usePackages, useReports } from "../api/hooks";
import { approvalReportFor, reportHref } from "../api/reports";
import { Loading } from "../components/Loading";
import { ErrorMessage } from "../components/ErrorMessage";
import { EmptyState } from "../components/EmptyState";
import type { ReportResponse } from "../api/types";

export function ApprovedPackagesPage() {
  const state = usePackages();
  // DEGRADES, NEVER BLOCKS. The packages are what this page is for; an
  // unreachable reports listing must cost the links and nothing else.
  const reportsState = useReports();
  const reports: ReportResponse[] =
    !reportsState.loading && reportsState.kind === "ok" ? reportsState.data : [];

  if (state.loading) return <Loading />;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;
  if (state.data.length === 0) return <EmptyState />;

  return (
    <ul>
      {state.data.map((pkg) => {
        const approval = approvalReportFor(pkg, reports);
        return (
          <li key={pkg.id}>
            <Link to={`/packages/${pkg.id}/audits`}>
              Package #{pkg.id} (candidate {pkg.candidate_id})
            </Link>
            {approval ? (
              <>
                {" · "}
                {/* Opened, not routed: a report is a self-contained page
                    the backend serves, not a view in this app. */}
                <a href={reportHref(approval)} target="_blank" rel="noreferrer">
                  Approval report
                </a>
              </>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}
