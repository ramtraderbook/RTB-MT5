import { describe, expect, it } from "vitest";
import { fieldValue, journeyPresentation, parameterDisclosure, rawDisclosure, strategyPresentation, strategyTitle } from "./presentation.mjs";
import { displayDomain } from "./charts.mjs";
import { formatSpanishDate, parseUtcTime } from "./format.mjs";
import { nearestInRange } from "./helpers.mjs";

const parameters = { InpAtrPeriod: 20, InpEntryChannelBars: 20, InpExitChannelBars: 20, InpSmaPeriod: 200, InpStopAtrMultiple: 2 };
function host(html) { const node = document.createElement("div"); node.innerHTML = html; return node; }

describe("typed final report presentation", () => {
  it("preserves all authenticated requested and effective values in separate tables", () => {
    const node = host(parameterDisclosure({ receipt_context: { available: true, requested_parameters: parameters, effective_parameters: { ...parameters, InpStopAtrMultiple: 2.25 } } }));
    expect(node.querySelector("details").open).toBe(false);
    expect(node.querySelectorAll("[data-parameter]")).toHaveLength(10);
    expect([...node.querySelectorAll('[data-parameter="InpStopAtrMultiple"] dd')].map((row) => row.textContent)).toEqual(["2", "2.25"]);
    expect(node.querySelector('[data-parameter="InpSmaPeriod"] dd').textContent).toBe("200");
  });
  it("humanizes persisted identities without a Turtle-only name fallback", () => {
    expect(strategyTitle({ strategy_id: "20260920-xauusd-h1-turtle-donchian-design-006", symbol: "XAUUSD", timeframe: "H1" })).toBe("Turtle / Donchian");
    expect(strategyTitle({ strategy_id: "xauusd-h4-macd-rsi-v3", symbol: "XAUUSD", timeframe: "H4" })).toBe("MACD / RSI / V3");
    expect(strategyTitle({ display_name: "Named strategy", strategy_id: "internal" })).toBe("Named strategy");
  });
  it("uses schema-v2 signals, retains originals, and never presents design defaults as selected parameters", () => {
    const node = host(strategyPresentation({ design: { design: { signals: { entry_description: "Original entry", exit_description: "Original exit" }, parameters: [{ name: "InpAtrPeriod", default: 20 }] } } }));
    expect(node.textContent).toContain("Original entry"); expect(node.textContent).toContain("Original exit");
    expect(node.querySelectorAll("[data-parameter]")).toHaveLength(0);
    expect([...node.querySelectorAll("details")].every((details) => !details.open)).toBe(true);
  });
  it("retains full deep and broad evidence safely in a closed disclosure", () => {
    const value = { values: Array.from({ length: 120 }, (_, i) => ({ index: i, value: `<value-${i}>` })) };
    const node = host(rawDisclosure("Original", value));
    expect(node.querySelector("pre").textContent).toBe(JSON.stringify(value, null, 2));
    expect(node.querySelector("value-119")).toBeNull();
    expect(node.querySelector("details").open).toBe(false);
    expect(fieldValue({ available: false, value: { unsafe: true } })).toBeNull();
  });
  it("shows the real single optimization point instead of fabricating a heatmap", () => {
    const node = host(journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [{ best_index: 0, best_score: 0.835499, passed: true, grid_points_json: { available: true, value: [{ index: 0, params: parameters }] }, scores_json: { available: true, value: [0.835499] } }] }]));
    expect(node.querySelectorAll(".optimization-point")).toHaveLength(1);
    expect(node.textContent).toContain("Una configuración registrada");
    expect(node.textContent).toContain("No hay una grilla multidimensional");
  });
  it("uses CSP-safe proportional SVG bars and persisted Monte Carlo percentiles", () => {
    const node = host(journeyPresentation([{ key: "sensitivity", available: true, grid_metrics_json: { value: [{ index: 0, offset: 0, net_profit: 50 }, { index: 1, net_profit: -100 }] } }, { key: "monte_carlo", available: true, result_json: { value: { n_simulations: 1000, profit_p10: -15, profit_p50: 23, profit_p90: 50, dd_p95: 42 } } }]));
    expect(node.querySelectorAll("[style]")).toHaveLength(0);
    expect([...node.querySelectorAll(".bar-track rect:not(.bar-ground)")].map((rect) => rect.getAttribute("width"))).toEqual(["50", "100"]);
    expect(node.querySelector(".percentile-summary").textContent).toContain("P95");
    expect(node.querySelector(".percentile-summary").textContent).toContain("42");
  });
});

describe("display-only plot geometry and UTC evidence", () => {
  it("uses round axis ticks without rounding the source observations", () => {
    expect(displayDomain(9990.42, 10867.32).ticks).toEqual([9750, 10000, 10250, 10500, 10750, 11000]);
    expect(displayDomain(-179.9, 0, 2).ticks).toEqual([-200, -100, 0]);
  });
  it("treats suffixless time_utc as UTC and keeps the persisted input untouched", () => {
    const raw = "2025-03-31T23:58:56";
    expect(parseUtcTime(raw)).toBe(Date.parse("2025-03-31T23:58:56Z"));
    expect(formatSpanishDate(raw)).toBe("31 mar 2025");
    const samples = [{ time_utc: "2025-03-31T00:00:00", balance: 100 }, { time_utc: raw, balance: 117 }];
    expect(nearestInRange(samples, Date.parse("2025-03-31T23:59:00Z"))).toBeNull();
    expect(nearestInRange(samples, Date.parse("2025-03-31T20:00:00Z"))).toBe(samples[1]);
    expect(samples[1].time_utc).toBe(raw);
  });
});
