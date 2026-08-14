import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { usePackages, useReports } from "../api/hooks";
import { approvalReportFor, reportHref } from "../api/reports";
import { Loading } from "../components/Loading";
import { ErrorMessage } from "../components/ErrorMessage";
import { EmptyState } from "../components/EmptyState";
import type { ReportResponse } from "../api/types";
import { exportPackage, getOperatorJob, type OperatorJobResponse } from "../api/workflow";
import type { ApiResult } from "../api/client";

export function ApprovedPackagesPage() {
  const [exportJob, setExportJob] = useState<OperatorJobResponse | null>(null);
  const [actionError, setActionError] = useState<Exclude<ApiResult<unknown>, { kind: "ok" }> | null>(null);
  const [pollFailures, setPollFailures] = useState(0);
  const [pollRetry, setPollRetry] = useState(0);
  const state = usePackages();
  // DEGRADES, NEVER BLOCKS. The packages are what this page is for; an
  // unreachable reports listing must cost the links and nothing else.
  const reportsState = useReports();
  const reports: ReportResponse[] =
    !reportsState.loading && reportsState.kind === "ok" ? reportsState.data : [];
  useEffect(() => {
    if (!exportJob || !["queued", "running"].includes(exportJob.state)) return;
    if (pollFailures >= 3) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      const result = await getOperatorJob(exportJob.job_id, controller.signal);
      if (controller.signal.aborted) return;
      if (result.kind === "ok") {
        setExportJob(result.data);
        setActionError(null);
        setPollFailures(0);
      } else {
        setActionError(result);
        setPollFailures((count) => count + 1);
      }
    }, 1000);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [exportJob, pollFailures, pollRetry]);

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
            {" · "}
            <button onClick={async () => {
              setActionError(null);
              const result = await exportPackage(pkg.id);
              if (result.kind === "ok") {
                setExportJob(result.data);
                setPollFailures(0);
              } else setActionError(result);
            }}>Prepare folder for terminal</button>
          </li>
        );
      })}
      {exportJob && <div role="status">
        <p>Export job: {exportJob.state}</p>
        {exportJob.result_path && <p>Copyable bundle: {exportJob.result_path}.</p>}
        <p>RTB did not install or run the bundle in a terminal.</p>
        {exportJob.error && <p>{exportJob.error}</p>}
      </div>}
      {actionError && <ErrorMessage result={actionError} />}
      {exportJob && ["queued", "running"].includes(exportJob.state) && pollFailures >= 3 && <div>
        <p role="alert">Automatic status refresh paused after three failures.</p>
        <button onClick={() => {
          setActionError(null);
          setPollFailures(0);
          setPollRetry((value) => value + 1);
        }}>Retry status refresh</button>
      </div>}
    </ul>
  );
}
