import { useEffect, useState } from "react";
import type { ApiResult } from "./client";
import { getCampaign, getCampaignCandidates, getCampaigns } from "./campaigns";
import { getPackageAudits, getPackages } from "./packages";
import { getAuditResults } from "./audits";
import { getCandidate } from "./candidates";
import type {
  ApprovedPackageResponse,
  AuditResultResponse,
  CampaignResponse,
  CandidateDetailResponse,
  CandidateResponse,
} from "./types";

/** `loading: true` while the fetch is in flight; once resolved, the
 * discriminated `ApiResult<T>` fields are spread alongside
 * `loading: false` so a view narrows with a single `if (state.loading)`
 * check followed by a `state.kind` switch. */
export type ApiState<T> = { loading: true } | ({ loading: false } & ApiResult<T>);

export function useApi<T>(fetcher: () => Promise<ApiResult<T>>, deps: unknown[]): ApiState<T> {
  const [state, setState] = useState<ApiState<T>>({ loading: true });

  // `deps` is the caller-supplied reactive dependency array; `fetcher` is
  // intentionally excluded since callers pass a fresh closure each render.
  // oxlint cannot statically verify a dependency array referenced by
  // variable rather than an inline array literal, so both diagnostics below
  // are expected and suppressed deliberately (not silencing a real bug).
  // oxlint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => {
    let cancelled = false;
    setState({ loading: true });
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

export function useAuditResults(): ApiState<AuditResultResponse[]> {
  return useApi(() => getAuditResults(), []);
}
