import { apiFetch, type ApiResult, type BodyGuard } from "./client";
import {
  hasStrategyLibraryEvaluationLinkIdentityMismatch,
  isArrayOf,
  isStrategyLibraryReusePreviewResponse,
  isStrategyLibraryVersionDetailResponse,
  isStrategyLibraryStrategyResponse,
} from "./guards";
import type {
  StrategyLibraryReusePreviewRequest,
  StrategyLibraryReusePreviewResponse,
  StrategyLibraryStrategyResponse,
  StrategyLibraryVersionDetailResponse,
} from "./types";

export function getStrategyLibrary(): Promise<ApiResult<StrategyLibraryStrategyResponse[]>> {
  return apiFetch("/strategy-library", undefined, isArrayOf(isStrategyLibraryStrategyResponse));
}

export async function getStrategyLibraryVersion(
  strategyId: string,
  versionId: string,
): Promise<ApiResult<StrategyLibraryVersionDetailResponse>> {
  let evaluationLinkIdentityMismatch = false;
  const matchesRequestedVersion: BodyGuard<StrategyLibraryVersionDetailResponse> =
    (value): value is StrategyLibraryVersionDetailResponse => {
      evaluationLinkIdentityMismatch = hasStrategyLibraryEvaluationLinkIdentityMismatch(value);
      return isStrategyLibraryVersionDetailResponse(value) &&
        value.strategy.library_strategy_id === strategyId &&
        value.version.library_strategy_id === strategyId && value.version.version_id === versionId;
    };
  const result = await apiFetch(
    `/strategy-library/${encodeURIComponent(strategyId)}/versions/${encodeURIComponent(versionId)}`,
    undefined,
    matchesRequestedVersion,
  );
  if (evaluationLinkIdentityMismatch && result.kind === "backendError" &&
    result.message === "Invalid response body") {
    return { ...result, message: "Evaluation link identity is inconsistent with the selected version." };
  }
  return result;
}

export function previewStrategyLibraryReuse(
  strategyId: string,
  versionId: string,
  manifestSha256: string,
  request: StrategyLibraryReusePreviewRequest,
): Promise<ApiResult<StrategyLibraryReusePreviewResponse>> {
  const query = new URLSearchParams({
    expected_manifest_sha256: manifestSha256,
    symbol: request.symbol,
    timeframe: request.timeframe,
    direction: request.direction,
    profile_id: String(request.profile_id),
    requested_capital: String(request.requested_capital),
    inputs_json: request.inputs_json,
    evaluation_windows_json: request.evaluation_windows_json,
  });
  const matchesRequestedSelection: BodyGuard<StrategyLibraryReusePreviewResponse> =
    (value): value is StrategyLibraryReusePreviewResponse =>
    isStrategyLibraryReusePreviewResponse(value) && value.version_id === versionId &&
    value.library_strategy_id === strategyId && value.manifest_sha256 === manifestSha256;
  return apiFetch(
    `/strategy-library/${encodeURIComponent(strategyId)}/versions/${encodeURIComponent(versionId)}/reuse-preview?${query.toString()}`,
    undefined,
    matchesRequestedSelection,
  );
}
