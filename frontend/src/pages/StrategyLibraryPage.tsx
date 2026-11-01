import { useState } from "react";
import { Link } from "react-router-dom";
import { useStrategyCatalogue } from "../api/hooks";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import "../styles/strategy-library.css";
import { groupCatalogue, groupStatus, type StrategyGroup } from "./strategyLibraryGroups";

/** A partial list is a lower bound, never evidence of absence. */
const PARTIAL_CATALOGUE_WARNING = "Some strategy catalogues are unavailable. This list may be incomplete.";
const EMPTY_PARTIAL_COPY = "No catalogue entries were returned.";
const EMPTY_COMPLETE_COPY = "No strategies or pending registrations are recorded.";

/** A version link scoped to the catalogue that holds the copy. */
function versionHref(strategyId: string, versionId: string, originKey: string | null): string {
  const originQuery = originKey === null ? "" : `?origin_key=${encodeURIComponent(originKey)}`;
  return `/strategies/${encodeURIComponent(strategyId)}/versions/${encodeURIComponent(versionId)}${originQuery}`;
}

/** The display name shared by the summary row and its card. */
function groupTitle(group: StrategyGroup): string {
  return group.head.name ?? (group.head.authorship === "authored_draft" ? "Authored draft" : "Registration pending");
}

/** Anchor for in-page navigation; library identities are already URL-safe slugs. */
function cardId(group: StrategyGroup): string {
  return `strategy-${group.libraryStrategyId}`;
}

export function StrategyLibraryPage() {
  const [refreshKey, setRefreshKey] = useState(0);
  const state = useStrategyCatalogue(refreshKey);
  const refresh = <button type="button" disabled={state.loading}
    onClick={() => setRefreshKey((previous) => previous + 1)}>Refresh catalogue</button>;
  // Loading and failure render inside the page root so they share its theme and region.
  if (state.loading) return <div className="page-stack strategy-library"><Loading />{refresh}</div>;
  if (state.kind !== "ok") return <div className="page-stack strategy-library"><ErrorMessage result={state} />{refresh}</div>;

  // Every origin and version stays reachable; one card per library strategy, no selection verdict.
  const { strategies, unavailable_origins: unavailableOrigins, partial } = state.data;
  const sourceHealthUnknown = unavailableOrigins.some((origin) => origin.origin_key === null);
  const groups = groupCatalogue(strategies);
  const versions = groups.reduce((count, group) => count + group.versions.length, 0);
  const pending = groups.reduce((count, group) => count + group.pending.length, 0);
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
      {groups.length === 0 ? <p className="library-empty" role="status">{partial ? EMPTY_PARTIAL_COPY : EMPTY_COMPLETE_COPY}</p> : <>
        <div className="library-inventory">
          <h3>Catalogue entries <span>{groups.length}</span></h3>
          <p>{versions} published version{versions === 1 ? "" : "s"} · {pending} pending registration{pending === 1 ? "" : "s"}</p>
        </div>
        <div className="library-summary">
          <table aria-label="Strategy summary">
            <thead><tr><th scope="col">Date</th><th scope="col">EA</th><th scope="col">Status</th><th scope="col">Versions</th><th scope="col">Catalogues</th></tr></thead>
            <tbody>{groups.map((group) => <tr key={group.libraryStrategyId}>
              <td>{group.latestAtUtc === null ? "—" : <time dateTime={group.latestAtUtc}>{group.latestAtUtc.slice(0, 10)}</time>}</td>
              <td><a href={`#${cardId(group)}`}>{groupTitle(group)}</a></td>
              <td>{groupStatus(group)}</td>
              <td>{group.versions.length}</td>
              <td>{group.sources.length}</td>
            </tr>)}</tbody>
          </table>
        </div>
        <div className="campaign-list">{groups.map((group) => {
          const { head } = group;
          return <section className="evidence-card library-entry" id={cardId(group)} key={group.libraryStrategyId}>
            <header className="library-entry-heading">
              <p className="library-source">{group.hasPrimary ? "Primary catalogue" : "External catalogue"}</p>
              <h3>{groupTitle(group)}</h3>
              {head.authorship === "authored_draft" && <p>Source written; no published version or technical qualification.</p>}
              <p className="library-description">{head.description ?? "A human-confirmed library name and description are not available yet."}</p>
            </header>
            <dl className="library-identity">
              <div><dt>Library identity</dt><dd><code>{group.libraryStrategyId}</code></dd></div>
              <div><dt>Original EA folder</dt><dd><code>{group.sources.find((source) => source.strategy.workspace_directory)?.strategy.workspace_directory ?? "Not recorded"}</code></dd></div>
            </dl>
            {group.versions.length > 0 ? <ul className="library-versions" aria-label={`${head.name ?? group.libraryStrategyId} versions`}>
              {group.versions.map(({ key, reference, copies }) => <li className="library-version" key={key}>
                <div className="library-version-heading">
                  <Link to={versionHref(group.libraryStrategyId, reference.version.version_id, reference.originKey)}>
                    Version {reference.version.version_id}
                  </Link>
                  <time dateTime={reference.version.created_at_utc}>{reference.version.created_at_utc}</time>
                </div>
                <p className={`library-qualification${reference.version.eligible_for_compatibility_execution ? "" : " library-qualification-pending"}`}>
                  {reference.version.eligible_for_compatibility_execution ? "technically qualified for compatibility preview" : "not technically qualified for compatibility execution"}
                </p>
                {copies.length > 1 && <p className="library-copies">Available in {copies.length} catalogues</p>}
                <details className="library-evidence">
                  <summary>Source evidence</summary>
                  <p>source SHA-256 <code>{reference.version.source_sha256}</code></p>
                </details>
              </li>)}
            </ul> : <p className="library-no-version">No published version is available.</p>}
            {group.sources.length > 1 && <details className="library-sources">
              <summary>Catalogues and RUNs ({group.sources.length})</summary>
              <ul>{group.sources.map(({ originKey, strategy }) => <li key={originKey ?? "primary"}>
                <strong>{originKey === null ? "Primary catalogue" : "RUN catalogue"}</strong>
                {originKey !== null && <code>{originKey}</code>}
                <ul>{strategy.versions.map((version) => <li key={version.version_id}>
                  <Link to={versionHref(group.libraryStrategyId, version.version_id, originKey)}>Open in this catalogue</Link>
                  <span>{version.version_id}{version.subject_symbol ? ` · ${version.subject_symbol} ${version.subject_timeframe ?? ""}`.trimEnd() : ""}</span>
                  <span className={version.eligible_for_compatibility_execution ? "" : "library-qualification-pending"}>
                    {version.eligible_for_compatibility_execution ? "qualified in this catalogue" : "not technically qualified in this catalogue"}
                  </span>
                </li>)}</ul>
              </li>)}</ul>
            </details>}
            {group.pending.length > 0 && <div className="library-pending">
              <h4>Pending registrations</h4>
              <ul>{group.pending.map(({ originKey, item }) => <li key={`${originKey ?? "primary"}:${item.pending_id}`}>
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
