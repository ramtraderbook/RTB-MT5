import { Link, useParams } from "react-router-dom";
import { apiHref } from "../api/client";
import { finalResultsReportHref } from "../api/finalResults";
import { useFinalResultSourceDetail, useOperationalCandidateDossier } from "../api/hooks";
import { ErrorMessage } from "../components/ErrorMessage";
import { EvaluationDossier } from "../components/EvaluationDossier";
import { Loading } from "../components/Loading";
import { MetricValue } from "../components/MetricValue";
import { OosEvidence, outcomeLabel } from "../components/OosEvidence";
import { ResultsStageTimeline } from "../components/ResultsStageTimeline";

/** The source whose results live in the operational database, and the only
 * one the operational-only dossier and Monte-Carlo endpoints can answer for.
 * The legacy `/final-results/:candidateId` URL resolves here. */
const OPERATIONAL_SOURCE = "operational";

export function FinalResultDetailPage() {
  const { sourceId = OPERATIONAL_SOURCE, candidateId = "" } = useParams();
  const operational = sourceId === OPERATIONAL_SOURCE;
  const result = useFinalResultSourceDetail(sourceId, candidateId);
  // Never fetched for another source: the dossier, stage timeline and
  // Monte-Carlo evidence are operational-database constructs, and a request
  // for a pilot's candidate would answer from the WRONG database.
  const dossier = useOperationalCandidateDossier(candidateId, operational);
  if (result.loading || dossier.loading) return <Loading />;
  if (result.kind !== "ok") return <ErrorMessage result={result} />;
  if (dossier.kind !== "ok") return <ErrorMessage result={dossier} />;
  const item = result.data;
  const evaluation = dossier.data;
  return <div className="page-stack final-result-detail"><section aria-labelledby="final-result-detail-heading"><p className="eyebrow">Read-only final OOS record</p><h2 id="final-result-detail-heading">Recorded final evaluation</h2>
    {/* The typed projection above is authoritative for EVERY source; the
        operational-only evidence below is not, and saying so is the honest
        reading rather than an omission. */}
    {!operational && <p className="source-provenance" data-source-id={sourceId}>Source: {sourceId}. This result is read from that confined read-only source, not from the operational database, so the operational dossier, stage timeline and Monte-Carlo evidence do not apply to it.</p>}
    <dl className="decision-summary"><div><dt>Verdict</dt><dd>{outcomeLabel(item.verdict, item.oos_outcome)}</dd></div><div><dt>Completion</dt><dd>{item.completion}</dd></div><div><dt>Evidence integrity</dt><dd>{item.evidence_integrity}</dd></div><div><dt>Final OOS recorded</dt><dd>{item.final_oos_recorded_at_utc}</dd></div><div><dt>Approved package</dt><dd>{item.artifacts.approved_package.available ? "Available" : "Unavailable"}</dd></div><div><dt>Final OOS metrics artifact</dt><dd>{item.artifacts.final_oos_metrics.available ? "Available" : "Unavailable"}</dd></div></dl>
    <OosEvidence positive={item.verdict === "positive_inconclusive"} outcome={item.oos_outcome} advisory={item.oos_sample_advisory} />
    <p>Strategy: {operational ? <Link to={`/designs/${encodeURIComponent(item.strategy_id)}`}>{item.strategy_id}</Link> : item.strategy_id} version {item.strategy_version} · {item.symbol} {item.timeframe}</p>
    {!operational && <p><a href={apiHref(finalResultsReportHref(sourceId, candidateId))} target="_blank" rel="noreferrer">Open the authoritative final-results narrative for this source</a></p>}
  </section><section><h3>Final-OOS metrics</h3><dl className="decision-summary"><div><dt>Net profit</dt><dd><MetricValue value={item.total_net_profit} /></dd></div><div><dt>Return / max drawdown</dt><dd><MetricValue value={item.return_to_max_drawdown} /></dd></div><div><dt>Maximum drawdown (money)</dt><dd><MetricValue value={item.max_drawdown} /></dd></div><div><dt>Maximum drawdown (percent)</dt><dd><MetricValue value={item.max_drawdown_percent} unit="%" /></dd></div><div><dt>Profit factor</dt><dd><MetricValue value={item.profit_factor} /></dd></div><div><dt>Trade count</dt><dd><MetricValue value={item.total_trades} /></dd></div></dl></section>
  {evaluation !== null && <><section><h3>Recorded stage evidence</h3><ResultsStageTimeline stages={evaluation.timeline} /></section><section><h3>Evaluation dossier</h3><EvaluationDossier dossier={evaluation} /></section></>}</div>;
}
