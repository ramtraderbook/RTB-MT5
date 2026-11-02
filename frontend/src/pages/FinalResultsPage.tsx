import { Link, useSearchParams } from "react-router-dom";
import { finalResultDetailPath } from "../api/finalResults";
import { useFinalResultsReport } from "../api/hooks";
import type { FinalResultReportItem, FinalResultSourceCoverageItem } from "../api/types";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { MetricValue } from "../components/MetricValue";
import { OosEvidence, outcomeLabel } from "../components/OosEvidence";

const PAGE_SIZE = 25;

export function FinalResultsPage() {
  const [params, setParams] = useSearchParams();
  const offset = Math.max(0, Number(params.get("offset") ?? "0") || 0);
  const verdictParam = params.get("verdict");
  const query = {
    verdict: verdictParam === "approved" || verdictParam === "rejected" || verdictParam === "positive_inconclusive" ? verdictParam : undefined,
    symbol: params.get("symbol") || undefined,
    timeframe: params.get("timeframe") || undefined,
    campaign_id: params.get("campaign") || undefined,
    search: params.get("search") || undefined,
    limit: PAGE_SIZE,
    offset,
  } as const;
  // The multi-source report catalogue, not the operational-only list: this is
  // the same membership `/reports/final-results.html` shows, including
  // discovered isolated pilots, and each row states its source.
  const state = useFinalResultsReport(query);
  const updateFilter = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    next.delete("offset");
    setParams(next);
  };
  const updateOffset = (value: number) => {
    const next = new URLSearchParams(params);
    next.set("offset", String(value));
    setParams(next);
  };
  if (state.loading) return <Loading />;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;
  const { items, total, counters, groups, source_coverage, limit, latest_schema } = state.data;
  const first = total === 0 ? 0 : offset + 1;
  const last = Math.min(offset + items.length, total);
  // An older-format source is not broken: `scripts/dev.py` upgrades it (with a
  // backup) before the next API start. One grouped, plain-language notice says
  // so instead of one raw-cause line per database.
  // Only a schema KNOWN to be below this build's is "older"; a newer or unknown
  // one keeps its own line and is never promised an automatic upgrade.
  const isOlder = (source: FinalResultSourceCoverageItem) => !source.available
    && source.cause === "incompatible_schema" && typeof latest_schema === "number"
    && typeof source.schema === "number" && source.schema < latest_schema;
  const isNewer = (source: FinalResultSourceCoverageItem) => source.cause === "incompatible_schema"
    && typeof latest_schema === "number" && typeof source.schema === "number" && source.schema > latest_schema;
  const olderFormat = source_coverage.filter(isOlder);
  const unavailable = source_coverage.filter((source) => !source.available && !isOlder(source));
  return <div className="page-stack final-results"><section aria-labelledby="final-results-heading">
    <p className="eyebrow">Read-only evidence catalogue</p><h2 id="final-results-heading">Final results</h2>
    <div className="final-result-kpis" aria-label="Catalogue totals"><div><strong>{counters.total}</strong><span> completed final evaluations</span></div><div><strong>{counters.approved}</strong><span> approved</span></div><div><strong>{counters.rejected}</strong><span> rejected</span></div></div>
    <form className="form-grid" onSubmit={(event) => event.preventDefault()}>
      <label>Verdict<select value={query.verdict ?? ""} onChange={(event) => updateFilter("verdict", event.target.value)}><option value="">All verdicts</option><option value="approved">Approved for demo</option><option value="rejected">Rejected</option><option value="positive_inconclusive">Positivo no concluyente</option></select></label>
      <label>Symbol<input value={query.symbol ?? ""} onChange={(event) => updateFilter("symbol", event.target.value)} /></label>
      <label>Timeframe<input value={query.timeframe ?? ""} onChange={(event) => updateFilter("timeframe", event.target.value)} /></label>
      <label>Campaign<input value={query.campaign_id ?? ""} onChange={(event) => updateFilter("campaign", event.target.value)} /></label>
      <label className="wide">Search<input type="search" value={query.search ?? ""} onChange={(event) => updateFilter("search", event.target.value)} /></label>
    </form>
    <p aria-live="polite">Showing {first}-{last} of {total} filtered final evaluations.</p>
    {/* A declared source that could not be read is reported, never silently
        absent: without this an unreadable pilot looks like a pilot that
        simply recorded nothing. */}
    {olderFormat.length > 0 && <p role="status" aria-label="Older-format sources" className="source-coverage-notice">{olderFormat.length === 1 ? "1 saved run uses an older database format and is upgraded automatically the next time the program restarts (scripts/dev.py); its results appear after that." : `${olderFormat.length} saved runs use an older database format and are upgraded automatically the next time the program restarts (scripts/dev.py); their results appear after that.`}</p>}
    {unavailable.length > 0 && <ul className="source-coverage-warnings" aria-label="Unavailable final results sources">{unavailable.map((source) => <li key={source.source_id}>{isNewer(source) ? `${source.label} uses a newer database format than this program; update the program to see its results.` : `${source.label} is unavailable${source.cause ? ` (${source.cause})` : ""}; its results are omitted from this catalogue.`}</li>)}</ul>}
    {groups.length > 0 && <ul className="asset-counts" aria-label="Asset groups">{groups.map((group) => <li key={`${group.symbol}:${group.timeframe}`}>{group.symbol} {group.timeframe} ({group.count})</li>)}</ul>}
    {total === 0 ? <p>No completed final evaluations are recorded.</p> : items.length === 0 ? <p>No final evaluations match the current filters.</p> : <ResultsTable items={items} />}
    <nav className="campaign-pagination" aria-label="Final results pagination"><button type="button" disabled={offset === 0} onClick={() => updateOffset(Math.max(0, offset - limit))}>Previous</button><span>Page {Math.floor(offset / limit) + 1}</span><button type="button" disabled={offset + items.length >= total} onClick={() => updateOffset(offset + limit)}>Next</button></nav>
  </section></div>;
}

function ResultsTable({ items }: { items: FinalResultReportItem[] }) {
  return <div className="job-table-wrap" tabIndex={0} aria-label="Final evaluation results"><table className="job-table final-results-table"><caption>Persisted final-OOS evidence</caption><thead><tr><th>Strategy</th><th>Source</th><th>Asset</th><th>Final date</th><th>Verdict</th><th>Net profit</th><th>Return / max DD</th><th>Max DD</th><th>Profit factor</th><th>Trades</th></tr></thead><tbody>{items.map((item) => <tr key={item.result_key}><th scope="row"><Link to={finalResultDetailPath(item.source.id, item.candidate_id)}>{item.display_name}</Link><br /><small>{item.campaign_id}</small></th><td data-label="Source">{item.source.label}</td><td data-label="Asset">{item.symbol} {item.timeframe}</td><td data-label="Final date">{item.completed_at_utc}</td><td data-label="Verdict">{outcomeLabel(item.verdict, item.oos_outcome)}<OosEvidence positive={item.verdict === "positive_inconclusive"} outcome={item.oos_outcome} advisory={item.oos_sample_advisory} /></td><td data-label="Net profit"><MetricValue value={item.metrics.total_net_profit} /></td><td data-label="Return / max DD"><MetricValue value={item.metrics.return_to_max_drawdown} /></td><td data-label="Max DD"><span><MetricValue value={item.metrics.max_drawdown} /> / <MetricValue value={item.metrics.max_drawdown_percent} unit="%" /></span></td><td data-label="Profit factor"><MetricValue value={item.metrics.profit_factor} /></td><td data-label="Trades"><MetricValue value={item.metrics.total_trades} /></td></tr>)}</tbody></table></div>;
}
