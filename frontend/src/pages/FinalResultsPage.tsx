import { Link, useSearchParams } from "react-router-dom";
import { useFinalResults } from "../api/hooks";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { MetricValue } from "../components/MetricValue";

const PAGE_SIZE = 25;
const text = (value: string) => value;

export function FinalResultsPage() {
  const [params, setParams] = useSearchParams();
  const offset = Math.max(0, Number(params.get("offset") ?? "0") || 0);
  const verdictParam = params.get("verdict");
  const query = {
    verdict: verdictParam === "approved" || verdictParam === "rejected" ? verdictParam : undefined,
    symbol: params.get("symbol") || undefined,
    timeframe: params.get("timeframe") || undefined,
    campaign_id: params.get("campaign") || undefined,
    search: params.get("search") || undefined,
    limit: PAGE_SIZE,
    offset,
  } as const;
  const state = useFinalResults(query);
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
  const { items, total, counters, asset_counts, limit } = state.data;
  const first = total === 0 ? 0 : offset + 1;
  const last = Math.min(offset + items.length, total);
  return <div className="page-stack final-results"><section aria-labelledby="final-results-heading">
    <p className="eyebrow">Read-only evidence catalogue</p><h2 id="final-results-heading">Final results</h2>
    <div className="final-result-kpis" aria-label="Catalogue totals"><div><strong>{counters.total}</strong><span> completed final evaluations</span></div><div><strong>{counters.approved}</strong><span> approved</span></div><div><strong>{counters.rejected}</strong><span> rejected</span></div></div>
    <form className="form-grid" onSubmit={(event) => event.preventDefault()}>
      <label>Verdict<select value={query.verdict ?? ""} onChange={(event) => updateFilter("verdict", event.target.value)}><option value="">All verdicts</option><option value="approved">Approved for demo</option><option value="rejected">Rejected</option></select></label>
      <label>Symbol<input value={query.symbol ?? ""} onChange={(event) => updateFilter("symbol", event.target.value)} /></label>
      <label>Timeframe<input value={query.timeframe ?? ""} onChange={(event) => updateFilter("timeframe", event.target.value)} /></label>
      <label>Campaign<input value={query.campaign_id ?? ""} onChange={(event) => updateFilter("campaign", event.target.value)} /></label>
      <label className="wide">Search<input type="search" value={query.search ?? ""} onChange={(event) => updateFilter("search", event.target.value)} /></label>
    </form>
    <p aria-live="polite">Showing {first}-{last} of {total} filtered final evaluations.</p>
    {asset_counts.length > 0 && <ul className="asset-counts" aria-label="Asset groups">{asset_counts.map((asset) => <li key={`${asset.symbol}:${asset.timeframe}`}>{asset.symbol} {asset.timeframe} ({asset.count})</li>)}</ul>}
    {total === 0 ? <p>No completed final evaluations are recorded.</p> : items.length === 0 ? <p>No final evaluations match the current filters.</p> : <ResultsTable items={items} />}
    <nav className="campaign-pagination" aria-label="Final results pagination"><button type="button" disabled={offset === 0} onClick={() => updateOffset(Math.max(0, offset - limit))}>Previous</button><span>Page {Math.floor(offset / limit) + 1}</span><button type="button" disabled={offset + items.length >= total} onClick={() => updateOffset(offset + limit)}>Next</button></nav>
  </section></div>;
}

function ResultsTable({ items }: { items: import("../api/types").FinalResultResponse[] }) {
  return <div className="job-table-wrap" tabIndex={0} aria-label="Final evaluation results"><table className="job-table final-results-table"><caption>Persisted final-OOS evidence</caption><thead><tr><th>Strategy / version</th><th>Asset</th><th>Final date</th><th>Verdict</th><th>Net profit</th><th>Return / max DD</th><th>Max DD</th><th>Profit factor</th><th>Trades</th></tr></thead><tbody>{items.map((item) => <tr key={item.candidate_id}><th scope="row"><Link to={`/final-results/${encodeURIComponent(item.candidate_id)}`}>{item.strategy_id} v{item.strategy_version}</Link><br /><small>{text(item.campaign_id)}</small></th><td>{item.symbol} {item.timeframe}</td><td>{item.final_oos_recorded_at_utc}</td><td>{item.verdict === "approved" ? "Approved for demo" : "Rejected"}</td><td><MetricValue value={item.total_net_profit} /></td><td><MetricValue value={item.return_to_max_drawdown} /></td><td><MetricValue value={item.max_drawdown} /> / <MetricValue value={item.max_drawdown_percent} unit="%" /></td><td><MetricValue value={item.profit_factor} /></td><td><MetricValue value={item.total_trades} /></td></tr>)}</tbody></table></div>;
}
