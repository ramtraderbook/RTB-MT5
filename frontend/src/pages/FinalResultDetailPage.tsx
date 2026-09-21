import { Link, useParams } from "react-router-dom";
import { useCandidateDossier, useFinalResult } from "../api/hooks";
import { ErrorMessage } from "../components/ErrorMessage";
import { EvaluationDossier } from "../components/EvaluationDossier";
import { Loading } from "../components/Loading";
import { MetricValue } from "../components/MetricValue";
import { ResultsStageTimeline } from "../components/ResultsStageTimeline";

export function FinalResultDetailPage() {
  const { candidateId = "" } = useParams();
  const result = useFinalResult(candidateId);
  const dossier = useCandidateDossier(candidateId);
  if (result.loading || dossier.loading) return <Loading />;
  if (result.kind !== "ok") return <ErrorMessage result={result} />;
  if (dossier.kind !== "ok") return <ErrorMessage result={dossier} />;
  const item = result.data;
  return <div className="page-stack final-result-detail"><section aria-labelledby="final-result-detail-heading"><p className="eyebrow">Read-only final OOS record</p><h2 id="final-result-detail-heading">Recorded final evaluation</h2>
    <dl className="decision-summary"><div><dt>Verdict</dt><dd>{item.verdict === "approved" ? "Approved for demo" : "Rejected"}</dd></div><div><dt>Completion</dt><dd>{item.completion}</dd></div><div><dt>Evidence integrity</dt><dd>{item.evidence_integrity}</dd></div><div><dt>Final OOS recorded</dt><dd>{item.final_oos_recorded_at_utc}</dd></div><div><dt>Approved package</dt><dd>{item.artifacts.approved_package.available ? "Available" : "Unavailable"}</dd></div><div><dt>Final OOS metrics artifact</dt><dd>{item.artifacts.final_oos_metrics.available ? "Available" : "Unavailable"}</dd></div></dl>
    <p>Strategy: <Link to={`/designs/${encodeURIComponent(item.strategy_id)}`}>{item.strategy_id}</Link> version {item.strategy_version} · {item.symbol} {item.timeframe}</p>
  </section><section><h3>Final-OOS metrics</h3><dl className="decision-summary"><div><dt>Net profit</dt><dd><MetricValue value={item.total_net_profit} /></dd></div><div><dt>Return / max drawdown</dt><dd><MetricValue value={item.return_to_max_drawdown} /></dd></div><div><dt>Maximum drawdown (money)</dt><dd><MetricValue value={item.max_drawdown} /></dd></div><div><dt>Maximum drawdown (percent)</dt><dd><MetricValue value={item.max_drawdown_percent} unit="%" /></dd></div><div><dt>Profit factor</dt><dd><MetricValue value={item.profit_factor} /></dd></div><div><dt>Trade count</dt><dd><MetricValue value={item.total_trades} /></dd></div></dl></section>
  <section><h3>Recorded stage evidence</h3><ResultsStageTimeline stages={dossier.data.timeline} /></section><section><h3>Evaluation dossier</h3><EvaluationDossier dossier={dossier.data} /></section></div>;
}
