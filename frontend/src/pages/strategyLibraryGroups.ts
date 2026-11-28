import type {
  StrategyLibraryPendingResponse,
  StrategyLibraryRunResponse,
  StrategyLibraryCatalogueEntry,
  StrategyLibraryCatalogueVersion,
} from "../api/types";

/** One catalogue's copy of a version. `originKey` null is the primary catalogue. */
export interface VersionCopy {
  originKey: string | null;
  version: StrategyLibraryCatalogueVersion;
}

/** One immutable version, merged across catalogues only when its content is identical. */
export interface VersionGroup {
  key: string;
  reference: VersionCopy;
  copies: VersionCopy[];
  /** An earlier version in this card publishing byte-identical source, if any. */
  sameSourceAs: string | null;
}

export interface CatalogueSource {
  originKey: string | null;
  strategy: StrategyLibraryCatalogueEntry;
}

export interface PendingItem {
  originKey: string | null;
  item: StrategyLibraryPendingResponse;
}

/** One final verdict a RUN reached, with its report link when a source serves it. */
/** Approved first, then positive-inconclusive (neither approval nor rejection), then rejected. */
const VERDICT_ORDER: Record<FinalVerdict["verdict"], number> = { approved: 0, positive_inconclusive: 1, rejected: 2 };

export interface FinalVerdict {
  market: string;
  verdict: "approved" | "rejected" | "positive_inconclusive";
  candidateId: string | null;
  source: string | null;
}

/** Every catalogue projection of one EA, shown as a single card. */
export interface StrategyGroup {
  libraryStrategyId: string;
  /** Other library identities merged here because they publish the same source. */
  aliases: string[];
  /** Latest recorded registration, version or pending timestamp; null when none exists. */
  latestAtUtc: string | null;
  head: StrategyLibraryCatalogueEntry;
  hasPrimary: boolean;
  sources: CatalogueSource[];
  versions: VersionGroup[];
  pending: PendingItem[];
  /** Unresolved registrations whose source is already published in this card. */
  duplicatePending: number;
  /** Distinct RUNs, or null when any catalogue copy could not report them. */
  runCount: number | null;
  markets: string[];
  finals: FinalVerdict[];
}

export type GroupStatus = "Qualified" | "Not qualified" | "Version available" | "Pending registration" | "Authored draft" | "No version";

function originOf(strategy: StrategyLibraryCatalogueEntry): string | null {
  // Only null/undefined denote primary, as before grouping existed.
  return strategy.origin_key ?? null;
}

/** Identity plus content: a version identity reported with different bytes stays separate. */
function contentKey(version: StrategyLibraryCatalogueVersion): string {
  return [version.version_id, version.manifest_sha256, version.source_sha256].join("|");
}

/** The copy a reader acts on: primary first, then a qualified copy, then the first seen. */
function chooseReference(copies: VersionCopy[]): VersionCopy {
  return copies.find((copy) => copy.originKey === null)
    ?? copies.find((copy) => copy.version.eligible_for_compatibility_execution)
    ?? copies[0];
}

function isTimestamp(stamp: unknown): stamp is string {
  return typeof stamp === "string" && !Number.isNaN(Date.parse(stamp));
}

/** Newest recorded timestamp across every catalogue copy; never invents a date. */
function latestTimestamp(sources: CatalogueSource[]): string | null {
  const stamps = sources.flatMap(({ strategy }) => [
    strategy.created_at_utc,
    ...strategy.versions.map((version) => version.created_at_utc),
    ...strategy.pending_registrations.map((item) => item.created_at_utc),
  ]).filter(isTimestamp);
  if (stamps.length === 0) return null;
  return stamps.reduce((latest, stamp) => (Date.parse(stamp) > Date.parse(latest) ? stamp : latest));
}

/** Oldest version timestamp, used to pick the identity a merged card is shown under. */
function earliestVersion(sources: CatalogueSource[]): number {
  const stamps = sources.flatMap(({ strategy }) => strategy.versions.map((v) => v.created_at_utc))
    .filter(isTimestamp).map((stamp) => Date.parse(stamp));
  return stamps.length === 0 ? Number.POSITIVE_INFINITY : Math.min(...stamps);
}

/** Newest first; undated groups keep their returned order at the end. */
function byNewest(left: StrategyGroup, right: StrategyGroup): number {
  if (left.latestAtUtc === null || right.latestAtUtc === null) {
    return (left.latestAtUtc === null ? 1 : 0) - (right.latestAtUtc === null ? 1 : 0);
  }
  return Date.parse(right.latestAtUtc) - Date.parse(left.latestAtUtc);
}

/** A summary label derived only from the copies a reader would act on. */
export function groupStatus(group: StrategyGroup): GroupStatus {
  if (group.versions.some(({ reference }) => reference.version.eligible_for_compatibility_execution)) return "Qualified";
  if (group.versions.some(({ reference }) => reference.version.eligible_for_compatibility_execution === undefined)) return "Version available";
  if (group.versions.length > 0) return "Not qualified";
  if (group.pending.length > 0) return "Pending registration";
  if (group.head.authorship === "authored_draft") return "Authored draft";
  return "No version";
}

export function marketLabel(run: Pick<StrategyLibraryRunResponse, "symbol" | "timeframe">): string | null {
  if (!run.symbol) return null;
  return run.timeframe ? `${run.symbol}·${run.timeframe}` : run.symbol;
}

/** Library identities that are one EA: same source bytes, or the same confirmed name.
 *
 * A name is human-confirmed publication metadata, so a later revision published
 * from another design (each design gets its own library identity) joins its EA. */
function mergeBySource(byId: Map<string, CatalogueSource[]>): string[][] {
  const ids = [...byId.keys()];
  const parent = new Map(ids.map((id) => [id, id]));
  const find = (id: string): string => {
    let root = id;
    while (parent.get(root) !== root) root = parent.get(root) as string;
    parent.set(id, root);
    return root;
  };
  const published = new Map<string, string>();
  for (const [id, sources] of byId) {
    for (const { strategy } of sources) {
      for (const version of strategy.versions) {
        const owner = published.get(version.source_sha256);
        if (owner === undefined) published.set(version.source_sha256, id);
        else parent.set(find(id), find(owner));
      }
    }
  }
  const named = new Map<string, string>();
  for (const [id, sources] of byId) {
    for (const { strategy } of sources) {
      if (strategy.name === null) continue;
      const owner = named.get(strategy.name);
      if (owner === undefined) named.set(strategy.name, id);
      else parent.set(find(id), find(owner));
    }
  }
  for (const [id, sources] of byId) {
    for (const { strategy } of sources) {
      for (const item of strategy.pending_registrations) {
        const owner = published.get(item.authored_source_sha256);
        if (owner !== undefined) parent.set(find(id), find(owner));
      }
    }
  }
  const clusters = new Map<string, string[]>();
  for (const id of ids) {
    const root = find(id);
    clusters.set(root, [...(clusters.get(root) ?? []), id]);
  }
  return [...clusters.values()];
}

function buildGroup(members: string[], byId: Map<string, CatalogueSource[]>): StrategyGroup {
  // The card is shown under the identity that published first; the rest are aliases.
  const ordered = [...members].sort((left, right) =>
    earliestVersion(byId.get(left) ?? []) - earliestVersion(byId.get(right) ?? []));
  const libraryStrategyId = ordered[0];
  const unordered = ordered.flatMap((id) => byId.get(id) ?? []);
  // Primary catalogue first, then RUN catalogues in their returned order.
  const sources = [...unordered.filter((s) => s.originKey === null),
    ...unordered.filter((s) => s.originKey !== null)];
  const head = (byId.get(libraryStrategyId) ?? []).find((s) => s.strategy.name !== null)?.strategy
    ?? sources.find((s) => s.strategy.name !== null)?.strategy ?? sources[0].strategy;
  const versionsByKey = new Map<string, VersionCopy[]>();
  for (const { originKey, strategy } of sources) {
    for (const version of strategy.versions) {
      const copies = versionsByKey.get(contentKey(version)) ?? [];
      copies.push({ originKey, version });
      versionsByKey.set(contentKey(version), copies);
    }
  }
  const firstBySource = new Map<string, string>();
  const versions = [...versionsByKey.entries()].map(([key, copies]) => {
    const reference = chooseReference(copies);
    const earlier = firstBySource.get(reference.version.source_sha256) ?? null;
    if (earlier === null) firstBySource.set(reference.version.source_sha256, reference.version.version_id);
    return { key, reference, copies, sameSourceAs: earlier };
  });
  const shownIds = new Set(versions.flatMap((group) => group.copies.map(({ version }) => version.version_id)));
  const publishedSources = new Set(versions.map((group) => group.reference.version.source_sha256));
  let duplicatePending = 0;
  const pending: PendingItem[] = [];
  for (const { originKey, strategy } of sources) {
    for (const item of strategy.pending_registrations) {
      // A registration the backend resolved to a shown version is history.
      if (item.resolved_version_id !== null && shownIds.has(item.resolved_version_id)) continue;
      if (publishedSources.has(item.authored_source_sha256)) {
        duplicatePending += 1;
        continue;
      }
      pending.push({ originKey, item });
    }
  }
  const runsKnown = sources.every(({ strategy }) => Array.isArray(strategy.runs));
  // One RUN per catalogue and campaign; an alias reporting its completed verdict wins.
  const runsByKey = new Map<string, StrategyLibraryRunResponse>();
  for (const { originKey, strategy } of sources) {
    for (const run of strategy.runs ?? []) {
      const key = `${originKey ?? "primary"}|${run.campaign_id}`;
      const known = runsByKey.get(key);
      if (known === undefined || (known.final_verdict === null && run.final_verdict !== null)) {
        runsByKey.set(key, run);
      }
    }
  }
  const markets = new Set<string>();
  const finals: FinalVerdict[] = [];
  for (const run of runsByKey.values()) {
    const market = marketLabel(run);
    if (market !== null) markets.add(market);
    if (run.final_verdict !== null) {
      finals.push({ market: market ?? run.campaign_id, verdict: run.final_verdict,
        candidateId: run.candidate_id, source: run.final_results_source });
    }
  }
  finals.sort((left, right) => VERDICT_ORDER[left.verdict] - VERDICT_ORDER[right.verdict]
    || left.market.localeCompare(right.market));
  return {
    libraryStrategyId, aliases: ordered.slice(1).sort(), latestAtUtc: latestTimestamp(sources), head,
    hasPrimary: sources.some((s) => s.originKey === null), sources, versions, pending, duplicatePending,
    runCount: runsKnown ? runsByKey.size : null, markets: [...markets].sort(), finals,
  };
}

/** Groups the catalogue into one card per EA, newest first (stable for equal or missing dates). */
export function groupCatalogue(strategies: StrategyLibraryCatalogueEntry[]): StrategyGroup[] {
  const byId = new Map<string, CatalogueSource[]>();
  for (const strategy of strategies) {
    const sources = byId.get(strategy.library_strategy_id) ?? [];
    sources.push({ originKey: originOf(strategy), strategy });
    byId.set(strategy.library_strategy_id, sources);
  }
  return mergeBySource(byId).map((members) => buildGroup(members, byId)).sort(byNewest);
}
