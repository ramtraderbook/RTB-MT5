import { apiFetch, type ApiResult } from "./client";

export interface WalkForwardPolicy {
  policy_version: string;
  walk_forward: {
    n_folds: number;
    min_fold_days: number;
    min_trades_per_fold: number;
    min_profitable_fold_fraction: number;
    max_fold_profit_share: number;
  };
}

function isPolicy(value: unknown): value is WalkForwardPolicy {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const item = value as Record<string, unknown>;
  if (typeof item.policy_version !== "string" || !item.walk_forward ||
      typeof item.walk_forward !== "object" || Array.isArray(item.walk_forward)) return false;
  const fields = item.walk_forward as Record<string, unknown>;
  return ["n_folds", "min_fold_days", "min_trades_per_fold", "min_profitable_fold_fraction",
    "max_fold_profit_share"].every((key) => typeof fields[key] === "number" && Number.isFinite(fields[key]));
}

export function getWalkForwardPolicy(timeframe: string, trainStart: string, oosStart: string): Promise<ApiResult<WalkForwardPolicy>> {
  const params = new URLSearchParams({ timeframe, train_start: trainStart, train_end: oosStart });
  return apiFetch(`/walk-forward-policy?${params}`, undefined, isPolicy);
}
