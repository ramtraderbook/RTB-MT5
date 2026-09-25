import { Link } from "react-router-dom";
import { useStrategyLibrary } from "../api/hooks";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";

export function StrategyLibraryPage() {
  const state = useStrategyLibrary();
  if (state.loading) return <Loading />;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;

  const strategies = state.data;
  const versions = strategies.reduce((count, strategy) => count + strategy.versions.length, 0);
  const pending = strategies.reduce((count, strategy) => count + strategy.pending_registrations.length, 0);
  return <div className="page-stack strategy-library">
    <section aria-labelledby="strategy-library-heading">
      <p className="eyebrow">Read-only source catalogue</p>
      <h2 id="strategy-library-heading">Strategy library</h2>
      <p>Choose an immutable version to inspect its evidence and prepare a separate evaluation. A library version is not market approval.</p>
      {strategies.length === 0 ? <p role="status">No strategies or pending registrations are recorded.</p> : <>
        <p>{versions} published version{versions === 1 ? "" : "s"} · {pending} pending registration{pending === 1 ? "" : "s"}</p>
        <div className="campaign-list">{strategies.map((strategy) => <section className="evidence-card" key={strategy.library_strategy_id}>
          <h3>{strategy.name ?? "Registration pending"}</h3>
          <p>{strategy.description ?? "A human-confirmed library name and description are not available yet."}</p>
          <p><strong>Library identity:</strong> <code>{strategy.library_strategy_id}</code></p>
          {strategy.versions.length > 0 ? <ul aria-label={`${strategy.name ?? strategy.library_strategy_id} versions`}>
            {strategy.versions.map((version) => <li key={version.version_id}>
              <Link to={`/strategies/${encodeURIComponent(strategy.library_strategy_id)}/versions/${encodeURIComponent(version.version_id)}`}>
                Version {version.version_id}
              </Link> · {version.created_at_utc} · source SHA-256 <code>{version.source_sha256}</code> · {version.eligible_for_compatibility_execution ? "technically qualified for compatibility preview" : "not technically qualified for compatibility execution"}
            </li>)}
          </ul> : <p>No published version is available.</p>}
          {strategy.pending_registrations.length > 0 && <div>
            <h4>Pending registrations</h4>
            <ul>{strategy.pending_registrations.map((item) => <li key={item.pending_id}>
              <strong>{item.resolved_version_id ? `Resolved to ${item.resolved_version_id}; metadata remains pending` : "Awaiting publication metadata"}</strong>
              <p>{item.reason}</p>
              <p>Missing metadata: {item.missing_metadata.length ? item.missing_metadata.join(", ") : "none recorded"}</p>
              <p>Source identity: <code>{item.authored_source_sha256}</code></p>
              <p>Candidate: <Link to={`/candidates/${encodeURIComponent(item.candidate_id)}`}>{item.candidate_id}</Link> · Campaign: <Link to={`/campaigns/${encodeURIComponent(item.campaign_id)}`}>{item.campaign_id}</Link></p>
            </li>)}</ul>
          </div>}
        </section>)}</div>
      </>}
    </section>
  </div>;
}
