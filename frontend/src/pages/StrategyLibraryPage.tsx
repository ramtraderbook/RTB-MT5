import { useState } from "react";
import { Link } from "react-router-dom";
import { useStrategyCatalogue } from "../api/hooks";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import "../styles/strategy-library.css";

/** A partial list is a lower bound, never evidence of absence. */
const PARTIAL_CATALOGUE_WARNING = "Some strategy catalogues are unavailable. This list may be incomplete.";
const EMPTY_PARTIAL_COPY = "No catalogue entries were returned.";
const EMPTY_COMPLETE_COPY = "No strategies or pending registrations are recorded.";

export function StrategyLibraryPage() {
  const [refreshKey, setRefreshKey] = useState(0);
  const state = useStrategyCatalogue(refreshKey);
  const refresh = <button type="button" disabled={state.loading}
    onClick={() => setRefreshKey((previous) => previous + 1)}>Refresh catalogue</button>;
  // Loading and failure render inside the page root so they share its theme and region.
  if (state.loading) return <div className="page-stack strategy-library"><Loading />{refresh}</div>;
  if (state.kind !== "ok") return <div className="page-stack strategy-library"><ErrorMessage result={state} />{refresh}</div>;

  // Keep every returned origin and version: this surface makes no selection verdict.
  const { strategies, unavailable_origins: unavailableOrigins, partial } = state.data;
  const sourceHealthUnknown = unavailableOrigins.some((origin) => origin.origin_key === null);
  const versions = strategies.reduce((count, strategy) => count + strategy.versions.length, 0);
  const pending = strategies.reduce((count, strategy) => count + strategy.pending_registrations.length, 0);
  return <div className="page-stack strategy-library">
    <section aria-labelledby="strategy-library-heading">
      <header className="library-heading">
        <p className="eyebrow">Read-only source catalogue</p>
        <h2 id="strategy-library-heading">Strategy library</h2>
        {refresh}
        <p className="library-intro">Choose an immutable version to inspect its evidence and prepare a separate evaluation. A library version is not market approval.</p>
      </header>
      {partial && <p className="library-warning" role="status">{PARTIAL_CATALOGUE_WARNING}</p>}
      {sourceHealthUnknown && <p className="library-warning">Catalogue completeness is unknown: this server reported no source health, so a strategy missing from this list is not evidence that none exists.</p>}
      {strategies.length === 0 ? <p className="library-empty" role="status">{partial ? EMPTY_PARTIAL_COPY : EMPTY_COMPLETE_COPY}</p> : <>
        <div className="library-inventory">
          <h3>Catalogue entries <span>{strategies.length}</span></h3>
          <p>{versions} published version{versions === 1 ? "" : "s"} · {pending} pending registration{pending === 1 ? "" : "s"}</p>
        </div>
        <div className="campaign-list">{strategies.map((strategy) => {
          // Only null/undefined denote primary; equal identities from distinct origins stay separate.
          const originKey = strategy.origin_key ?? null;
          const originQuery = originKey === null ? "" : `?origin_key=${encodeURIComponent(originKey)}`;
          return <section className="evidence-card library-entry" key={`${originKey ?? "primary"}:${strategy.library_strategy_id}`}>
            <header className="library-entry-heading">
              <p className="library-source">{originKey === null ? "Primary catalogue" : "External catalogue"}</p>
              <h3>{strategy.name ?? (strategy.authorship === "authored_draft" ? "Authored draft" : "Registration pending")}</h3>
              {strategy.authorship === "authored_draft" && <p>Source written; no published version or technical qualification.</p>}
              <p className="library-description">{strategy.description ?? "A human-confirmed library name and description are not available yet."}</p>
            </header>
            <dl className="library-identity">
              <div><dt>Library identity</dt><dd><code>{strategy.library_strategy_id}</code></dd></div>
              <div><dt>Original EA folder</dt><dd><code>{strategy.workspace_directory ?? "Not recorded"}</code></dd></div>
              {originKey !== null && <div><dt>External catalogue origin</dt><dd><code>{originKey}</code></dd></div>}
            </dl>
            {strategy.versions.length > 0 ? <ul className="library-versions" aria-label={`${strategy.name ?? strategy.library_strategy_id} versions`}>
              {strategy.versions.map((version) => <li className="library-version" key={version.version_id}>
                <div className="library-version-heading">
                  <Link to={`/strategies/${encodeURIComponent(strategy.library_strategy_id)}/versions/${encodeURIComponent(version.version_id)}${originQuery}`}>
                    Version {version.version_id}
                  </Link>
                  <time dateTime={version.created_at_utc}>{version.created_at_utc}</time>
                </div>
                <p className={`library-qualification${version.eligible_for_compatibility_execution ? "" : " library-qualification-pending"}`}>
                  {version.eligible_for_compatibility_execution ? "technically qualified for compatibility preview" : "not technically qualified for compatibility execution"}
                </p>
                <details className="library-evidence">
                  <summary>Source evidence</summary>
                  <p>source SHA-256 <code>{version.source_sha256}</code></p>
                </details>
              </li>)}
            </ul> : <p className="library-no-version">No published version is available.</p>}
            {strategy.pending_registrations.length > 0 && <div className="library-pending">
              <h4>Pending registrations</h4>
              <ul>{strategy.pending_registrations.map((item) => <li key={item.pending_id}>
                <strong>{item.resolved_version_id ? `Resolved to ${item.resolved_version_id}; metadata remains pending` : "Awaiting publication metadata"}</strong>
                <p>{item.reason}</p>
                <p>Missing metadata: {item.missing_metadata.length ? item.missing_metadata.join(", ") : "none recorded"}</p>
                <p>Source identity: <code>{item.authored_source_sha256}</code></p>
                <dl className="library-provenance">
                  <div><dt>Candidate</dt><dd>{originKey === null ? <Link to={`/candidates/${encodeURIComponent(item.candidate_id)}`}>{item.candidate_id}</Link> : <code>{item.candidate_id}</code>}</dd></div>
                  <div><dt>Campaign</dt><dd>{originKey === null ? <Link to={`/campaigns/${encodeURIComponent(item.campaign_id)}`}>{item.campaign_id}</Link> : <code>{item.campaign_id}</code>}</dd></div>
                </dl>
              </li>)}</ul>
            </div>}
          </section>;
        })}</div>
      </>}
    </section>
  </div>;
}
