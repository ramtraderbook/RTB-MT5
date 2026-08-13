import { Link } from "react-router-dom";
import { useReports } from "../api/hooks";
import { reportHref } from "../api/reports";
import type { CampaignComparisonResponse } from "../api/types";
import { displayEnum, displayMetricLabel } from "./display";

export function CampaignComparison({ comparison }: { comparison: CampaignComparisonResponse }) {
  const reports = useReports();
  if (comparison.rows.length === 0) return <p>No designs or candidates are persisted.</p>;
  const columns = comparison.rows[0].metrics.map((metric) => metric.label);
  const metricsByColumn = new Map(columns.map((column) => {
    const candidates = comparison.rows.flatMap((row) => (
      row.metrics.filter((metric) => metric.label === column)
    ));
    const measured = candidates.find((metric) => metric.value !== null && metric.provenance.length > 0);
    return [column, measured ?? candidates[0]];
  }));
  return (
    <section>
      <h3>Campaign comparison</h3>
      <p>Rows remain in persisted order. No ranking, score, sorting, or missing-value substitution is applied.</p>
      <table>
        <thead><tr><th>Design / candidate</th><th>Outcome</th><th>Reason</th>{columns.map((column) => {
          const metric = metricsByColumn.get(column);
          return <th key={column}>{metric ? displayMetricLabel(metric) : column}</th>;
        })}<th>Reports</th></tr></thead>
        <tbody>
          {comparison.rows.map((row, index) => (
            <tr key={`${row.design_id ?? "orphan"}-${row.candidate_id ?? index}`}>
              <th>
                {row.design_id ? <Link to={`/designs/${encodeURIComponent(row.design_id)}`}>{row.design_id}</Link> : "Design unavailable"}
                {row.candidate_id ? <> · <Link to={`/candidates/${encodeURIComponent(row.candidate_id)}`}>{row.candidate_id}</Link></> : null}
              </th>
              <td>{displayEnum(row.outcome)}</td><td>{row.reason}</td>
              {columns.map((column) => {
                const metric = row.metrics.find((item) => item.label === column);
                return (
                  <td key={column}>
                    {metric?.value === null || metric === undefined ? metric?.unavailable_reason ?? "Unavailable" : `${String(metric.value)}${metric.unit ? ` ${metric.unit}` : ""}`}
                    {metric && <small><br />Source: {metric.provenance}</small>}
                  </td>
                );
              })}
              <td>
                {!reports.loading && reports.kind === "ok"
                  ? reports.data.filter((report) => row.report_slugs.includes(report.slug)).map((report) => (
                    <a key={`${report.slug}/${report.name}`} href={reportHref(report)} target="_blank" rel="noreferrer">{report.stage ?? report.name} </a>
                  ))
                  : "Unavailable"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
