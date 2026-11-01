import type {
  StrategyLibraryPendingResponse,
  StrategyLibraryStrategyResponse,
  StrategyLibraryVersionResponse,
} from "../api/types";

/** One catalogue's copy of a version. `originKey` null is the primary catalogue. */
export interface VersionCopy {
  originKey: string | null;
  version: StrategyLibraryVersionResponse;
}

/** One immutable version, merged across catalogues only when its content is identical. */
export interface VersionGroup {
  key: string;
  reference: VersionCopy;
  copies: VersionCopy[];
}

export interface CatalogueSource {
  originKey: string | null;
  strategy: StrategyLibraryStrategyResponse;
}

export interface PendingItem {
  originKey: string | null;
  item: StrategyLibraryPendingResponse;
}

/** Every catalogue projection of one library strategy, shown as a single card. */
export interface StrategyGroup {
  libraryStrategyId: string;
  /** Latest recorded registration, version or pending timestamp; null when none exists. */
  latestAtUtc: string | null;
  head: StrategyLibraryStrategyResponse;
  hasPrimary: boolean;
  sources: CatalogueSource[];
  versions: VersionGroup[];
  pending: PendingItem[];
}

function originOf(strategy: StrategyLibraryStrategyResponse): string | null {
  // Only null/undefined denote primary, as before grouping existed.
  return strategy.origin_key ?? null;
}

/** Identity plus content: a version identity reported with different bytes stays separate. */
function contentKey(version: StrategyLibraryVersionResponse): string {
  return [version.version_id, version.manifest_sha256, version.source_sha256].join("|");
}

/** The copy a reader acts on: primary first, then a qualified copy, then the first seen. */
function chooseReference(copies: VersionCopy[]): VersionCopy {
  return copies.find((copy) => copy.originKey === null)
    ?? copies.find((copy) => copy.version.eligible_for_compatibility_execution)
    ?? copies[0];
}

/** A pending registration is history once the backend resolved it to a version shown here. */
function isResolved(item: StrategyLibraryPendingResponse, versions: VersionGroup[]): boolean {
  return item.resolved_version_id !== null && versions.some((group) =>
    group.copies.some(({ version }) => version.version_id === item.resolved_version_id));
}

/** Newest recorded timestamp across every catalogue copy; never invents a date. */
function latestTimestamp(sources: CatalogueSource[]): string | null {
  const stamps = sources.flatMap(({ strategy }) => [
    strategy.created_at_utc,
    ...strategy.versions.map((version) => version.created_at_utc),
    ...strategy.pending_registrations.map((item) => item.created_at_utc),
  ]).filter((stamp): stamp is string => typeof stamp === "string" && !Number.isNaN(Date.parse(stamp)));
  if (stamps.length === 0) return null;
  return stamps.reduce((latest, stamp) => (Date.parse(stamp) > Date.parse(latest) ? stamp : latest));
}

/** Newest first; undated groups keep their returned order at the end. */
function byNewest(left: StrategyGroup, right: StrategyGroup): number {
  if (left.latestAtUtc === null || right.latestAtUtc === null) {
    return (left.latestAtUtc === null ? 1 : 0) - (right.latestAtUtc === null ? 1 : 0);
  }
  return Date.parse(right.latestAtUtc) - Date.parse(left.latestAtUtc);
}

export type GroupStatus = "Qualified" | "Not qualified" | "Pending registration" | "Authored draft" | "No version";

/** A summary label derived only from the copies a reader would act on. */
export function groupStatus(group: StrategyGroup): GroupStatus {
  if (group.versions.some(({ reference }) => reference.version.eligible_for_compatibility_execution)) return "Qualified";
  if (group.versions.length > 0) return "Not qualified";
  if (group.pending.length > 0) return "Pending registration";
  if (group.head.authorship === "authored_draft") return "Authored draft";
  return "No version";
}

/** Groups the catalogue by library identity, newest first (stable for equal or missing dates). */
export function groupCatalogue(strategies: StrategyLibraryStrategyResponse[]): StrategyGroup[] {
  const byId = new Map<string, CatalogueSource[]>();
  for (const strategy of strategies) {
    const sources = byId.get(strategy.library_strategy_id) ?? [];
    sources.push({ originKey: originOf(strategy), strategy });
    byId.set(strategy.library_strategy_id, sources);
  }
  return [...byId.entries()].map(([libraryStrategyId, unordered]) => {
    // Primary catalogue first, then RUN catalogues in their returned order.
    const sources = [...unordered.filter((s) => s.originKey === null),
      ...unordered.filter((s) => s.originKey !== null)];
    const head = sources.find((s) => s.strategy.name !== null)?.strategy ?? sources[0].strategy;
    const versionsByKey = new Map<string, VersionCopy[]>();
    for (const { originKey, strategy } of sources) {
      for (const version of strategy.versions) {
        const copies = versionsByKey.get(contentKey(version)) ?? [];
        copies.push({ originKey, version });
        versionsByKey.set(contentKey(version), copies);
      }
    }
    const versions = [...versionsByKey.entries()].map(([key, copies]) => (
      { key, reference: chooseReference(copies), copies }));
    const pending = sources.flatMap(({ originKey, strategy }) => strategy.pending_registrations
      .filter((item) => !isResolved(item, versions))
      .map((item) => ({ originKey, item })));
    return {
      libraryStrategyId, latestAtUtc: latestTimestamp(sources), head,
      hasPrimary: sources.some((s) => s.originKey === null), sources, versions, pending,
    };
  }).sort(byNewest);
}
