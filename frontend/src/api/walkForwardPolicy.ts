import { apiFetch, type ApiResult } from "./client";

export interface TrueWalkForwardConfig {
  mode: string;
  n_windows: number;
  train_days: number;
  validation_days: number;
  step_days: number;
  min_trades_per_forward_window: number;
  min_profitable_fold_fraction: number;
  max_fold_profit_share: number;
  funnel_stage: boolean;
}

export interface WalkForwardPolicy {
  policy_version: string;
  true_walk_forward?: { config: TrueWalkForwardConfig | null; reason: string | null };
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
  if (!["n_folds", "min_fold_days", "min_trades_per_fold", "min_profitable_fold_fraction",
    "max_fold_profit_share"].every((key) => typeof fields[key] === "number" && Number.isFinite(fields[key]))) return false;
  if (!("true_walk_forward" in item)) return true;
  const recommendation = item.true_walk_forward;
  if (!recommendation || typeof recommendation !== "object" || Array.isArray(recommendation)) return false;
  const truePolicy = recommendation as Record<string, unknown>;
  if (truePolicy.config === null) return typeof truePolicy.reason === "string" && truePolicy.reason.length > 0;
  if (truePolicy.reason !== null || !truePolicy.config || typeof truePolicy.config !== "object" || Array.isArray(truePolicy.config)) return false;
  const config = truePolicy.config as Record<string, unknown>;
  return typeof config.mode === "string" && typeof config.funnel_stage === "boolean" &&
    ["n_windows", "train_days", "validation_days", "step_days", "min_trades_per_forward_window",
      "min_profitable_fold_fraction", "max_fold_profit_share"].every((key) =>
      typeof config[key] === "number" && Number.isFinite(config[key]));
}

export function getWalkForwardPolicy(timeframe: string, trainStart: string, oosStart: string): Promise<ApiResult<WalkForwardPolicy>> {
  const params = new URLSearchParams({ timeframe, train_start: trainStart, train_end: oosStart });
  return apiFetch(`/walk-forward-policy?${params}`, undefined, isPolicy);
}
