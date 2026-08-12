import { Link, useParams } from "react-router-dom";
import { useDesignDossier, useReports } from "../api/hooks";
import { reportHref } from "../api/reports";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";

export function DesignDetailPage() {
  const { designId } = useParams<{ designId: string }>();
  const state = useDesignDossier(designId ?? "");
  const reports = useReports();
  if (state.loading) return <Loading />;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;
  const dossier = state.data;
  const exact = new Set(dossier.report_slugs);
  const matchingReports = !reports.loading && reports.kind === "ok"
    ? reports.data.filter((report) => exact.has(report.slug))
    : [];
  return (
    <article>
      <h2>{dossier.design.design_id}</h2>
      <p><strong>Outcome:</strong> {dossier.outcome}</p>
      <p><strong>Reason:</strong> {dossier.outcome_reason}</p>
      <p>Campaign: <Link to={`/campaigns/${encodeURIComponent(dossier.design.campaign_id)}`}>{dossier.design.campaign_id}</Link></p>
      {dossier.candidate_id ? <p>Candidate: <Link to={`/candidates/${encodeURIComponent(dossier.candidate_id)}`}>{dossier.candidate_id}</Link></p> : <p>No candidate was minted.</p>}
      <h3>Pre-candidate lifecycle</h3>
      {dossier.timeline.map((stage) => <section key={stage.key}><h4>{stage.label}: {stage.status}</h4><p>{stage.reason}</p></section>)}
      <h3>Reports</h3>
      {reports.loading ? <Loading /> : reports.kind !== "ok" ? <ErrorMessage result={reports} /> : matchingReports.length === 0 ? <p>No reports match this exact design identifier.</p> : (
        <ul>{matchingReports.map((report) => (
          <li key={report.name}><a href={reportHref(report)} target="_blank" rel="noreferrer">{report.title ?? report.stage ?? report.name}</a></li>
        ))}</ul>
      )}
    </article>
  );
}
