import { Link } from "react-router-dom";
import { useStrategyCatalogue } from "../api/hooks";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";

/** The one canonical copy for a partial catalogue. Every row such a list shows
 * is a LOWER bound on what exists, so it cannot be presented as the catalogue. */
const PARTIAL_CATALOGUE_WARNING = "Some strategy catalogues are unavailable. This list may be incomplete.";

/** An empty PARTIAL list says only what actually happened; the old copy would
 * claim nothing is recorded, which an unreadable origin cannot establish. */
const EMPTY_PARTIAL_COPY = "No catalogue entries were returned.";
const EMPTY_COMPLETE_COPY = "No strategies or pending registrations are recorded.";

export function StrategyLibraryPage() {
  const state = useStrategyCatalogue();
  if (state.loading) return <Loading />;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;

  // EVERY origin's entries are rendered. There is no economic or technical
  // filter here: a filtered list would state a verdict this page is not
  // entitled to make.
  const { strategies, unavailable_origins: unavailableOrigins, partial } = state.data;
  // `origin_key: null` is the legacy "no source health at all" marker: the
  // server observed nothing about any origin, so completeness is UNKNOWN and
  // never healthy by default.
  const sourceHealthUnknown = unavailableOrigins.some((origin) => origin.origin_key === null);
  const versions = strategies.reduce((count, strategy) => count + strategy.versions.length, 0);
  const pending = strategies.reduce((count, strategy) => count + strategy.pending_registrations.length, 0);
  return <div className="page-stack strategy-library">
    <section aria-labelledby="strategy-library-heading">
      <p className="eyebrow">Read-only source catalogue</p>
      <h2 id="strategy-library-heading">Strategy library</h2>
      <p>Choose an immutable version to inspect its evidence and prepare a separate evaluation. A library version is not market approval.</p>
      {partial && <p role="status">{PARTIAL_CATALOGUE_WARNING}</p>}
      {sourceHealthUnknown && <p>Catalogue completeness is unknown: this server reported no source health, so a strategy missing from this list is not evidence that none exists.</p>}
      {strategies.length === 0 ? <p role="status">{partial ? EMPTY_PARTIAL_COPY : EMPTY_COMPLETE_COPY}</p> : <>
        <p>{versions} published version{versions === 1 ? "" : "s"} · {pending} pending registration{pending === 1 ? "" : "s"}</p>
        <div className="campaign-list">{strategies.map((strategy) => {
          // Only `undefined`/`null` mean "no origin was named", and both group as
          // primary. The COMPOSITE key keeps two origins' equal strategy ids
          // apart, which a bare id cannot do.
          const originKey = strategy.origin_key ?? null;
          const originQuery = originKey === null ? "" : `?origin_key=${encodeURIComponent(originKey)}`;
          return <section className="evidence-card" key={`${originKey ?? "primary"}:${strategy.library_strategy_id}`}>
          <h3>{strategy.name ?? "Registration pending"}</h3>
          <p>{strategy.description ?? "A human-confirmed library name and description are not available yet."}</p>
          <p><strong>Library identity:</strong> <code>{strategy.library_strategy_id}</code></p>
          {originKey !== null && <p>External catalogue origin <code>{originKey}</code></p>}
          {strategy.versions.length > 0 ? <ul aria-label={`${strategy.name ?? strategy.library_strategy_id} versions`}>
            {strategy.versions.map((version) => <li key={version.version_id}>
              <Link to={`/strategies/${encodeURIComponent(strategy.library_strategy_id)}/versions/${encodeURIComponent(version.version_id)}${originQuery}`}>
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
              <p>Candidate: {originKey === null ? <Link to={`/candidates/${encodeURIComponent(item.candidate_id)}`}>{item.candidate_id}</Link> : <code>{item.candidate_id}</code>} · Campaign: {originKey === null ? <Link to={`/campaigns/${encodeURIComponent(item.campaign_id)}`}>{item.campaign_id}</Link> : <code>{item.campaign_id}</code>}</p>
            </li>)}</ul>
          </div>}
        </section>;})}</div>
      </>}
    </section>
  </div>;
}
