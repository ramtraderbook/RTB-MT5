import { describe, expect, it, vi } from "vitest";
import {
  finalResultDetailPath,
  finalResultsReportHref,
  getFinalResult,
  getFinalResultSourceDetail,
  getFinalResults,
  getFinalResultsReport,
} from "./finalResults";

function detailBody(overrides: Record<string, unknown> = {}) {
  return {
    candidate_id: "cand",
    campaign_id: "camp",
    verdict: "approved",
    completion: "complete",
    evidence_integrity: "verified",
    final_oos_recorded_at_utc: "2026-01-01T00:00:00Z",
    strategy_id: "design",
    strategy_version: 2,
    symbol: "EURUSD",
    timeframe: "H1",
    total_net_profit: 15,
    profit_factor: null,
    return_to_max_drawdown: null,
    max_drawdown: null,
    max_drawdown_percent: null,
    total_trades: 3,
    final_oos_metrics: null,
    artifacts: { approved_package: { available: false }, final_oos_metrics: { available: false } },
    ...overrides,
  };
}

function catalogueBody() {
  return {
    items: [{
      candidate_id: "cand",
      campaign_id: "camp",
      verdict: "approved",
      symbol: "EURUSD",
      timeframe: "H1",
      strategy_id: "design",
      display_name: "Design",
      design_id: "design-1",
      completed_at_utc: "2026-01-01T00:00:00Z",
      metrics: {
        total_net_profit: 15,
        return_to_max_drawdown: null,
        max_drawdown: null,
        max_drawdown_percent: null,
        profit_factor: null,
        total_trades: 3,
      },
      source: { id: "operational", label: "Operational database", campaign_id: null },
      result_key: "operational:cand",
      detail_url: "/final-results-report/sources/operational/cand",
    }],
    total: 1,
    counters: { approved: 1, rejected: 0, total: 1 },
    groups: [{ symbol: "EURUSD", timeframe: "H1", count: 1 }],
    limit: 25,
    offset: 0,
    source_coverage: [{
      source_id: "operational", label: "Operational database", available: true,
      count: 1, schema: 64, cause: null,
    }],
  };
}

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

  it("reads the multi-source catalogue from the existing report endpoint", async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify(catalogueBody()), { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    const result = await getFinalResultsReport({ verdict: "approved", symbol: "EUR/USD", campaign_id: "camp", search: "mean rev", limit: 25, offset: 50 });
    expect(result).toMatchObject({ kind: "ok" });
    expect(fetch).toHaveBeenCalledWith(
      "/api/final-results-report?verdict=approved&symbol=EUR%2FUSD&campaign_id=camp&search=mean+rev&limit=25&offset=50",
      undefined,
    );
  });

  it("rejects a catalogue row that lost its source identity", async () => {
    const body = catalogueBody();
    delete (body.items[0] as Record<string, unknown>).result_key;
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(body), { status: 200 }));
    await expect(getFinalResultsReport({})).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("rejects a catalogue without source coverage, which is the unavailable-source warning", async () => {
    const body: Record<string, unknown> = catalogueBody();
    delete body.source_coverage;
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(body), { status: 200 }));
    await expect(getFinalResultsReport({})).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("requests one source's typed detail by source and candidate", async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify(detailBody({ candidate_id: "cand 1" })), { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    await expect(getFinalResultSourceDetail("pilot 1", "cand 1")).resolves.toMatchObject({ kind: "ok" });
    expect(fetch).toHaveBeenCalledWith("/api/final-results/sources/pilot%201/cand%201", undefined);
  });

  it("guards the source-scoped typed detail body like the operational one", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(detailBody({ artifacts: undefined })), { status: 200 }));
    await expect(getFinalResultSourceDetail("pilot", "cand")).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("refuses a source detail that answered for a different candidate than requested", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(detailBody({ candidate_id: "someone-else" })), { status: 200 }));
    await expect(getFinalResultSourceDetail("pilot", "cand")).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("accepts a source detail for exactly the requested candidate", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(detailBody({ candidate_id: "cand" })), { status: 200 }));
    await expect(getFinalResultSourceDetail("pilot", "cand")).resolves.toMatchObject({ kind: "ok", data: { candidate_id: "cand" } });
  });

  it("builds the source-aware route and the standalone narrative link from one definition", () => {
    expect(finalResultDetailPath("pilot", "cand 1")).toBe("/final-results/pilot/cand%201");
    expect(finalResultsReportHref("pilot", "cand 1")).toBe("/reports/final-results.html?source=pilot&candidate=cand+1");
  });
});
