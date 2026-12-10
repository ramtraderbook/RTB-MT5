import { describe, expect, it, vi } from "vitest";
import { getWalkForwardPolicy } from "./walkForwardPolicy";

const classic = { policy_version: "v1", walk_forward: { n_folds: 5, min_fold_days: 230,
  min_trades_per_fold: 10, min_profitable_fold_fraction: 0.66, max_fold_profit_share: 0.45 } };
const config = { mode: "ANCHORED", n_windows: 4, train_days: 545, validation_days: 182,
  step_days: 182, min_trades_per_forward_window: 10, min_profitable_fold_fraction: 0.75,
  max_fold_profit_share: 0.5, funnel_stage: true };

async function request(body: unknown) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body))));
  return getWalkForwardPolicy("H1", "2020-01-01", "2025-01-01");
}

describe("walk-forward policy response", () => {
  it("accepts classic-only responses and valid additive recommendations", async () => {
    for (const body of [classic, { ...classic, true_walk_forward: { config, reason: null } },
      { ...classic, true_walk_forward: { config: null, reason: "timeframe not supported" } }]) {
      expect((await request(body)).kind).toBe("ok");
    }
  });
  it.each([null, [], {}, { config: null, reason: null }, { config: null, reason: 7 },
    { config, reason: "unexpected" }, { config: { ...config, funnel_stage: "true" }, reason: null },
    { config: { ...config, n_windows: "4" }, reason: null },
    { config: { ...config, mode: null }, reason: null }])("rejects malformed recommendation %j", async (value) => {
    expect(await request({ ...classic, true_walk_forward: value })).toEqual({
      kind: "backendError", status: 0, message: "Invalid response body",
    });
  });
});
