import { describe, expect, it, vi } from "vitest";
import { getFinalResult, getFinalResults } from "./finalResults";

describe("final-results API", () => {
  it("encodes catalogue filters and accepts the backend list contract", async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify({ items: [], total: 4, counters: { approved: 2, rejected: 2, total: 4 }, asset_counts: [], limit: 25, offset: 0 }), { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    await expect(getFinalResults({ verdict: "approved", symbol: "EUR/USD", search: "mean rev", offset: 0 })).resolves.toMatchObject({ kind: "ok" });
    expect(fetch).toHaveBeenCalledWith("/api/final-results?verdict=approved&symbol=EUR%2FUSD&search=mean+rev&offset=0", undefined);
  });

  it("turns malformed 2xx bodies into a localized backend error", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ items: [{}] }), { status: 200 }));
    await expect(getFinalResults({})).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("rejects a null campaign_id in a final-results 2xx body", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ items: [{ candidate_id: "cand", campaign_id: null, verdict: "approved", completion: "complete", evidence_integrity: "verified", final_oos_recorded_at_utc: "2026-01-01", strategy_id: "design", strategy_version: 1, symbol: "EURUSD", timeframe: "H1", total_net_profit: 1, profit_factor: null, return_to_max_drawdown: null, max_drawdown: null, max_drawdown_percent: null, total_trades: 1 }], total: 1, counters: { approved: 1, rejected: 0, total: 1 }, asset_counts: [], limit: 25, offset: 0 }), { status: 200 }));
    await expect(getFinalResults({})).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("guards final-result detail bodies", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ candidate_id: "c" }), { status: 200 }));
    await expect(getFinalResult("c")).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });
});
