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

  useEffect(() => {
    let cancelled = false;
    setState({ loading: true });
    fetcher().then((result) => {
      if (!cancelled) {
        setState({ loading: false, ...result });
      }
    });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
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

export function usePackageAudits(approvedPackageId: number): ApiState<AuditResultResponse[]> {
  return useApi(() => getPackageAudits(approvedPackageId), [approvedPackageId]);
}

export function useAuditResults(): ApiState<AuditResultResponse[]> {
  return useApi(() => getAuditResults(), []);
}
