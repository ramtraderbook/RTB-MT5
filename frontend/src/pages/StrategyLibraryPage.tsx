import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { apiHref } from "../api/client";
import { finalResultsReportHref } from "../api/finalResults";
import { useApi, useStrategyCatalogue } from "../api/hooks";
import { getStrategyLibraryQualification } from "../api/strategyLibrary";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import "../styles/strategy-library.css";
import {
  groupCatalogue,
  groupStatus,
  type GroupStatus,
  type StrategyGroup,
  type VersionCopy,
} from "./strategyLibraryGroups";

/** A partial list is a lower bound, never evidence of absence. */
const PARTIAL_CATALOGUE_WARNING = "Some strategy catalogues are unavailable. This list may be incomplete.";
const EMPTY_PARTIAL_COPY = "No catalogue entries were returned.";
const EMPTY_COMPLETE_COPY = "No strategies or pending registrations are recorded.";
const NON_TECHNICAL_STATUSES = ["Pending registration", "Authored draft", "No version"] as const;
const STATUSES: GroupStatus[] = ["Qualified", "Not qualified", ...NON_TECHNICAL_STATUSES];
const SUMMARY_STATUSES: GroupStatus[] = ["Version available", ...NON_TECHNICAL_STATUSES];
/** Markets shown inline before the rest collapse into a count. */
const MARKET_CHIPS = 4;

function originQuery(originKey: string | null): string {
  return originKey === null ? "" : `?origin_key=${encodeURIComponent(originKey)}`;
}

/** A version link scoped to the catalogue that holds the copy. */
function versionHref(strategyId: string, versionId: string, originKey: string | null): string {
  return `/strategies/${encodeURIComponent(strategyId)}/versions/${encodeURIComponent(versionId)}${originQuery(originKey)}`;
}

/** The repository-relative folder the export command writes this version to. */
function exportFolder(strategyId: string, versionId: string): string {
  return `strategies/${strategyId}/${versionId}/`;
}

function exportZipHref(strategyId: string, versionId: string, originKey: string | null): string {
  return apiHref(`/strategy-library/${encodeURIComponent(strategyId)}/versions/${encodeURIComponent(versionId)}/export.zip${originQuery(originKey)}`);
}

/** The display name shared by the summary row and its card. */
function groupTitle(group: StrategyGroup): string {
  return group.head.name ?? (group.head.authorship === "authored_draft" ? "Authored draft" : "Registration pending");
}

/** Anchor for in-page navigation; library identities are already URL-safe slugs. */
function cardId(group: StrategyGroup): string {
  return `strategy-${group.libraryStrategyId}`;
}

function matchesSearch(group: StrategyGroup, needle: string): boolean {
  if (needle === "") return true;
  const haystack = [groupTitle(group), group.libraryStrategyId, ...group.aliases].join(" ").toLowerCase();
  return haystack.includes(needle.toLowerCase());
}

function verdictLabel(verdict: StrategyGroup["finals"][number]["verdict"]): string {
  return verdict === "positive_inconclusive" ? "positive inconclusive" : verdict;
}

function verdictCount(group: StrategyGroup): string {
  const count = (verdict: StrategyGroup["finals"][number]["verdict"]) =>
    group.finals.filter((item) => item.verdict === verdict).length;
  const approved = count("approved");
  const inconclusive = count("positive_inconclusive");
  const rejected = count("rejected");
  return [approved && `${approved} approved`, inconclusive && `${inconclusive} positive inconclusive`,
    rejected && `${rejected} rejected`].filter(Boolean).join(" · ");
}

function FinalVerdicts({ group }: { group: StrategyGroup }) {
  if (group.finals.length === 0) return <>—</>;
  return <details className="library-finals">
    <summary>{verdictCount(group)}</summary>
    <ul>{group.finals.map((item, index) => {
      const label = `${item.market} · ${verdictLabel(item.verdict)}`;
      return <li key={`${item.source ?? "none"}:${item.candidateId ?? index}`}>
        {item.source !== null && item.candidateId !== null
          ? <a href={apiHref(finalResultsReportHref(item.source, item.candidateId))} target="_blank" rel="noreferrer">{label}</a>
          : <span title="No final-results report source serves this RUN's database">{label}</span>}
      </li>;
    })}</ul>
  </details>;
}

function Markets({ markets }: { markets: string[] }) {
  if (markets.length === 0) return <>—</>;
  const shown = markets.slice(0, MARKET_CHIPS);
  const hidden = markets.slice(MARKET_CHIPS);
  return <ul className="library-markets">
    {shown.map((market) => <li key={market}>{market}</li>)}
    {hidden.length > 0 && <li className="library-markets-more" title={hidden.join(", ")}>+{hidden.length}</li>}
  </ul>;
}

function copyIdentity({ version, originKey }: VersionCopy): string {
  return JSON.stringify([originKey, version.library_strategy_id, version.version_id, version.manifest_sha256]);
}

type QualificationReader = (copy: VersionCopy) => boolean | null | undefined;

function SelectedQualifications({ group, children }: {
  group: StrategyGroup;
  children: (read: QualificationReader) => ReactNode;
}) {
  const copies = new Map(group.versions.flatMap(({ copies }) => copies.map((copy) => [copyIdentity(copy), copy] as const)));
  const requestKey = JSON.stringify([...copies.keys()]);
  const state = useApi(async () => {
    const values = new Map<string, boolean | null>();
    for (const [key, { version, originKey }] of copies) {
      const result = await getStrategyLibraryQualification(version.library_strategy_id, version.version_id, originKey);
      values.set(key, result.kind === "ok" ? result.data.qualified : null);
    }
    return { kind: "ok", data: values };
  }, [requestKey]);
  const target = cardId(group);
  useEffect(() => {
    const card = document.getElementById(target);
    card?.scrollIntoView?.({ block: "start" });
    card?.focus();
  }, [target]);
  return children((copy) => {
    if (state.loading) return undefined;
    return state.kind === "ok" ? state.data.get(copyIdentity(copy)) ?? null : null;
  });
}

function qualificationLabel(value: boolean | null | undefined, forOrigin = false): string {
  if (value === undefined) return "Checking technical qualification…";
  if (value === null) return "Technical qualification unavailable";
  if (forOrigin) return value ? "qualified in this catalogue" : "not technically qualified in this catalogue";
  return value ? "technically qualified for compatibility preview" : "not technically qualified for compatibility execution";
}

export function StrategyLibraryPage() {
  const [refreshKey, setRefreshKey] = useState(0);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [market, setMarket] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const state = useStrategyCatalogue(refreshKey);
  const refresh = <button type="button" disabled={state.loading}
    onClick={() => setRefreshKey((previous) => previous + 1)}>Refresh catalogue</button>;
  // Loading and failure render inside the page root so they share its theme and region.
  if (state.loading) return <div className="page-stack strategy-library"><Loading />{refresh}</div>;
  if (state.kind !== "ok") return <div className="page-stack strategy-library"><ErrorMessage result={state} />{refresh}</div>;

  // Every origin and version stays reachable; one card per EA, no selection verdict.
  const { catalogue, deferred } = state.data;
  const { strategies, unavailable_origins: unavailableOrigins, partial } = catalogue;
  const sourceHealthUnknown = unavailableOrigins.some((origin) => origin.origin_key === null);
  const groups = groupCatalogue(strategies);
  const versions = groups.reduce((count, group) => count + group.versions.length, 0);
  const pending = groups.reduce((count, group) => count + group.pending.length, 0);
  const allMarkets = [...new Set(groups.flatMap((group) => group.markets))].sort();
  const filtering = search !== "" || status !== "" || market !== "";
  const visible = groups.filter((group) => matchesSearch(group, search.trim())
    && (status === "" || groupStatus(group) === status)
    && (market === "" || group.markets.includes(market)));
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
        <div className="library-filters" role="search">
          <input type="search" aria-label="Search EA" placeholder="Search EA" value={search}
            onChange={(event) => setSearch(event.target.value)} />
          <select aria-label="Status" value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="">All statuses</option>
            {(deferred ? SUMMARY_STATUSES : STATUSES).map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
          <select aria-label="Market" value={market} onChange={(event) => setMarket(event.target.value)}>
            <option value="">All markets</option>
            {allMarkets.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
          {filtering && <p role="status">Showing {visible.length} of {groups.length}</p>}
        </div>
        <div className="library-summary">
          <table aria-label="Strategy summary">
            <thead><tr>
              <th scope="col">Date</th><th scope="col">EA</th><th scope="col">Status</th><th scope="col">RUNs</th>
              <th scope="col">Markets</th><th scope="col">Final verdict</th><th scope="col">Versions</th>
            </tr></thead>
            <tbody>{visible.map((group) => <tr key={group.libraryStrategyId}>
              <td>{group.latestAtUtc === null ? "—" : <time dateTime={group.latestAtUtc}>{group.latestAtUtc.slice(0, 10)}</time>}</td>
              <td>{deferred ? <button type="button" className="library-open-entry"
                aria-expanded={selected === group.libraryStrategyId}
                onClick={() => setSelected(selected === group.libraryStrategyId ? null : group.libraryStrategyId)}>
                {groupTitle(group)}
              </button> : <a href={`#${cardId(group)}`}>{groupTitle(group)}</a>}</td>
              <td>{groupStatus(group)}</td>
              <td title="Pipeline RUNs that used this EA">{group.runCount === null ? "—" : group.runCount}</td>
              <td><Markets markets={group.markets} /></td>
              <td><FinalVerdicts group={group} /></td>
              <td>{group.versions.length}</td>
            </tr>)}</tbody>
          </table>
        </div>
        <div className="campaign-list">{visible.filter((group) => !deferred || selected === group.libraryStrategyId).map((group) => {
          const { head } = group;
          const renderCard = (readQualification: QualificationReader) => <section
            className="evidence-card library-entry" id={cardId(group)} key={group.libraryStrategyId}
            tabIndex={deferred ? -1 : undefined}>
            <header className="library-entry-heading">
              <p className="library-source">{group.hasPrimary ? "Primary catalogue" : "External catalogue"}</p>
              <h3>{groupTitle(group)}</h3>
              {head.authorship === "authored_draft" && <p>Source written; no published version or technical qualification.</p>}
              <p className="library-description">{head.description ?? "A human-confirmed library name and description are not available yet."}</p>
            </header>
            <dl className="library-identity">
              <div><dt>Library identity</dt><dd><code>{group.libraryStrategyId}</code></dd></div>
              {group.aliases.length > 0 && <div><dt>Other library identities</dt><dd>Also registered as {group.aliases.join(", ")}</dd></div>}
              {!group.hasPrimary && group.sources.length === 1 && group.sources[0].originKey !== null
                && <div><dt>External catalogue origin</dt><dd><code>{group.sources[0].originKey}</code></dd></div>}
              <div><dt>Original EA folder</dt><dd><code>{group.sources.find((source) => source.strategy.workspace_directory)?.strategy.workspace_directory ?? "Not recorded"}</code></dd></div>
            </dl>
            {group.versions.length > 0 ? <ul className="library-versions" aria-label={`${head.name ?? group.libraryStrategyId} versions`}>
              {group.versions.map(({ key, reference: defaultCopy, copies, sameSourceAs }) => {
                const reference = defaultCopy.originKey === null ? defaultCopy
                  : copies.find((copy) => readQualification(copy) === true) ?? defaultCopy;
                const qualified = readQualification(reference);
                const strategyId = reference.version.library_strategy_id;
                const versionId = reference.version.version_id;
                return <li className="library-version" key={key}>
                  <div className="library-version-heading">
                    <Link to={versionHref(strategyId, versionId, reference.originKey)}>Version {versionId}</Link>
                    <time dateTime={reference.version.created_at_utc}>{reference.version.created_at_utc}</time>
                  </div>
                  <p className={`library-qualification${qualified === true ? "" : " library-qualification-pending"}`}>
                    {qualificationLabel(qualified)}
                  </p>
                  {sameSourceAs !== null && <p className="library-copies">Same source as Version {sameSourceAs}</p>}
                  {copies.length > 1 && <p className="library-copies">Available in {copies.length} catalogues</p>}
                  <div className="library-export">
                    <span>Export folder</span> <code>{exportFolder(strategyId, versionId)}</code>
                    <a href={exportZipHref(strategyId, versionId, reference.originKey)} download>Download EA (.zip)</a>
                  </div>
                  <details className="library-evidence">
                    <summary>Source evidence</summary>
                    <p>source SHA-256 <code>{reference.version.source_sha256}</code></p>
                  </details>
                </li>;
              })}
            </ul> : <p className="library-no-version">No published version is available.</p>}
            {group.duplicatePending > 0 && <p className="library-copies">
              {group.duplicatePending} duplicate registration{group.duplicatePending === 1 ? "" : "s"} of a published source
            </p>}
            {group.sources.length > 1 && <details className="library-sources">
              <summary>Catalogues and RUNs ({group.sources.length})</summary>
              <ul>{group.sources.map(({ originKey, strategy }) => <li key={`${originKey ?? "primary"}:${strategy.library_strategy_id}`}>
                <strong>{originKey === null ? "Primary catalogue" : "RUN catalogue"}</strong>
                {originKey !== null && <code>{originKey}</code>}
                <ul>{strategy.versions.map((version) => <li key={version.version_id}>
                  <Link to={versionHref(strategy.library_strategy_id, version.version_id, originKey)}>Open in this catalogue</Link>
                  <span>{version.version_id}{version.subject_symbol ? ` · ${version.subject_symbol} ${version.subject_timeframe ?? ""}`.trimEnd() : ""}</span>
                  <span className={readQualification({ version, originKey }) === true ? "" : "library-qualification-pending"}>
                    {qualificationLabel(readQualification({ version, originKey }), true)}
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
          return deferred ? <SelectedQualifications group={group} key={group.libraryStrategyId}>
            {renderCard}
          </SelectedQualifications> : renderCard((copy) => copy.version.eligible_for_compatibility_execution);
        })}</div>
      </>}
    </section>
  </div>;
}
