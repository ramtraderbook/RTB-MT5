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
import type { FinalResultDemoPackage } from "../api/types";

/** Where an approved strategy's demo package is, or how to create it. */
function DemoPackage({ demoPackage }: { demoPackage: FinalResultDemoPackage }) {
  return <section aria-labelledby="demo-package-heading" className="demo-package"><h3 id="demo-package-heading">Demo package</h3>
    {demoPackage.exported
      ? <><p>Ready to copy into a demo MT5 terminal. Folder in the repository:</p><p><code>{demoPackage.directory}</code></p><p>Full path on this computer:</p><p><code>{demoPackage.absolute_directory}</code></p>
        <p>Copy its <code>Experts</code>, <code>Include</code> and <code>Presets</code> folders into the terminal's <code>MQL5</code> folder{demoPackage.preset_file ? <>, then press Load in the Expert's Inputs tab and pick <code>{demoPackage.preset_file}</code></> : null}. The README.md inside the folder has the full steps.</p></>
      : <><p>Not exported yet. It will be created in the repository at:</p><p><code>{demoPackage.directory}</code></p><p>Full path on this computer:</p><p><code>{demoPackage.absolute_directory}</code></p>
        {demoPackage.export_command !== null
          ? <><p>Run this from the repository root:</p><pre><code>{demoPackage.export_command}</code></pre></>
          : <p>Its source folder name contains characters a command line would interpret, so no ready-made command is shown. Run <code>python -m rtb.approved</code> with <code>--candidate-id</code>, <code>--db</code> and <code>--generation-root</code> typed by hand.</p>}</>}
  </section>;
}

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
    {item.demo_package && <DemoPackage demoPackage={item.demo_package} />}
  </section><section><h3>Final-OOS metrics</h3><dl className="decision-summary"><div><dt>Net profit</dt><dd><MetricValue value={item.total_net_profit} /></dd></div><div><dt>Return / max drawdown</dt><dd><MetricValue value={item.return_to_max_drawdown} /></dd></div><div><dt>Maximum drawdown (money)</dt><dd><MetricValue value={item.max_drawdown} /></dd></div><div><dt>Maximum drawdown (percent)</dt><dd><MetricValue value={item.max_drawdown_percent} unit="%" /></dd></div><div><dt>Profit factor</dt><dd><MetricValue value={item.profit_factor} /></dd></div><div><dt>Trade count</dt><dd><MetricValue value={item.total_trades} /></dd></div></dl></section>
  {evaluation !== null && <><section><h3>Recorded stage evidence</h3><ResultsStageTimeline stages={evaluation.timeline} /></section><section><h3>Evaluation dossier</h3><EvaluationDossier dossier={evaluation} /></section></>}</div>;
}
