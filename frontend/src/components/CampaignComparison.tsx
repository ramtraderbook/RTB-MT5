import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useReports } from "../api/hooks";
import { reportHref } from "../api/reports";
import type { CampaignComparisonResponse, ComparisonRow, MetricProjection } from "../api/types";
import { displayEnum, displayMetricLabel } from "./display";
import { MetricValue } from "./MetricValue";
import { OosEvidence, outcomeLabel } from "./OosEvidence";

const PAGE_SIZE = 25;

function rowIdentity(row: ComparisonRow): string {
  return [row.design_id, row.candidate_id].filter((value): value is string => value !== null).join(" ");
}

function reportCatalogueStatus(reports: ReturnType<typeof useReports>): string | null {
  if (reports.loading) return "Report catalogue loading.";
  switch (reports.kind) {
    case "ok":
      return reports.data.length === 0 ? "Report catalogue is empty." : null;
    case "notFound":
      return `Report catalogue unavailable: ${reports.detail}`;
    case "validationError":
      return `Report catalogue unavailable: validation error — ${reports.fieldErrors.map(
        ({ field, message }) => `${field}: ${message}`,
      ).join("; ")}`;
    case "backendError":
      return `Report catalogue unavailable: ${reports.message}`;
  }
}

function ReportCell({ row, reports }: { row: ComparisonRow; reports: ReturnType<typeof useReports> }) {
  if (reports.loading || reports.kind !== "ok" || reports.data.length === 0) return null;
  if (row.report_slugs.length === 0) return <>No report slugs were persisted.</>;

  const matches = reports.data.filter((report) => row.report_slugs.includes(report.slug));
  if (matches.length === 0) return <>No matching reports.</>;
  return matches.map((report) => {
    const title = report.title ?? report.stage ?? report.name;
    return <a key={`${report.slug}/${report.name}`} href={reportHref(report)} target="_blank" rel="noreferrer">
      {title} ({report.kind})
    </a>;
  });
}

function MetricCell({ metric }: { metric: MetricProjection | undefined }) {
  return <>
    {metric?.value === null || metric === undefined
      ? metric?.unavailable_reason ?? "Unavailable"
      : <MetricValue value={metric.value} unit={metric.unit} />}
    {metric && <small><br />Source: {metric.provenance}</small>}
  </>;
}

export function CampaignComparison({ comparison }: { comparison: CampaignComparisonResponse }) {
  const reports = useReports();
  const [identityQuery, setIdentityQuery] = useState("");
  const [outcome, setOutcome] = useState("");
  const [page, setPage] = useState(0);
  const rows = comparison.rows;
  const [previousRows, setPreviousRows] = useState(rows);
  if (previousRows !== rows) {
    setPreviousRows(rows);
    setPage(0);
  }
  const columns = rows[0]?.metrics ?? [];
  const outcomeOptions = useMemo(
    () => Array.from(new Set(rows.map((row) => row.outcome))),
    [rows],
  );
  const filteredRows = useMemo(() => {
    const query = identityQuery.trim().toLocaleLowerCase();
    return rows.filter((row) => (
      (query.length === 0 || rowIdentity(row).toLocaleLowerCase().includes(query))
      && (outcome.length === 0 || row.outcome === outcome)
    ));
  }, [identityQuery, outcome, rows]);
  const pageCount = Math.max(1, Math.ceil(filteredRows.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount - 1);
  const visibleRows = filteredRows.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE);
  const firstVisible = filteredRows.length === 0 ? 0 : currentPage * PAGE_SIZE + 1;
  const lastVisible = Math.min((currentPage + 1) * PAGE_SIZE, filteredRows.length);
  const catalogueStatus = reportCatalogueStatus(reports);

  if (rows.length === 0) return <p>No designs or candidates are persisted.</p>;

  function resetFilters(): void {
    setIdentityQuery("");
    setOutcome("");
    setPage(0);
  }

  return (
    <section className="campaign-comparison">
      <h3>Campaign comparison</h3>
      <p>Rows remain in persisted order. No ranking, score, sorting, or missing-value substitution is applied.</p>
      <div className="comparison-toolbar">
        <label>Candidate or design ID
          <input value={identityQuery} onChange={(event) => { setIdentityQuery(event.target.value); setPage(0); }} />
        </label>
        <label>Outcome
          <select value={outcome} onChange={(event) => { setOutcome(event.target.value); setPage(0); }}>
            <option value="">All outcomes</option>
            {outcomeOptions.map((option) => <option key={option} value={option}>{displayEnum(option)} outcome</option>)}
          </select>
        </label>
        <button type="button" onClick={resetFilters} disabled={identityQuery.length === 0 && outcome.length === 0}>Reset filters</button>
      </div>
      <p aria-live="polite">
        {filteredRows.length === rows.length
          ? `Showing ${firstVisible === lastVisible ? firstVisible : `${firstVisible}-${lastVisible}`} of ${rows.length} persisted rows.`
          : `Showing ${firstVisible === lastVisible ? firstVisible : `${firstVisible}-${lastVisible}`} of ${filteredRows.length} matching rows (${rows.length} persisted).`}
      </p>
      {filteredRows.length === 0 && <p>No persisted rows match these filters.</p>}
      <div className="comparison-table-wrap" role="region" tabIndex={0} aria-label="Campaign comparison results">
        <table className="comparison-table">
          <caption>Comparison values and their persisted provenance.</caption>
          <thead><tr><th>Design / candidate</th><th>Outcome</th><th className="campaign-reason">Reason</th>{columns.map((metric) => (
            <th key={metric.label}>{displayMetricLabel(metric)}</th>
          ))}<th scope="col" aria-labelledby="comparison-reports-heading"><span id="comparison-reports-heading" className="comparison-report-heading">Reports</span>{catalogueStatus && <small className="comparison-catalogue-status" role={reports.loading ? "status" : "alert"} aria-label="Report catalogue status">{catalogueStatus}</small>}</th></tr></thead>
          <tbody>
            {visibleRows.map((row, index) => (
              <tr key={`${row.design_id ?? "orphan"}-${row.candidate_id ?? currentPage * PAGE_SIZE + index}`}>
                <th>
                  {row.design_id ? <Link to={`/designs/${encodeURIComponent(row.design_id)}`}>{row.design_id}</Link> : "Design unavailable"}
                  {row.candidate_id ? <> · <Link to={`/candidates/${encodeURIComponent(row.candidate_id)}`}>{row.candidate_id}</Link></> : null}
                </th>
                <td>{row.oos_outcome?.positive_inconclusive ? outcomeLabel(row.outcome, row.oos_outcome) : displayEnum(row.outcome)}<OosEvidence positive={row.outcome === "CANDIDATE_POSITIVE_INCONCLUSIVE"} outcome={row.oos_outcome} advisory={row.oos_sample_advisory} /></td><td>{row.reason}</td>
                {columns.map((column) => <td key={column.label}><MetricCell metric={row.metrics.find((item) => item.label === column.label)} /></td>)}
                <td><ReportCell row={row} reports={reports} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="comparison-pagination">
        <button type="button" onClick={() => setPage((value) => Math.max(0, value - 1))} disabled={currentPage === 0}>Previous page</button>
        <span>Page {currentPage + 1} of {pageCount}</span>
        <button type="button" onClick={() => setPage((value) => Math.min(pageCount - 1, value + 1))} disabled={currentPage >= pageCount - 1}>Next page</button>
      </div>
    </section>
  );
}
