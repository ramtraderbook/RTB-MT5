import { Link, useParams } from "react-router-dom";
import { useDesignDossier } from "../api/hooks";
import { ErrorMessage } from "../components/ErrorMessage";
import { ReportCatalogue } from "../components/EvaluationDossier";
import { Loading } from "../components/Loading";
import { displayEnum } from "../components/display";

export function DesignDetailPage() {
  const { designId } = useParams<{ designId: string }>();
  const state = useDesignDossier(designId ?? "");
  if (state.loading) return <Loading />;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;
  const dossier = state.data;
  return (
    <article>
      <h2>{dossier.design.design_id}</h2>
      <p><strong>Outcome:</strong> {displayEnum(dossier.outcome)}</p>
      <p><strong>Reason:</strong> {dossier.outcome_reason}</p>
      <p>Campaign: <Link to={`/campaigns/${encodeURIComponent(dossier.design.campaign_id)}`}>{dossier.design.campaign_id}</Link></p>
      {dossier.candidate_id ? <p>Candidate: <Link to={`/candidates/${encodeURIComponent(dossier.candidate_id)}`}>{dossier.candidate_id}</Link></p> : <p>No candidate was minted.</p>}
      <h3>Pre-candidate lifecycle</h3>
      {dossier.timeline.map((stage) => <section key={stage.key}><h4>{stage.label}: {displayEnum(stage.status)}</h4><p>{stage.reason}</p></section>)}
      <h3>Reports</h3>
      <ReportCatalogue slugs={dossier.report_slugs} />
    </article>
  );
}
