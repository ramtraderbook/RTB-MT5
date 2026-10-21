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
    // The points container carries a role, because an `aria-label` on a bare div is
    // not exposed at all -- the container has to hold the name it declares.
    const points = node.querySelector(".optimization-points");
    expect(points.getAttribute("role")).toBe("group");
    expect(points.getAttribute("aria-label")).toBe("Puntos de optimización");
    expect(node.textContent).toContain("Una configuración registrada");
    expect(node.textContent).toContain("No hay una grilla multidimensional");
  });
  it("explains objective-only optimization without inventing a full financial grid", () => {
    const pass = { best_index: 0, best_score: 4.31, objective_name: "net_profit_over_max_drawdown", passed: true,
      grid_points_json: { value: [{ index: 1, params: { lookback: 6 } }, { index: 2, params: { lookback: 8 } }] },
      grid_metrics_json: { value: [{ ordinal: 2, objective: 3.8 }, { ordinal: 1, objective: 4.31 }] }, scores_json: { value: [4.31, 3.8] } };
    const node = host(journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [pass] }]));
    expect(node.textContent).toContain("Solo se conservan puntuaciones y parámetros");
    expect(node.textContent).toContain("no describe la grilla completa");
    expect(node.textContent).not.toContain("2 mediciones");
    expect(node.textContent).not.toContain("Neto No disponible · DD");
    expect([...node.querySelectorAll(".optimization-point strong")].map((el) => el.textContent)).toEqual(["4,31", "3,8"]);
    expect(node.querySelectorAll("[data-parameter='lookback']")).toHaveLength(2);
  });
  it("matches optimization metrics by unique identity, not array position", () => {
    const row = { key: "optimization", kind: "optimization", available: true, passes: [{ best_index: 0,
      grid_points_json: { value: [{ index: 1, params: { lookback: 6 } }, { index: 2, params: { lookback: 8 } }] },
      grid_metrics_json: { value: [{ ordinal: 2, net_profit: 222 }, { ordinal: 1, net_profit: 111 }] } }] };
    const points = [...host(journeyPresentation([row])).querySelectorAll(".optimization-point")];
    expect(points[0].textContent).toContain("111"); expect(points[0].textContent).not.toContain("222");
    row.passes[0].grid_metrics_json.value = [{ ordinal: 2, net_profit: 222 }];
    expect(host(journeyPresentation([row])).querySelector(".optimization-point").textContent).not.toContain("222");
    row.passes[0].grid_metrics_json.value.push({ ordinal: 2, net_profit: 999 });
    expect(host(journeyPresentation([row])).querySelectorAll(".optimization-point")[1].textContent).not.toMatch(/222|999/);
  });
  it("preserves an explicit zero score and refuses absent or ambiguous optimization identities", () => {
    const pass = { grid_points_json: { value: [{ index: 0, params: { lookback: 6 } }, { index: 1, params: { lookback: 8 } }] },
      scores_json: { value: [0, Infinity] }, grid_metrics_json: { value: [{ index: 1, objective: 99 }] } };
    const render = () => [...host(journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [pass] }])).querySelectorAll(".optimization-point > strong")].map((el) => el.textContent);
    expect(render()).toEqual(["0", "No disponible"]);
    pass.grid_points_json.value[1].index = 0;
    expect(render()).toEqual(["No disponible", "No disponible"]);
    delete pass.grid_points_json.value[0].index;
    expect(render()[0]).toBe("No disponible");
  });
  function sensitivityRow(overrides = {}) {
    return { key: "sensitivity", available: true, baseline_net_profit: 10, robust_point_fraction: 1,
      grid_points_json: { value: [{ index: 0, offset: 0, params: { lookback: 6 } }, { index: 1, offset: 1, params: { lookback: 8 } }] },
      grid_metrics_json: { value: [{ index: 1, net_profit: 22, profit_factor: 1.5, expected_payoff: 2, max_drawdown: 5, max_drawdown_percent: 4, total_trades: 11 },
        { index: 0, net_profit: 10, profit_factor: 1.2, expected_payoff: 1, max_drawdown: 3, max_drawdown_percent: 2, total_trades: 10 }] }, ...overrides };
  }
  it("renders retained sensitivity scalars in an accessible exact-index table", () => {
    const node = host(journeyPresentation([sensitivityRow()]));
    const region = node.querySelector(".sensitivity-table-region");
    expect(region.getAttribute("role")).toBe("region"); expect(region.tabIndex).toBe(0);
    expect(region.getAttribute("aria-label")).toBeTruthy();
    expect(region.querySelector("caption").textContent).toContain("Sensibilidad");
    const rows = [...region.querySelectorAll("tbody tr")];
    expect(rows.map((row) => row.dataset.pointIndex)).toEqual(["0", "1"]);
    expect(rows[0].querySelector('[data-field="profit_factor"]').textContent).toBe("1,2");
    expect(rows[1].querySelector('[data-field="net_profit"]').textContent).toBe("22");
    expect(rows[0].querySelector('[data-field="offset"]').textContent).toBe("0");
    expect(rows[0].querySelector('[data-parameter="lookback"] dd').textContent).toBe("6");
    expect(node.textContent).not.toMatch(/USD|GBP|EUR/);
    expect(region.textContent).toContain("divisa no documentada");
  });
  it.each(["approved", "rejected"])("keeps point detail independent of terminal verdict %s", (verdict) => {
    const node = host(journeyPresentation([sensitivityRow({ verdict, passed: verdict === "approved" })]));
    expect(node.querySelectorAll(".sensitivity-table-region tbody tr")).toHaveLength(2);
    expect(node.querySelector('[data-field="net_profit"]').textContent).toBe("10");
  });
  it("refuses missing, duplicate, conflicting and untyped point identities without positional repair", () => {
    for (const metrics of [[], [{ index: 1, net_profit: 222 }], [{ index: 0, net_profit: 111 }, { index: 0, net_profit: 999 }],
      [{ net_profit: 111 }], [{ index: "0", net_profit: 111 }], [{ index: 0, ordinal: 1, net_profit: 111 }]]) {
      const node = host(journeyPresentation([sensitivityRow({ grid_metrics_json: { value: metrics } })]));
      expect(node.querySelector('[data-point-index="0"] [data-field="net_profit"]').textContent).toBe("No disponible");
    }
    const row = sensitivityRow();
    row.grid_points_json.value.push({ index: 0, params: { lookback: 99 } });
    const node = host(journeyPresentation([row]));
    expect(node.querySelector('[data-point-index="0"] [data-field="net_profit"]').textContent).toBe("No disponible");
    expect(node.querySelector('[data-point-index="0"] [data-parameter]')).toBeNull();
  });
  it("retains unmatched metric identity without borrowing another point's parameters", () => {
    const row = sensitivityRow({ grid_points_json: { value: [{ index: 99, params: { lookback: 99 } }] } });
    const node = host(journeyPresentation([row]));
    expect(node.querySelector('[data-point-index="0"] [data-field="net_profit"]').textContent).toBe("10");
    expect(node.querySelector('[data-point-index="0"] [data-parameter]')).toBeNull();
    expect(node.querySelector('[data-point-index="99"] [data-field="net_profit"]').textContent).toBe("No disponible");
  });
  it("distinguishes real zero from absent and nonfinite sensitivity values", () => {
    const row = sensitivityRow({ grid_metrics_json: { value: [{ index: 0, net_profit: 0, profit_factor: 0, expected_payoff: 0,
      max_drawdown: 0, max_drawdown_percent: 0, total_trades: 0 }, { index: 1, net_profit: Infinity, profit_factor: NaN,
      expected_payoff: null, max_drawdown: -Infinity, max_drawdown_percent: "0" }] } });
    const node = host(journeyPresentation([row]));
    for (const key of ["net_profit", "profit_factor", "expected_payoff", "max_drawdown", "max_drawdown_percent", "total_trades"]) {
      expect(node.querySelector(`[data-point-index="0"] [data-field="${key}"]`).textContent).toBe(key === "max_drawdown_percent" ? "0 %" : "0");
      expect(node.querySelector(`[data-point-index="1"] [data-field="${key}"]`).textContent).toBe("No disponible");
    }
    expect(node.querySelectorAll(".evidence-bar")).toHaveLength(1);
  });
  it("keeps legacy id-less sensitivity records explicitly unavailable", () => {
    const node = host(journeyPresentation([sensitivityRow({ grid_points_json: { value: [{ params: { lookback: 6 } }] },
      grid_metrics_json: { value: [{ net_profit: 10 }] } })]));
    expect(node.textContent).toContain("identidad de punto");
    expect(node.querySelectorAll(".sensitivity-table-region tbody tr")).toHaveLength(0);
  });
  it("keeps stage-unbound journey amounts unqualified even when other runs have GBP", () => {
    const rows = [{ key: "sensitivity", available: true, baseline_net_profit: 25, grid_metrics_json: { value: [{ index: 0, net_profit: 25 }] } },
      { key: "monte_carlo", available: true, real_max_drawdown: 12, result_json: { value: { profit_p10: -5, profit_p90: 30, dd_p95: 12 } } }];
    const unknown = host(journeyPresentation(rows));
    expect(unknown.textContent).not.toContain("USD");
    expect(unknown.textContent).toContain("divisa no documentada");
    expect(unknown.querySelector('.quantile-plot').getAttribute('aria-label')).toContain('divisa no documentada');
    expect(unknown.textContent).not.toContain("GBP");
  });

  it("uses CSP-safe proportional SVG bars and persisted Monte Carlo percentiles", () => {
    const node = host(journeyPresentation([{ key: "sensitivity", available: true, grid_metrics_json: { value: [{ index: 0, offset: 0, net_profit: 50 }, { index: 1, net_profit: -100 }] } }, { key: "monte_carlo", available: true, result_json: { value: { n_simulations: 1000, profit_p10: -15, profit_p50: 23, profit_p90: 50, dd_p95: 42 } } }]));
    expect(node.querySelectorAll("[style]")).toHaveLength(0);
    expect([...node.querySelectorAll(".bar-track rect:not(.bar-ground)")].map((rect) => rect.getAttribute("width"))).toEqual(["50", "100"]);
    // Every evidence bar group is a named container with a role that exposes the
    // name, and each one keeps its own label from the caller.
    const barGroups = node.querySelectorAll(".evidence-bars");
    expect(barGroups.length).toBeGreaterThan(0);
    for (const group of barGroups) {
      expect(group.getAttribute("role")).toBe("group");
      expect(group.getAttribute("aria-label")).toBeTruthy();
    }
    expect(node.querySelector(".percentile-summary").textContent).toContain("P95");
    expect(node.querySelector(".percentile-summary").textContent).toContain("42");
  });

  it("dodges coincident and near-coincident quantile labels without moving a measurement", () => {
    /* Every zero drawdown is a real result, and it put four labels on one x. The
     * fix is layout only: the keys, their values and the marker positions must be
     * exactly what the payload reported, and only the text moves. */
    const zero = { n_simulations: 1000, profit_p10: 0, profit_p50: 0, profit_p90: 0, dd_p50: 0, dd_p80: 0, dd_p90: 0, dd_p95: 0 };
    const coincident = host(journeyPresentation([{ key: "monte_carlo", available: true, result_json: { value: zero } }]));
    const plots = [...coincident.querySelectorAll(".quantile-plot")];
    expect(plots).toHaveLength(2);
    for (const plot of plots) {
      const groups = [...plot.querySelectorAll("[data-quantile]")];
      expect(groups.length).toBeGreaterThan(1);
      for (const group of groups) {
        const key = group.getAttribute("data-quantile");
        expect(group.querySelector("text").textContent).toBe(`${key}: 0`);
      }
      // Labels separated; markers still coincident, because the values are.
      const labelX = groups.map((group) => group.querySelector("text").getAttribute("x"));
      expect(new Set(labelX).size).toBe(labelX.length);
      const markerX = groups.map((group) => group.querySelector("circle").getAttribute("cx"));
      expect(new Set(markerX).size).toBe(1);
    }

    // A spread too narrow for the labels to fit is dodged the same way, and one with
    // room to spare keeps each label on its own measured anchor.
    const close = { n_simulations: 1000, profit_p10: 0, profit_p50: 0.001, profit_p90: 0.002, dd_p50: 0, dd_p80: 0.001, dd_p90: 0.002, dd_p95: 10 };
    const near = host(journeyPresentation([{ key: "monte_carlo", available: true, result_json: { value: close } }]));
    const drawdown = near.querySelector('.quantile-plot[data-measure="drawdown"]');
    const nearLabelX = [...drawdown.querySelectorAll("[data-quantile] text")].map((text) => Number(text.getAttribute("x")));
    expect(new Set(nearLabelX).size).toBe(nearLabelX.length);
    expect(Math.min(...nearLabelX)).toBeLessThanOrEqual(45);
    expect(Math.max(...nearLabelX)).toBeGreaterThanOrEqual(355);
    const nearMarkerX = [...drawdown.querySelectorAll("[data-quantile] circle")].map((circle) => Number(circle.getAttribute("cx")));
    expect(Math.min(...nearMarkerX)).toBe(40);
    expect(new Set(nearMarkerX).size).toBe(nearMarkerX.length);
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
