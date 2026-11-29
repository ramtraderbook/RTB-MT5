import { useEffect, useState } from "react";
import type { ApiResult } from "./client";
import {
  getCampaign,
  getCampaignCandidates,
  getCampaignComparison,
  getCampaigns,
  getDesignDossier,
} from "./campaigns";
import { getPackageAudits, getPackages } from "./packages";
import { getAuditResults } from "./audits";
import { getCandidate, getCandidateDossier, getMonteCarloVisualization } from "./candidates";
import { getReports } from "./reports";
import { getResearchBinding } from "./research";
import { getStrategyLibrary, getStrategyLibraryVersion } from "./strategyLibrary";
import {
  getFinalResult,
  getFinalResultSourceDetail,
  getFinalResults,
  getFinalResultsReport,
  type FinalResultsQuery,
} from "./finalResults";
import type {
  ApprovedPackageResponse,
  AuditResultResponse,
  CampaignResponse,
  CampaignComparisonResponse,
  CandidateDossierResponse,
  CandidateDetailResponse,
  CandidateResponse,
  MonteCarloVisualizationResponse,
  DesignDossierResponse,
  ReportResponse,
  ResearchBindingResponse,
  FinalResultDetailResponse,
  FinalResultListResponse,
  FinalResultReportResponse,
  StrategyLibraryCatalogueResponse,
  StrategyLibraryStrategyResponse,
  StrategyLibraryVersionDetailResponse,
} from "./types";

/** `loading: true` while the fetch is in flight; once resolved, the
 * discriminated `ApiResult<T>` fields are spread alongside
 * `loading: false` so a view narrows with a single `if (state.loading)`
 * check followed by a `state.kind` switch. */
export type ApiState<T> = { loading: true } | ({ loading: false } & ApiResult<T>);

/** Element-wise `Object.is`, the same comparison React applies to a
 * dependency array — so the in-render reset below fires on exactly the
 * changes that re-run the effect, never on more and never on fewer. */
function depsChanged(previous: unknown[], next: unknown[]): boolean {
  if (previous.length !== next.length) return true;
  return previous.some((value, index) => !Object.is(value, next[index]));
}

export function useApi<T>(fetcher: () => Promise<ApiResult<T>>, deps: unknown[]): ApiState<T> {
  const [state, setState] = useState<ApiState<T>>({ loading: true });

  // `phase-8-round2`: resetting to `loading` inside the effect was one
  // render too late. Passive effects run AFTER the commit, so when a caller
  // changed its input (e.g. `useCandidate("cand-1")` -> `useCandidate("cand-2")`
  // as the route param changes on a kept-mounted page), React rendered and
  // could paint a frame holding the PREVIOUS resource's `{ kind: "ok", data }`
  // under the new id before the effect fired. The cancellation flag does not
  // help: it only stops a stale setState, it cannot un-display data already
  // committed. Invalidate in render instead, so the very first render after
  // an input change is already `loading` and no view ever shows one
  // resource's data under another's identity.
  const [syncedDeps, setSyncedDeps] = useState(deps);
  if (depsChanged(syncedDeps, deps)) {
    setSyncedDeps(deps);
    setState({ loading: true });
  }

  // `deps` is the caller-supplied reactive dependency array; `fetcher` is
  // intentionally excluded since callers pass a fresh closure each render.
  // oxlint cannot statically verify a dependency array referenced by
  // variable rather than an inline array literal, so both diagnostics below
  // are expected and suppressed deliberately (not silencing a real bug).
  // oxlint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => {
    // No `setState({ loading: true })` here: the in-render reset above
    // already covers every dependency change that re-runs this effect, and
    // the initial state is `loading` on mount. Re-setting it here would only
    // add a redundant render pass.
    let cancelled = false;
    fetcher()
      .then((result) => {
        if (!cancelled) {
          setState({ loading: false, ...result });
        }
      })
      .catch(() => {
        // `apiFetch` is contractually never supposed to reject, but if a
        // fetcher ever does (a bug, or a future caller that bypasses
        // `apiFetch`), this hook must not be left in perpetual `loading`
        // forever — surface it as a backend error instead.
        if (!cancelled) {
          setState({ loading: false, kind: "backendError", status: 0, message: "Unexpected error" });
        }
      });
    return () => {
      cancelled = true;
    };
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return state;
}

export function useCampaigns(): ApiState<CampaignResponse[]> {
  return useApi(() => getCampaigns(), []);
}

export function useCampaign(campaignId: string): ApiState<CampaignResponse> {
  return useApi(() => getCampaign(campaignId), [campaignId]);
}

export function useCandidates(campaignId: string): ApiState<CandidateResponse[]> {
  return useApi(() => getCampaignCandidates(campaignId), [campaignId]);
}

export function useCandidate(candidateId: string): ApiState<CandidateDetailResponse> {
  return useApi(() => getCandidate(candidateId), [candidateId]);
}

export function useCandidateDossier(candidateId: string): ApiState<CandidateDossierResponse> {
  return useApi(() => getCandidateDossier(candidateId), [candidateId]);
}

export function useMonteCarloVisualization(
  candidateId: string,
): ApiState<MonteCarloVisualizationResponse> {
  return useApi(() => getMonteCarloVisualization(candidateId), [candidateId]);
}

export function useDesignDossier(designId: string): ApiState<DesignDossierResponse> {
  return useApi(() => getDesignDossier(designId), [designId]);
}

export function useCampaignComparison(
  campaignId: string,
): ApiState<CampaignComparisonResponse> {
  return useApi(() => getCampaignComparison(campaignId), [campaignId]);
}

export function usePackages(): ApiState<ApprovedPackageResponse[]> {
  return useApi(() => getPackages(), []);
}

/** `approvedPackageId: null` means the route param failed to parse as a
 * number — the fetcher short-circuits to an inert resolved result instead
 * of issuing a request like `/approved-packages/NaN/audits`; the caller is
 * expected to render a distinct "invalid id" state before trusting this
 * hook's `ApiState` at all (fix for the NaN-route-param guard). */
export function usePackageAudits(approvedPackageId: number | null): ApiState<AuditResultResponse[]> {
  return useApi(
    () =>
      approvedPackageId === null
        ? Promise.resolve<ApiResult<AuditResultResponse[]>>({ kind: "ok", data: [] })
        : getPackageAudits(approvedPackageId),
    [approvedPackageId],
  );
}

export function useReports(): ApiState<ReportResponse[]> {
  return useApi(() => getReports(), []);
}

export function useResearchBinding(): ApiState<ResearchBindingResponse> {
  return useApi(() => getResearchBinding(), []);
}

export function useStrategyLibrary(): ApiState<StrategyLibraryStrategyResponse[]> {
  return useApi(() => getStrategyLibrary(), []);
}

/** The canonical catalogue envelope, including the origins that could not be
 * read. This is a SEPARATE hook rather than a change to `useStrategyLibrary`:
 * the structured contract is a different shape, and the page that consumes it
 * switches over by name instead of every existing caller changing at once. */
function useLibraryFocusRevision(): number {
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const refresh = () => setRevision((previous) => previous + 1);
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, []);
  return revision;
}

export function useStrategyCatalogue(refreshKey = 0): ApiState<StrategyLibraryCatalogueResponse> {
  const focusRevision = useLibraryFocusRevision();
  return useApi(() => getStrategyLibrary({ includeSources: true }), [refreshKey, focusRevision]);
}

export function useStrategyLibraryVersion(
  strategyId: string,
  versionId: string,
  originKey?: string | null,
  refreshKey = 0,
): ApiState<StrategyLibraryVersionDetailResponse> {
  const focusRevision = useLibraryFocusRevision();
  // `originKey` is in the dependency array because it is part of the request
  // IDENTITY: without it, switching origin would keep rendering the previous
  // origin's version under the new selector.
  return useApi(
    () => getStrategyLibraryVersion(strategyId, versionId, originKey),
    [strategyId, versionId, originKey, refreshKey, focusRevision],
  );
}

export function useAuditResults(): ApiState<AuditResultResponse[]> {
  return useApi(() => getAuditResults(), []);
}

export function useFinalResults(query: FinalResultsQuery): ApiState<FinalResultListResponse> {
  const key = JSON.stringify(query);
  return useApi(() => getFinalResults(query), [key]);
}

/** The multi-source catalogue the React list renders. Keyed on the serialized
 * query like `useFinalResults`, so a filter or offset change is one fetch. */
export function useFinalResultsReport(query: FinalResultsQuery): ApiState<FinalResultReportResponse> {
  const key = JSON.stringify(query);
  return useApi(() => getFinalResultsReport(query), [key]);
}

export function useFinalResult(candidateId: string): ApiState<FinalResultDetailResponse> {
  return useApi(() => getFinalResult(candidateId), [candidateId]);
}

/** Typed detail of ONE declared source. The source id is a dependency, not a
 * decoration: switching source for the same candidate id is a new read. */
export function useFinalResultSourceDetail(
  sourceId: string,
  candidateId: string,
): ApiState<FinalResultDetailResponse> {
  return useApi(() => getFinalResultSourceDetail(sourceId, candidateId), [sourceId, candidateId]);
}

/** The candidate dossier exists ONLY for the operational database.
 *
 * `enabled: false` resolves to `data: null` WITHOUT issuing a request, so a
 * non-operational source never reaches the operational-only dossier or
 * Monte-Carlo endpoints. The hook is still called unconditionally on every
 * render -- only the fetcher is conditional -- which keeps hook order stable
 * while a route param changes.
 */
export function useOperationalCandidateDossier(
  candidateId: string,
  enabled: boolean,
): ApiState<CandidateDossierResponse | null> {
  return useApi(
    () =>
      enabled
        ? getCandidateDossier(candidateId)
        : Promise.resolve<ApiResult<CandidateDossierResponse | null>>({ kind: "ok", data: null }),
    [candidateId, enabled],
  );
}
