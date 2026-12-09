import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { bindSortableTables, fieldValue, journeyPresentation, parameterDisclosure, rawDisclosure, strategyPresentation, strategyTitle } from "./presentation.mjs";
import { displayDomain } from "./charts.mjs";
import { formatSpanishDate, parseUtcTime } from "./format.mjs";
import { nearestInRange } from "./helpers.mjs";

const parameters = { InpAtrPeriod: 20, InpEntryChannelBars: 20, InpExitChannelBars: 20, InpSmaPeriod: 200, InpStopAtrMultiple: 2 };
function host(html) { const node = document.createElement("div"); node.innerHTML = html; return node; }

// The phone rule sets .ladder-label to 17px, so every label baseline must be at least that far
// from the next one and the first must clear the top edge; nothing may leave the viewBox.
function expectLabelLanesFit(plot) {
  const height = Number(plot.getAttribute("viewBox").split(" ")[3]);
  const baselines = [...plot.querySelectorAll("text.ladder-label")].map((text) => Number(text.getAttribute("y"))).sort((x, y) => x - y);
  expect(baselines.length).toBeGreaterThan(0);
  expect(baselines[0]).toBeGreaterThanOrEqual(21);
  for (let index = 1; index < baselines.length; index += 1) expect(baselines[index] - baselines[index - 1]).toBeGreaterThanOrEqual(17);
  expect(baselines.at(-1) + 4).toBeLessThanOrEqual(height);
}

describe("typed final report presentation", () => {
  it("makes raw evidence scrollable by keyboard with an accessible label", () => {
    const pre = host(rawDisclosure("Original", { value: 1 })).querySelector("pre");
    expect(pre.getAttribute("tabindex")).toBe("0");
    expect(pre.getAttribute("role")).toBe("region");
    expect(pre.getAttribute("aria-label")).toContain("Original");
  });
  it("preserves all authenticated requested and effective values in separate tables", () => {
    const node = host(parameterDisclosure({ receipt_context: { available: true, requested_parameters: parameters, effective_parameters: { ...parameters, InpStopAtrMultiple: 2.25 } } }));
    expect(node.querySelector("details").open).toBe(false);
    expect(node.querySelectorAll("[data-parameter]")).toHaveLength(10);
    expect([...node.querySelectorAll('[data-parameter="InpStopAtrMultiple"] dd')].map((row) => row.textContent)).toEqual(["2", "2,25"]);
    expect(node.querySelector('[data-parameter="InpSmaPeriod"] dd').textContent).toBe("200");
  });
  it("humanizes persisted identities without a Turtle-only name fallback", () => {
    expect(strategyTitle({ strategy_id: "20260920-xauusd-h1-turtle-donchian-design-006", symbol: "XAUUSD", timeframe: "H1" })).toBe("Turtle / Donchian");
    expect(strategyTitle({ strategy_id: "xauusd-h4-macd-rsi-v3", symbol: "XAUUSD", timeframe: "H4" })).toBe("MACD / RSI / V3");
    expect(strategyTitle({ display_name: "Named strategy", strategy_id: "internal" })).toBe("Named strategy");
    for (const strategy_id of ["-rsi2-connors", "rsi2-connors-", "_rsi2__connors_", "--rsi2-connors--"]) expect(strategyTitle({ strategy_id }), strategy_id).toBe("RSI2 / Connors");
    expect(strategyTitle({ strategy_id: "-" })).toBe("-");
    expect(strategyTitle({ strategy_id: "-eurusd-h1-", symbol: "EURUSD", timeframe: "H1" })).toBe("-eurusd-h1-");
  });
  it("uses schema-v2 signals, retains originals, and never presents design defaults as selected parameters", () => {
    const node = host(strategyPresentation({ design: { design: { signals: { entry_description: "Original entry", exit_description: "Original exit" }, parameters: [{ name: "InpAtrPeriod", default: 20 }] } } }));
    expect(node.textContent).toContain("Original entry"); expect(node.textContent).toContain("Original exit");
    expect(node.querySelectorAll("[data-parameter]")).toHaveLength(0);
    expect([...node.querySelectorAll("details")].every((details) => !details.open)).toBe(true);
  });
  it("keeps numeric originals byte-exact in the complete evidence disclosure", () => {
    const row = { key: 'monte_carlo', available: true, result_json: { value: { dd_p50: 1028.93, parameter: 1.6 } } };
    const node = host(journeyPresentation([row]));
    const raw = node.querySelector('.raw-evidence pre').textContent;
    expect(raw).toBe(JSON.stringify(row, null, 2));
    expect(raw).toContain('1028.93');
    expect(raw).toContain('1.6');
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
  it("formats legacy optimization parameter values without changing retained evidence", () => {
    const params = { small: 0.005, artifact: 2.5999999999999996, integer: 20, text: "<unchanged>" };
    const row = { key: "optimization", kind: "optimization", available: true, passes: [{ best_index: 0,
      grid_points_json: { value: [{ index: 0, params }] }, scores_json: { value: [0.835499] } }] };
    const before = JSON.stringify(row);
    const node = host(journeyPresentation([row]));
    const value = (key) => node.querySelector(`.optimization-point [data-parameter="${key}"] dd`).textContent;
    expect(value("small")).toBe("0,005");
    expect(value("artifact")).toBe("2,6");
    expect(value("integer")).toBe("20");
    expect(value("text")).toBe("<unchanged>");
    expect(node.querySelector(".optimization-point strong").textContent).toBe("0,84");
    expect(JSON.stringify(row)).toBe(before);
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
  function densityRow() {
    const common = { InpAtrPeriod: 20, mode: "safe", contract: { ticks: 2, enabled: true } };
    return sensitivityRow({
      grid_points_json: { value: [
        { index: 5, offset: -1, params: { ...common, stop: 1.5, target: 4.5 } },
        { index: 7, offset: 0, params: { ...common, stop: 1.75, target: 4.5 } },
        { index: 9, offset: 1, params: { ...common, stop: 1.75, target: 5 } },
      ] },
      grid_metrics_json: { value: [5, 7, 9].map((index) => ({ index, net_profit: index,
        profit_factor: 1.25, expected_payoff: 2, max_drawdown: 3,
        max_drawdown_percent: 4, total_trades: 10 })) },
    });
  }
  it("compacts sensitivity common parameters and varying columns without losing evidence", () => {
    const row = densityRow(), original = JSON.stringify(row);
    const node = host(journeyPresentation([row]));
    const common = node.querySelector(".sensitivity-common");
    expect(common).not.toBeNull();
    expect(common.matches("details:not([open])")).toBe(true);
    common.open = true;
    expect(common.textContent).toContain("todos los puntos");
    expect([...common.querySelectorAll("[data-parameter]")].map((el) => el.dataset.parameter)).toEqual(["InpAtrPeriod", "mode", "contract"]);
    expect(common.querySelector('[data-parameter="InpAtrPeriod"]').textContent).toContain("ATR · período");
    expect(common.querySelector('[data-parameter="contract"] dd').textContent).toBe('{"ticks":2,"enabled":true}');
    expect([...node.querySelectorAll("[data-parameter-column]")].map((el) => el.dataset.parameterColumn)).toEqual(["stop", "target"]);
    const rows = [...node.querySelectorAll(".sensitivity-point-table tbody tr")];
    expect(rows.map((el) => el.dataset.pointIndex)).toEqual(["5", "7", "9"]);
    const fields = ["net_profit", "profit_factor", "expected_payoff", "max_drawdown", "max_drawdown_percent", "total_trades"];
    for (const [i, el] of rows.entries()) {
      for (const key of ["stop", "target"]) {
        const cell = el.querySelector(`[data-parameter="${key}"]`);
        expect(cell.querySelector(".sensitivity-parameter-value").textContent).toBe(String(row.grid_points_json.value[i].params[key]).replace('.', ','));
        expect(cell.closest("details")).toBe(node.querySelector(".sensitivity-point-details"));
      }
      expect(fields.every((key) => el.querySelector(`[data-field="${key}"]`))).toBe(true);
      expect(el.querySelector('[data-field="offset"]').textContent).toBe(String(row.grid_points_json.value[i].offset));
      expect(el.querySelector(".sensitivity-link-status").textContent).toBe("Vinculado");
    }
    expect(rows[1].dataset.sensitivityBase).toBe("true");
    expect(rows[1].querySelector(".sensitivity-base-label").textContent).toBe("Base");
    expect(node.querySelector(".sensitivity-evidence-legend").textContent).toContain("Configuración base");
    expect(rows[0].querySelector('[data-parameter="stop"]').dataset.parameterChange).toBe("true");
    expect(rows[0].querySelector('[data-parameter="stop"]').textContent).toContain("≠ Base: 1,75");
    expect(rows[2].querySelector('[data-parameter="stop"]').dataset.parameterChange).not.toBe("true");
    expect(rows[2].querySelector('[data-parameter="target"]').dataset.parameterChange).toBe("true");
    expect(node.querySelector(".raw-evidence pre").textContent).toBe(JSON.stringify(row, null, 2));
    expect(JSON.stringify(row)).toBe(original);
  });
  it.each([{ params: null }, { params: {} }, { params: [] }, { params: "unknown" }])("never declares missing or ambiguous sensitivity parameters common: %j", ({ params }) => {
    const row = densityRow(); row.grid_points_json.value[1].params = params;
    const node = host(journeyPresentation([row]));
    expect(node.querySelector(".sensitivity-common [data-parameter]")).toBeNull();
    expect(node.querySelector('[data-point-index="7"] [data-parameter]')).toBeNull();
    expect(node.querySelector('[data-point-index="7"]').textContent).toContain("No disponible");
    row.grid_points_json.value.push({ ...row.grid_points_json.value[0] });
    expect(host(journeyPresentation([row])).querySelector(".sensitivity-common [data-parameter]")).toBeNull();
  });
  it('collapses linkage details while retaining the visible interpretation limit', () => {
    const node = host(journeyPresentation([sensitivityRow()]));
    const technical = [...node.querySelectorAll('details')].find((item) => item.querySelector('summary')?.textContent === 'Detalle técnico');
    expect(technical?.open).toBe(false);
    expect(technical?.textContent).toContain('La identidad de punto debe ser única');
    expect(technical?.textContent).toContain('Vinculado');
    expect(node.querySelector('.sensitivity-interpretation-limit')?.textContent).toContain('no equivale a cero');
  });
  it('names the simulation backtest only when its identity is recorded', () => {
    const recorded = host(journeyPresentation([{ key: 'monte_carlo', available: true, backtest_id: 42, result_json: { value: {} } }]));
    expect(recorded.querySelector('.mc-opening').textContent).toContain('Ejecución de referencia no identificada (backtest n.º 42)');
    expect(recorded.querySelector('.mc-opening').textContent).toContain('divisa no documentada');
    const missing = host(journeyPresentation([{ key: 'monte_carlo', available: true, result_json: { value: {} } }]));
    expect(missing.querySelector('.mc-opening').textContent).toContain('Ejecución de referencia no identificada');
  });
  it("keeps sensitivity context visible and makes common configuration and point evidence separately expandable", () => {
    const row = densityRow();
    let node = host(journeyPresentation([row]));
    expect(node.querySelector(".sensitivity-table-scroll")).toBeNull();
    expect([...node.querySelectorAll(".sensitivity-link-status")].map((el) => el.textContent)).toEqual(["Vinculado", "Vinculado", "Vinculado"]);
    const common = node.querySelector("details.sensitivity-common");
    const points = node.querySelector("details.sensitivity-point-details");
    expect(common?.open).toBe(false);
    expect(points?.open).toBe(false);
    expect(common.querySelector("summary").textContent).toContain("Configuración común");
    expect(points.querySelector("summary").textContent).toContain("Detalle de puntos");
    expect(common.querySelector(".parameter-map")).not.toBeNull();
    expect(points.querySelectorAll("tbody tr")).toHaveLength(3);
    expect(node.querySelector(".journey-visual").closest("details")).toBeNull();
    const legend = node.querySelector(".sensitivity-evidence-legend");
    expect(legend).not.toBeNull();
    expect(legend.closest("details").querySelector("summary").textContent).toBe("Detalle técnico");
    expect(legend.textContent).toContain("Registro vinculado por índice");
    expect(legend.textContent).toContain("Configuración base");
    row.grid_points_json.value = Array.from({ length: 9 }, (_, index) => ({ index, offset: index, params: { lookback: index } }));
    row.grid_metrics_json.value = row.grid_points_json.value.map(({ index }) => ({ index, net_profit: index }));
    node = host(journeyPresentation([row]));
    expect(node.querySelector(".sensitivity-table-scroll")).not.toBeNull();
    expect(node.querySelectorAll(".sensitivity-point-table tbody tr")).toHaveLength(9);
  });
  it("keeps typed sensitivity values and unknown escaped keys without false equality", () => {
    const row = sensitivityRow();
    row.grid_points_json.value[0].params = { mixed: 1, object: { a: 1, b: true }, unsafe: "<img src=x onerror=alert(1)>" };
    row.grid_points_json.value[1].params = { mixed: "1", object: { b: true, a: 1 }, unsafe: "other" };
    const node = host(journeyPresentation([row]));
    expect([...node.querySelectorAll(".sensitivity-common [data-parameter]")].map((el) => el.dataset.parameter)).toEqual(["object"]);
    expect(node.querySelector('[data-point-index="0"] [data-parameter="mixed"] .sensitivity-parameter-value').textContent).toBe("1");
    expect(node.querySelector('[data-point-index="1"] [data-parameter="mixed"] .sensitivity-parameter-value').textContent).toBe('"1"');
    expect(node.querySelector('[data-point-index="1"] [data-parameter="mixed"]').textContent).toContain("≠ Base: 1");
    expect(node.querySelector('[data-parameter-column="unsafe"]').textContent).toContain("unsafe");
    expect(node.querySelector("img")).toBeNull();
    expect(node.textContent).toContain("<img src=x onerror=alert(1)>");
    row.grid_points_json.value[1].params.object = { a: 2, b: true };
    const changed = host(journeyPresentation([row]));
    expect(changed.querySelector('[data-point-index="1"] [data-parameter="object"]').dataset.parameterChange).toBe("true");
    expect(changed.querySelector('[data-point-index="1"] [data-parameter="object"] .sensitivity-parameter-value').textContent).toBe('{"a":2,"b":true}');
  });
  it("handles all-common, no-common, empty and absent unique sensitivity base without inventing differences", () => {
    const row = sensitivityRow();
    row.grid_points_json.value[1].params = { lookback: 6 };
    let node = host(journeyPresentation([row]));
    expect(node.querySelectorAll(".sensitivity-common [data-parameter]")).toHaveLength(1);
    expect(node.querySelectorAll("[data-parameter-column]")).toHaveLength(0);
    expect(node.querySelectorAll(".sensitivity-point-table tbody tr")).toHaveLength(2);
    for (const offsets of [[1, 2], [0, 0]]) {
      row.grid_points_json.value.forEach((point, i) => { point.offset = offsets[i]; point.params = { lookback: i }; });
      node = host(journeyPresentation([row]));
      expect(node.querySelector("[data-sensitivity-base='true']")).toBeNull();
      expect(node.querySelector("[data-parameter-change='true']")).toBeNull();
      expect(node.querySelector(".sensitivity-common [data-parameter]")).toBeNull();
    }
    row.grid_points_json.value[0] = { index: 0, offset: 0, params: { limit: 0 } };
    row.grid_points_json.value[1] = { index: 1, offset: 1, params: {} };
    node = host(journeyPresentation([row]));
    expect(node.querySelector(".sensitivity-common [data-parameter]")).toBeNull();
    expect(node.querySelector('[data-point-index="0"] [data-parameter="limit"] .sensitivity-parameter-value').textContent).toBe("0");
    expect(node.querySelector('[data-point-index="1"] [data-missing-parameter="limit"]').textContent).toBe("No disponible");
    expect(node.querySelector('[data-point-index="1"] [data-parameter-change="true"]')).toBeNull();
    node = host(journeyPresentation([sensitivityRow({ grid_points_json: { value: [] }, grid_metrics_json: { value: [] } })]));
    expect(node.querySelectorAll(".sensitivity-point-table tbody tr")).toHaveLength(0);
    expect(node.querySelector(".sensitivity-common [data-parameter]")).toBeNull();
    expect(node.querySelector("[data-sensitivity-base='true']")).toBeNull();
  });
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
    expect(rows[0].querySelector('[data-parameter="lookback"] .sensitivity-parameter-value').textContent).toBe("6");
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
      expect(node.querySelector(`[data-point-index="0"] [data-field="${key}"]`).textContent).toBe(key === "max_drawdown_percent" ? "0,00 %" : "0");
      expect(node.querySelector(`[data-point-index="1"] [data-field="${key}"]`).textContent).toBe("No disponible");
    }
    // Every entry keeps its slot: the nonfinite sensitivity point is a "sin dato" slot, not a dropped bar.
    expect(node.querySelectorAll(".evidence-bar")).toHaveLength(2);
    expect(node.querySelectorAll(".evidence-bar[data-state=\"no-data\"]")).toHaveLength(1);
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
    expect(unknown.querySelector('.ladder-plot').getAttribute('aria-label')).toContain('divisa no documentada');
    expect(unknown.textContent).not.toContain("GBP");
  });

  it("uses CSP-safe proportional SVG bars and persisted Monte Carlo percentiles", () => {
    const node = host(journeyPresentation([{ key: "sensitivity", available: true, grid_metrics_json: { value: [{ index: 0, offset: 0, net_profit: 50 }, { index: 1, net_profit: -100 }] } }, { key: "monte_carlo", available: true, result_json: { value: { n_simulations: 1000, profit_p10: -15, profit_p50: 23, profit_p90: 50, dd_p95: 42 } } }]));
    expect(node.querySelectorAll("[style]")).toHaveLength(0);
    // Drawing transform over one shared domain (-100..50 with an explicit zero line); printed values stay the persisted ones.
    expect([...node.querySelectorAll(".bar-track .bar-fill")].map((rect) => rect.getAttribute("width"))).toEqual(["33.33", "66.67"]);
    // Every evidence bar chart is a named image whose label lists the values (T6; was a bare group).
    const barGroups = node.querySelectorAll(".evidence-bars");
    expect(barGroups.length).toBeGreaterThan(0);
    for (const group of barGroups) {
      expect(group.getAttribute("role")).toBe("img");
      expect(group.getAttribute("aria-label")).toBeTruthy();
    }
    expect(node.querySelector(".percentile-summary").textContent).toContain("P95");
    expect(node.querySelector(".percentile-summary").textContent).toContain("42");
  });

  it('labels percentiles only on cards and names streak units once', () => {
    const data = { profit_p10: -5, profit_p50: 0, profit_p90: 30, dd_p50: 2, losing_streak_max: 0, losing_streak_p50: 4, losing_streak_p90: 7 };
    const node = host(journeyPresentation([{ key: 'monte_carlo', available: true, result_json: { value: data } }]));
    const plot = node.querySelector('.ladder-plot[data-measure="balance"]');
    expect([...plot.querySelectorAll('text.ladder-label')].map((item) => item.textContent)).toEqual(['P10', 'P50', 'P90']);
    expect(plot.querySelector('[data-quantile="P10"] title')?.textContent).toContain('P10');
    expect(plot.getAttribute('aria-label')).toContain('P10');
    expect(node.querySelector('.percentile-row').textContent).toContain('P10');
    const summary = node.querySelector('.mc-trade-summary');
    expect(summary.querySelector('h4').textContent).toBe('Rachas de pérdidas · operaciones');
    expect([...summary.querySelectorAll('dt')].slice(0, 3).every((item) => !item.textContent.includes('operaciones'))).toBe(true);
    expect(summary.textContent).toContain('No disponible');
  });
  it("keeps coincident persisted quantiles on one position and gives each key its own lane", () => {
    /* Every zero drawdown is a real result, and it put four labels on one x. The ladder
     * only changes the drawing: keys, values and dot positions are exactly what the
     * payload reported, and each key label sits on its own lane instead of on top of
     * another. */
    const zero = { n_simulations: 1000, profit_p10: 0, profit_p50: 0, profit_p90: 0, dd_p50: 0, dd_p80: 0, dd_p90: 0, dd_p95: 0 };
    const coincident = host(journeyPresentation([{ key: "monte_carlo", available: true, result_json: { value: zero } }]));
    const plots = [...coincident.querySelectorAll(".ladder-plot")];
    expect(plots).toHaveLength(2);
    for (const plot of plots) {
      const groups = [...plot.querySelectorAll("[data-quantile]")];
      expect(groups.length).toBeGreaterThan(1);
      for (const group of groups) expect(group.querySelector("title").textContent).toContain(group.getAttribute("data-quantile"));
      expectLabelLanesFit(plot);
      const dotX = groups.map((group) => group.querySelector("circle").getAttribute("cx"));
      expect(new Set(dotX).size).toBe(1);
    }
    // A narrow spread keeps one distinct, ordered position per measured value.
    const close = { n_simulations: 1000, profit_p10: 0, profit_p50: 0.001, profit_p90: 0.002, dd_p50: 0, dd_p80: 0.001, dd_p90: 0.002, dd_p95: 10 };
    const near = host(journeyPresentation([{ key: "monte_carlo", available: true, result_json: { value: close } }]));
    const drawdown = near.querySelector('.ladder-plot[data-measure="drawdown"]');
    const dotX = [...drawdown.querySelectorAll("[data-quantile] circle")].map((circle) => Number(circle.getAttribute("cx")));
    expect(dotX).toEqual([...dotX].sort((a, b) => a - b));
    expect(Math.min(...dotX)).toBe(16);
    expect(Math.max(...dotX)).toBe(344);
    expect(new Set(dotX).size).toBe(dotX.length);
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

describe("persisted Monte Carlo streak, expectancy and ruin summaries", () => {
  const stored = { n_simulations: 1000, profit_p10: -15, profit_p50: 23, profit_p90: 50, dd_p50: 10, dd_p80: 20, dd_p90: 30, dd_p95: 42,
    losing_streak_p50: 4, losing_streak_p90: 7, losing_streak_max: 11, expectancy_ci_low: -1.25, expectancy_ci_mid: 2.5, expectancy_ci_high: 6.75,
    risk_of_ruin: 0.012, prob_end_negative: 0.2 };
  const mcRow = (value, extra = {}) => ({ key: "monte_carlo", available: true, real_max_drawdown: 12, passed: false, result_json: { available: true, value }, ...extra });
  const summary = (html) => host(html).querySelector(".mc-trade-summary");
  const fact = (node, label) => [...node.querySelectorAll("dt")].find((dt) => dt.textContent === label)?.nextElementSibling?.textContent;

  it("shows the stored losing streaks in trades, with the maximum as the worst observed simulation", () => {
    const node = summary(journeyPresentation([mcRow(stored)]));
    expect(node).not.toBeNull();
    expect(fact(node, "Racha máxima de pérdidas consecutivas")).toBe("11");
    expect(fact(node, "Racha de pérdidas P50")).toBe("4");
    expect(fact(node, "Racha de pérdidas P90")).toBe("7");
    expect(node.textContent).toContain("Peor racha observada en las simulaciones registradas; no es un máximo garantizado.");
  });

  it("shows the stored expectancy interval as money per trade and keeps an unknown currency explicit", () => {
    const node = summary(journeyPresentation([mcRow(stored)]));
    expect(node.textContent).toContain("Esperanza matemática por operación · divisa no documentada");
    expect(fact(node, "Esperanza por operación P2,5")).toBe("-1,25");
    expect(fact(node, "Esperanza por operación P50")).toBe("2,50");
    expect(fact(node, "Esperanza por operación P97,5")).toBe("6,75");
    expect(node.textContent).not.toMatch(/\bUSD\b|\bEUR\b|\bGBP\b/);
  });

  it("names the currency only when the caller supplies the Monte Carlo baseline's own currency", () => {
    const node = summary(journeyPresentation([mcRow(stored)], { monteCarloCurrency: "EUR" }));
    expect(node.textContent).toContain("Esperanza matemática por operación · EUR");
    expect(fact(node, "Esperanza por operación P50")).toBe("2,50 EUR");
  });

  // T8: the ruin note states what the frozen policy actually did with this frequency.
  const enabled = { version: 1, max_drawdown_pct: 35, drawdown_percentile: 90, min_profit_p10_pct: -30,
    ruin_enabled: true, ruin_critical_loss_pct: 40, ruin_max_frequency_pct: 1 };
  const ruinNote = (riskPolicy) => summary(journeyPresentation([mcRow(stored, riskPolicy === undefined ? {} : { risk_policy: riskPolicy })])).querySelector("[data-ruin-control]");
  it.each([
    ["applied", { status: "declared", value: enabled },
      "Control aplicado por la política de riesgo congelada: cuenta como ruina una pérdida del 40,00 % del capital inicial, y una frecuencia superior al 1,00 % de las simulaciones rechaza el candidato."],
    ["descriptive", { status: "declared", value: { ...enabled, ruin_enabled: false, ruin_critical_loss_pct: null, ruin_max_frequency_pct: null } },
      "La política de riesgo congelada no declaró un límite de ruina: la frecuencia es un resultado descriptivo, no un control aplicado."],
    ["legacy", { status: "not_declared", value: null },
      "Sin política de riesgo declarada: el criterio heredado no aplica un límite de ruina, así que la frecuencia es un resultado descriptivo, no un control aplicado."],
    ["unknown", { status: "not_recorded", value: null },
      "No hay un registro válido de la política de riesgo: no se puede saber si la frecuencia de ruina fue un control aplicado."],
    ["unknown", { status: "malformed", value: null },
      "No hay un registro válido de la política de riesgo: no se puede saber si la frecuencia de ruina fue un control aplicado."],
    ["unknown", undefined,
      "No hay un registro válido de la política de riesgo: no se puede saber si la frecuencia de ruina fue un control aplicado."],
  ])("states the ruin frequency as %s for its recorded policy", (control, riskPolicy, text) => {
    const node = ruinNote(riskPolicy);
    expect(node.dataset.ruinControl).toBe(control);
    expect(node.textContent).toBe(`Proporción de simulaciones que alcanzaron el umbral de ruina configurado. ${text}`);
    expect(node.parentElement.textContent).not.toContain("Este registro no conserva el umbral de ruina");
    expect(fact(node.parentElement, "Frecuencia de ruina simulada")).toBe("1,20 %");
  });

  it("distinguishes recorded zeros from missing legacy values", () => {
    const zeros = summary(journeyPresentation([mcRow({ ...stored, losing_streak_max: 0, losing_streak_p50: 0, expectancy_ci_mid: 0, risk_of_ruin: 0 })]));
    expect(fact(zeros, "Racha máxima de pérdidas consecutivas")).toBe("0");
    expect(fact(zeros, "Esperanza por operación P50")).toBe("0,00");
    expect(fact(zeros, "Frecuencia de ruina simulada")).toBe("0,00 %");
    const legacy = summary(journeyPresentation([mcRow({ n_simulations: 1000, profit_p50: 10, dd_p95: 5, losing_streak_max: Number.NaN })]));
    for (const label of ["Racha máxima de pérdidas consecutivas", "Racha de pérdidas P90", "Esperanza por operación P2,5", "Frecuencia de ruina simulada"]) {
      expect(fact(legacy, label)).toBe("No disponible");
    }
  });

  it("keeps the saved verdict, observed drawdown and persisted quantile plots unchanged", () => {
    const node = host(journeyPresentation([mcRow(stored)], { monteCarloCurrency: "EUR" }));
    const headline = node.querySelector(".journey-visual > div:first-child .compact-facts");
    expect(fact(headline, "Resultado")).toBe("Criterio no superado");
    expect(fact(headline, "DD observado")).toBe("12,00 EUR");
    expect([...node.querySelectorAll(".ladder-plot")].map((svg) => svg.dataset.measure)).toEqual(["balance", "drawdown"]);
  });

  it("keeps single-argument calls and every other stage byte-identical", () => {
    const others = [{ key: "sensitivity", available: true, baseline_net_profit: 25, grid_metrics_json: { value: [{ index: 0, net_profit: 25 }] } },
      { key: "classic_walk_forward", available: true, fold_metrics_json: { value: [{ index: 0, net: 7 }] }, profitable_fold_fraction: 1 }];
    expect(journeyPresentation(others, { monteCarloCurrency: "EUR" })).toBe(journeyPresentation(others));
    expect(journeyPresentation([mcRow(stored)], {})).toBe(journeyPresentation([mcRow(stored)]));
  });
});

describe("T4.2 stored Monte Carlo metric distribution in the journey", () => {
  const LEVELS = [50, 60, 70, 80, 90, 92, 95, 97, 98, 99];
  const metric = (name, unit, tail, overrides = {}) => ({ name, unit, tail, original: 12.5, original_unavailable_reason: null,
    quantiles: LEVELS.map((level) => (tail === "lower" ? 100 - level : level)), worst_observed: tail === "lower" ? -1 : 100,
    evaluated: 4, defined: 4, unavailable: 0, unavailable_reasons: {}, ...overrides });
  const distribution = { version: 1, levels: LEVELS, capital: { amount: 1000, basis: "initial_capital" }, metrics: [
    metric("net_profit_pct", "percent_of_initial_capital", "lower"),
    metric("max_drawdown", "account_currency", "upper"),
    metric("return_to_drawdown", "ratio", "lower", { original: null, original_unavailable_reason: "zero_drawdown",
      quantiles: LEVELS.map(() => null), worst_observed: null, defined: 0, unavailable: 4, unavailable_reasons: { zero_drawdown: 4 } }),
  ] };
  const policy = { version: 1, max_drawdown_pct: 35, drawdown_percentile: 90, min_profit_p10_pct: -30, ruin_enabled: false,
    ruin_critical_loss_pct: null, ruin_max_frequency_pct: null };
  const stored = { n_simulations: 4, prob_end_negative: 0.25, cost_stress: { declaration: { source: "<b>hostil</b>" }, coverage: { trades: 3 }, limitations: ["not_a_historical_reconstruction"] } };
  const row = (extra) => ({ key: "monte_carlo", available: true, real_max_drawdown: 12, passed: true, result_json: { available: true, value: stored }, ...extra });
  const recorded = { distribution: { status: "recorded", value: distribution }, risk_policy: { status: "declared", value: policy } };
  const section = (html) => host(html).querySelector(".mc-distribution");

  it("renders every level, the original row, the worst observed row and per-metric coverage", () => {
    const node = section(journeyPresentation([row(recorded)], { monteCarloCurrency: "EUR" }));
    expect(node.dataset.distribution).toBe("recorded");
    const rows = [...node.querySelectorAll(".mc-distribution-table tbody tr")].map((tr) => [...tr.children].map((cell) => cell.textContent));
    expect(rows.map((cells) => cells[0])).toEqual(["Secuencia original", ...LEVELS.map((level) => `${level} %`), "Peor observado", "Simulaciones definidas / evaluadas"]);
    const heads = [...node.querySelectorAll(".mc-distribution-table thead th")].map((th) => th.textContent);
    expect(heads).toEqual(["Nivel", "Beneficio neto (% capital inicial)", "Drawdown máximo (EUR)", "Retorno / drawdown"]);
    expect(rows[1][1]).toBe("50,00 %");
    expect(rows[10][2]).toBe("99");
    expect(rows[0][3]).toBe("No disponible");
    expect(rows[12][3]).toBe("0 / 4 (4 drawdown cero)");
    expect(node.querySelector(".comparison-table-region")).not.toBeNull();
  });

  it("shows the frozen risk policy and the retained cost record as text", () => {
    const node = section(journeyPresentation([row(recorded)]));
    expect(node.textContent).toContain("Drawdown máximo permitido (% capital inicial)");
    expect(node.textContent).toContain("35");
    expect(node.querySelector("b")).toBeNull();
    expect(node.textContent).toContain("<b>hostil</b>");
    expect(node.textContent).toContain("divisa no documentada");
  });

  // T8: only a declared policy guarantees the evidenced opening capital (robustness/input.py);
  // a legacy or unrecorded policy may have used the configured reference amount.
  it.each([
    ["recorded", { status: "declared", value: policy }, "Beneficio neto (% capital inicial)",
      "Porcentajes de beneficio y drawdown sobre el capital inicial registrado (1.000,00 EUR), no sobre el pico."],
    ["reference", { status: "not_declared", value: null }, "Beneficio neto (% capital de referencia)",
      "Porcentajes de beneficio y drawdown sobre el capital de referencia del criterio heredado (1.000,00 EUR): el depósito inicial de las operaciones o el capital configurado, sin verificar como capital inicial registrado; no sobre el pico."],
    ["unverified", { status: "malformed", value: null }, "Beneficio neto (% capital de referencia)",
      "Porcentajes de beneficio y drawdown sobre el capital de referencia (1.000,00 EUR); sin una política de riesgo registrada no se puede verificar su procedencia; no sobre el pico."],
  ])("labels the calculation capital as %s", (basis, riskPolicy, head, note) => {
    const node = section(journeyPresentation([row({ ...recorded, risk_policy: riskPolicy })], { monteCarloCurrency: "EUR" }));
    const basisNote = node.querySelector("[data-capital-basis]");
    expect(basisNote.dataset.capitalBasis).toBe(basis);
    expect(basisNote.textContent).toContain(note);
    expect([...node.querySelectorAll("thead th")].map((th) => th.textContent)[1]).toBe(head);
    if (basis !== "recorded") expect(node.textContent).not.toContain("capital inicial registrado (");
    expect([...node.querySelectorAll(".mc-distribution-table tbody tr")][1].children[1].textContent).toBe("50,00 %");
  });

  // T8 correction: the storage projection calls ANY retained dictionary "declared". Only
  // a structurally complete declaration is evidence of the policy that decided; a partial,
  // mistyped or unknown-status record is unreadable, never a recorded capital, a disabled
  // ruin limit or applied thresholds.
  const enabledPolicy = { ...policy, ruin_enabled: true, ruin_critical_loss_pct: 40, ruin_max_frequency_pct: 1 };
  const verdictFor = (riskPolicy) => {
    const node = host(journeyPresentation([row({ ...recorded, risk_policy: riskPolicy })], { monteCarloCurrency: "EUR" }));
    const mc = node.querySelector(".mc-distribution");
    return { node, ruin: node.querySelector("[data-ruin-control]").dataset.ruinControl,
      basis: mc.querySelector("[data-capital-basis]").dataset.capitalBasis,
      cells: [...mc.querySelectorAll(".mc-distribution-table tbody td")].map((td) => td.textContent),
      verdict: [...node.querySelectorAll("dt")].find((dt) => dt.textContent === "Resultado")?.nextElementSibling.textContent };
  };
  it.each([
    ["a partial dictionary", { status: "declared", value: { version: 1, max_drawdown_pct: "35" } }],
    ["an array", { status: "declared", value: [35, 90] }],
    ["a null declaration", { status: "declared", value: null }],
    ["an enabled limit without its maximum", { status: "declared", value: { ...enabledPolicy, ruin_max_frequency_pct: null } }],
    ["a textual ruin flag", { status: "declared", value: { ...policy, ruin_enabled: "false" } }],
    ["an unknown version", { status: "declared", value: { ...policy, version: 2 } }],
    ["an unknown status", { status: "pinned", value: policy }],
  ])("treats %s as unreadable policy evidence", (_name, riskPolicy) => {
    const unreadable = verdictFor(riskPolicy);
    const complete = verdictFor({ status: "declared", value: policy });
    expect(unreadable.ruin).toBe("unknown");
    expect(unreadable.basis).toBe("unverified");
    const policyBlock = unreadable.node.querySelector(".mc-distribution").textContent;
    expect(policyBlock).toContain("La política de riesgo registrada no cumple su formato.");
    expect(policyBlock).not.toContain("Límite de ruina");
    expect(policyBlock).not.toContain("rige el criterio heredado");
    expect(unreadable.cells).toEqual(complete.cells);
    expect(unreadable.verdict).toBe(complete.verdict);
  });

  it.each([
    ["applied", "recorded", { status: "declared", value: enabledPolicy }],
    ["descriptive", "recorded", { status: "declared", value: policy }],
    ["legacy", "reference", { status: "not_declared", value: null }],
    ["unknown", "unverified", { status: "not_recorded", value: null }],
  ])("keeps a %s ruin note for complete or genuinely absent evidence", (ruin, basis, riskPolicy) => {
    const shown = verdictFor(riskPolicy);
    expect([shown.ruin, shown.basis]).toEqual([ruin, basis]);
  });

  it("keeps an older result not recorded and a corrupted one malformed", () => {
    expect(section(journeyPresentation([row({ distribution: { status: "not_recorded", value: null } })])).dataset.distribution).toBe("not-recorded");
    expect(section(journeyPresentation([row({})])).dataset.distribution).toBe("not-recorded");
    const bad = section(journeyPresentation([row({ distribution: { status: "malformed", value: null } })]));
    expect(bad.dataset.distribution).toBe("malformed");
    expect(bad.querySelector("table")).toBeNull();
  });
});

describe("T4.4 the retained cost record in the journey is readable", () => {
  const LEVELS = [50, 60, 70, 80, 90, 92, 95, 97, 98, 99];
  const metric = { name: "net_profit", unit: "account_currency", tail: "lower", original: 1,
    original_unavailable_reason: null, quantiles: LEVELS.map((level) => 100 - level),
    worst_observed: -1, evaluated: 4, defined: 4, unavailable: 0, unavailable_reasons: {} };
  const record = {
    model: "additional_adverse_cost_v1",
    declaration: { version: 1, account_currency: "USD", spread_extra_points_min: 1,
      spread_extra_points_max: 3, swap_extra_per_lot_night_min: 0.1,
      swap_extra_per_lot_night_max: 0.4, clock_basis: "broker_server", rollover_cutoff: "00:00",
      cutoff_weekday_multipliers: [1, 1, 1, 3, 1, 0, 0], valid_from: "2015-01-01",
      valid_to: "2030-12-31", source: "<b>hostil</b>", observed_at_utc: "2015-01-01T00:00:00Z",
      future_field: "kept" },
    instrument: { account_currency: "USD", currency_profit: "USD", trade_calc_mode: 0,
      profile_sha256: "f".repeat(64) },
    coverage: { trades: 180, covered_trades: 180, charged_trades: 60, total_charge_nights: 75,
      total_lot_charge_nights: 7.5 },
    limitations: ["not_a_historical_reconstruction", "future_limit_code"],
  };
  const row = { key: "monte_carlo", available: true, real_max_drawdown: 12, passed: true,
    result_json: { available: true, value: { n_simulations: 4, prob_end_negative: 0.25, cost_stress: record } },
    distribution: { status: "recorded", value: { version: 1, levels: LEVELS,
      capital: { amount: 1000, basis: "initial_capital" }, metrics: [metric] } },
    risk_policy: { status: "not_declared", value: null } };
  const facts = () => {
    const node = host(journeyPresentation([row])).querySelector(".mc-cost-context");
    const pairs = Object.fromEntries([...node.querySelectorAll("tbody th[scope='row']")].map((th) => [th.textContent, th.nextElementSibling.textContent]));
    return { node, pairs };
  };

  it("labels declared values with units and the weekday order", () => {
    const { pairs } = facts();
    expect(pairs["Puntos de spread adicionales por operación (mín.–máx.)"]).toBe("1 – 3 puntos por operación");
    expect(pairs["Swap adicional por lote y noche de cargo (mín.–máx.)"]).toBe("0,1 – 0,4 USD por lote y noche de cargo");
    expect(pairs["Multiplicadores por día del corte (lunes a domingo)"]).toBe(
      "lunes ×1 · martes ×1 · miércoles ×1 · jueves ×3 · viernes ×1 · sábado ×0 · domingo ×0");
    expect(pairs["Operaciones cubiertas"]).toBe("180 / 180");
    expect(Object.keys(pairs)).not.toContain("spread_extra_points_min");
  });

  it("explains known limitations, keeps unknown codes/fields and escapes the source", () => {
    const { node, pairs } = facts();
    const items = [...node.querySelectorAll("li")].map((li) => li.textContent);
    expect(items).toContain("No es una reconstrucción del historial de spread ni de swap.");
    expect(items).toContain("future_limit_code");
    expect(pairs["Dato registrado sin etiqueta · future_field"]).toBe("kept");
    expect(node.querySelector("b")).toBeNull();
    expect(pairs.Fuente).toBe("Fuente<b>hostil</b>");
    expect(node.querySelector(".mc-cost-context details").open).toBe(false);
  });
});

describe("FX5 the retained conversion in the journey is a compact summary", () => {
  const LEVELS = [50, 60, 70, 80, 90, 92, 95, 97, 98, 99];
  const metric = { name: "net_profit", unit: "account_currency", tail: "lower", original: 1,
    original_unavailable_reason: null, quantiles: LEVELS.map((level) => 100 - level),
    worst_observed: -1, evaluated: 4, defined: 4, unavailable: 0, unavailable_reasons: {} };
  const ROUTE = "Ruta de conversión (tramo y precio usado)";
  const leg = (symbol, base, profit, side) => ({ symbol, currency_base: base, currency_profit: profit, side });
  const record = (route, extra = {}) => ({
    model: "additional_adverse_cost_v2",
    declaration: { version: 1, account_currency: "USD", source: "fuente" },
    instrument: { account_currency: "USD", currency_profit: "JPY", trade_calc_mode: 0, profile_sha256: "f".repeat(64) },
    coverage: { trades: 1, covered_trades: 1 },
    limitations: ["quote_freshness_limit_not_tick_completeness", "net_pnl_and_account_currency_swap_not_converted"],
    conversion: {
      evidence_sha256: "a".repeat(64),
      policy: { version: 1, quote: "latest_at_or_before_close", max_quote_age_seconds: 60,
        pay_profit_currency: "ask_for_profit_base_leg_and_one_over_bid_for_inverse_leg",
        forward_fill: "none_outside_evidence_window" },
      route,
      trades: [{ close_utc: "2020-03-02T11:00:00Z", rate: 0.008,
        legs: [{ symbol: "USDJPY", side: "bid_inverse", quote_time_utc: "2020-03-02T10:59:30Z", price: 125 }] }],
      converted_trades: 1,
      ...extra,
    },
  });
  const facts = (cost) => {
    const row = { key: "monte_carlo", available: true, real_max_drawdown: 12, passed: true,
      result_json: { available: true, value: { n_simulations: 4, prob_end_negative: 0.25, cost_stress: cost } },
      distribution: { status: "recorded", value: { version: 1, levels: LEVELS,
        capital: { amount: 1000, basis: "initial_capital" }, metrics: [metric] } },
      risk_policy: { status: "not_declared", value: null } };
    const node = host(journeyPresentation([row])).querySelector(".mc-cost-context");
    const pairs = Object.fromEntries([...node.querySelectorAll("tbody th[scope='row']")].map((th) => [th.textContent, th.nextElementSibling.textContent]));
    return { node, pairs };
  };

  it("names currencies, route side, quote policy, evidence and count without quotes", () => {
    const { node, pairs } = facts(record([leg("USDJPY", "USD", "JPY", "bid_inverse")]));
    expect(pairs["Conversión del costo (beneficio → cuenta)"]).toBe("JPY → USD");
    expect(pairs[ROUTE]).toBe("USDJPY (USD/JPY, 1/bid)");
    expect(pairs["Cotización aplicada en cada cierre"]).toBe(
      "última registrada al cierre o antes, como máximo 60 s antes; sin relleno fuera de la ventana de evidencia");
    expect(pairs["Evidencia de conversión (sha256)"]).toBe("a".repeat(64));
    expect(pairs["Operaciones convertidas"]).toBe("1");
    expect(node.textContent).not.toContain("2020-03-02T10:59:30Z");
    const items = [...node.querySelectorAll("li")].map((li) => li.textContent);
    expect(items).toContain("El límite de antigüedad de la cotización no prueba que se hayan observado todos los ticks.");
    expect(items).toContain("El resultado neto y el swap en moneda de la cuenta no se convierten.");
  });

  it("labels the session-gap policy and retains the bound", () => {
    const cost = record([leg("USDJPY", "USD", "JPY", "bid_inverse")]);
    cost.conversion.policy.quote = "latest_at_or_before_close_or_session_gap";
    cost.conversion.policy.max_session_gap_quote_age_seconds = 345600;
    const { pairs } = facts(cost);
    expect(pairs["Cotización aplicada en cada cierre"]).toContain("hasta 96 h antes");
    expect(pairs["Dato registrado sin etiqueta · conversion.policy.max_session_gap_quote_age_seconds"]).toBe("345600");
  });

  it("reads a suffixed cross from metadata, escapes it and keeps unknown fields", () => {
    const cross = facts(record([leg("USDCAD.x", "USD", "CAD", "bid_inverse"), leg("GBPUSD.x", "GBP", "USD", "ask")])).pairs;
    expect(cross[ROUTE]).toBe("USDCAD.x (USD/CAD, 1/bid) × GBPUSD.x (GBP/USD, ask)");
    const { node, pairs } = facts(record([leg("<b>X</b>", "USD", "JPY", "ask")], { future_key: "kept" }));
    expect(node.querySelector("b")).toBeNull();
    expect(pairs[ROUTE]).toBe("<b>X</b> (USD/JPY, ask)");
    expect(pairs["Dato registrado sin etiqueta · conversion.future_key"]).toBe("kept");
  });

  // Independent-verification regressions (FX5): an unexpected shape stays visible.
  const probeRecord = () => record([leg("USDJPY", "USD", "JPY", "bid_inverse")]);
  const probeNode = (cost) => facts(cost).node;

  it.each(["leg-key", "quote", "forward_fill", "side", "evidence_sha256",
    "converted_trades", "toString", "array-leg"])("FX5 retains %s", (key) => {
    const cost = probeRecord(), c = cost.conversion, marker = "FX5-KEEP-ME";
    if (key === "leg-key") c.route[0].broker_note = marker;
    else if (key === "array-leg") c.route = [[marker]];
    else if (key === "toString") c.policy[key] = marker;
    else if (["quote", "forward_fill"].includes(key)) c.policy[key] = { custom: marker };
    else if (key === "side") c.route[0].side = { custom: marker };
    else c[key] = { custom: marker };
    expect(probeNode(cost).textContent).toContain(marker);
  });
});

describe("sensitivity point table: shared table idiom and column sorting", () => {
  const point = (index, offset, params) => ({ index, offset, params });
  const metric = (index, values) => ({ index, net_profit: 1, profit_factor: 1.25, expected_payoff: 2, max_drawdown: 3, max_drawdown_percent: 4, total_trades: 10, ...values });
  function row(overrides = {}) {
    return { key: "sensitivity", available: true, baseline_net_profit: 10, robust_point_fraction: 1,
      grid_points_json: { value: [point(1, -1, { lookback: 9 }), point(2, 0, { lookback: 10 }), point(3, 1, { lookback: 100 }), point(4, 2, { lookback: 8 })] },
      grid_metrics_json: { value: [
        metric(1, { net_profit: 5 }), metric(2, { net_profit: -3 }), metric(3, { net_profit: 12 }), metric(4, { net_profit: 0.1 + 0.2 }),
      ] }, ...overrides };
  }
  const mount = (data = row()) => {
    const node = host(journeyPresentation([data]));
    bindSortableTables(node);
    return node;
  };
  const order = (node) => [...node.querySelectorAll(".sensitivity-point-table tbody tr")].map((tr) => tr.dataset.pointIndex);
  const header = (node, label) => [...node.querySelectorAll(".sensitivity-point-table thead th")].find((th) => th.textContent.startsWith(label));
  const press = (node, label) => header(node, label).querySelector("button.sort-button").click();

  it("wraps the table in the shared region and marks the numeric cells", () => {
    const node = mount();
    const region = node.querySelector(".sensitivity-table-region");
    const table = region.querySelector("table");
    expect(region.classList.contains("data-table-wrap")).toBe(true);
    expect(table.classList.contains("data-table")).toBe(true);
    expect(table.querySelector("caption").textContent).toContain("Sensibilidad · valores conservados por punto.");
    expect(table.querySelectorAll("thead")).toHaveLength(1);
    for (const field of ["offset", "net_profit", "profit_factor", "max_drawdown_percent", "total_trades"]) {
      expect(table.querySelector(`td[data-field="${field}"]`).classList.contains("num"), field).toBe(true);
    }
    expect(node.querySelector('[data-comparison-table], .comparison-table')).toBeNull();
  });

  it("puts one aria-sort button in every column header, unsorted by default and in the original order", () => {
    const node = mount();
    const heads = [...node.querySelectorAll(".sensitivity-point-table thead th")];
    expect(heads.length).toBeGreaterThan(8);
    for (const th of heads) {
      expect(th.getAttribute("aria-sort")).toBe("none");
      expect(th.querySelectorAll("button.sort-button")).toHaveLength(1);
      expect(th.querySelector("button").getAttribute("type")).toBe("button");
    }
    expect(header(node, "Beneficio neto").querySelector("button").textContent).toBe("Beneficio neto");
    expect(order(node)).toEqual(["1", "2", "3", "4"]);
  });

  it("cycles ascending, descending and back to the default order, one active column at a time", () => {
    const node = mount();
    press(node, "Beneficio neto");
    expect(header(node, "Beneficio neto").getAttribute("aria-sort")).toBe("ascending");
    expect(order(node)).toEqual(["2", "4", "1", "3"]);
    press(node, "Beneficio neto");
    expect(header(node, "Beneficio neto").getAttribute("aria-sort")).toBe("descending");
    expect(order(node)).toEqual(["3", "1", "4", "2"]);
    press(node, "Factor de beneficio");
    expect(header(node, "Beneficio neto").getAttribute("aria-sort")).toBe("none");
    expect(header(node, "Factor de beneficio").getAttribute("aria-sort")).toBe("ascending");
    press(node, "Factor de beneficio"); press(node, "Factor de beneficio");
    expect(header(node, "Factor de beneficio").getAttribute("aria-sort")).toBe("none");
    expect(order(node)).toEqual(["1", "2", "3", "4"]);
  });

  it("sorts by the underlying number, never by the formatted text, and keeps ties stable", () => {
    const node = mount();
    press(node, "Índice y vínculo");
    expect(order(node)).toEqual(["1", "2", "3", "4"]);
    // lookback 8, 9, 10, 100 sorts as numbers (a text sort would put 10 and 100 before 8).
    press(node, "lookback");
    expect(order(node)).toEqual(["4", "1", "2", "3"]);
    press(node, "Factor de beneficio");
    expect(order(node)).toEqual(["1", "2", "3", "4"]);
    press(node, "Factor de beneficio");
    expect(order(node)).toEqual(["1", "2", "3", "4"]);
    const cell = node.querySelector('tr[data-point-index="4"] td[data-field="net_profit"]');
    expect(cell.dataset.sortValue).toBe(String(0.1 + 0.2));
    expect(cell.textContent).toBe("0,3");
  });

  it("places missing values last in both directions and never turns them into zero", () => {
    const data = row({ grid_metrics_json: { value: [metric(1, { net_profit: 5 }), metric(2, { net_profit: -3 }), metric(3, { net_profit: 12 }), metric(4, { net_profit: 7, profit_factor: null })] } });
    const node = mount(data);
    expect(node.querySelector('tr[data-point-index="4"] td[data-field="profit_factor"]').hasAttribute("data-sort-value")).toBe(false);
    press(node, "Factor de beneficio");
    expect(order(node).at(-1)).toBe("4");
    press(node, "Factor de beneficio");
    expect(order(node).at(-1)).toBe("4");
  });

  it("escapes hostile parameter names in the headers and cells", () => {
    const hostile = "<script>alert(1)</script>";
    const data = row({ grid_points_json: { value: [point(1, -1, { [hostile]: "a" }), point(2, 0, { [hostile]: "b" }), point(3, 1, { [hostile]: "c" }), point(4, 2, { [hostile]: "d" })] } });
    const node = mount(data);
    expect(node.querySelector("script")).toBeNull();
    expect(node.querySelector(".sensitivity-point-table").textContent).toContain(hostile);
    press(node, "Índice y vínculo");
    expect(node.querySelector("script")).toBeNull();
  });

  it("binds once per root, so a re-render cannot double-toggle a header", () => {
    const node = mount();
    bindSortableTables(node);
    press(node, "Beneficio neto");
    expect(header(node, "Beneficio neto").getAttribute("aria-sort")).toBe("ascending");
  });
});

describe("T5 Monte Carlo ladders and the shared table idiom", () => {
  const LEVELS = [50, 60, 70, 80, 90, 92, 95, 97, 98, 99];
  const metric = (name, unit, tail, overrides = {}) => ({ name, unit, tail, original: 12.5, original_unavailable_reason: null,
    quantiles: LEVELS.map((level) => (tail === "lower" ? 100 - level : level)), worst_observed: tail === "lower" ? -1 : 100,
    evaluated: 4, defined: 4, unavailable: 0, unavailable_reasons: {}, ...overrides });
  const empty = metric("return_to_drawdown", "ratio", "lower", { original: null, original_unavailable_reason: "zero_drawdown",
    quantiles: LEVELS.map(() => null), worst_observed: null, defined: 0, unavailable: 4, unavailable_reasons: { zero_drawdown: 4 } });
  const partial = metric("max_drawdown", "account_currency", "upper", { quantiles: [10, 20.25, 30, null, 50, 60, 70, 80, 90, 99.5], original: 15.5, worst_observed: 123.4, defined: 3, unavailable: 1 });
  const distribution = (metrics) => ({ version: 1, levels: LEVELS, capital: { amount: 1000, basis: "initial_capital" }, metrics });
  const policy = { version: 1, max_drawdown_pct: 35, drawdown_percentile: 90, min_profit_p10_pct: -30, ruin_enabled: false, ruin_critical_loss_pct: null, ruin_max_frequency_pct: null };
  const cost = { model: "additional_adverse_cost_v1", declaration: { version: 1, account_currency: "USD", source: "<script>alert(1)</script>" }, coverage: { trades: 3, covered_trades: 3 }, limitations: ["not_a_historical_reconstruction"] };
  const row = (metrics = [metric("net_profit_pct", "percent_of_initial_capital", "lower"), partial, empty], extra = {}) => ({ key: "monte_carlo", available: true, real_max_drawdown: 12, passed: true,
    result_json: { available: true, value: { n_simulations: 4, prob_end_negative: 0.25, cost_stress: cost } },
    distribution: { status: "recorded", value: distribution(metrics) }, risk_policy: { status: "declared", value: policy }, ...extra });
  const mount = (data = row()) => host(journeyPresentation([data], { monteCarloCurrency: "EUR" }));
  const X = (value, values) => { const low = Math.min(...values), high = Math.max(...values); return 16 + (high === low ? 0.5 : (value - low) / (high - low)) * 328; };

  it("gives Original its own lane and keeps every label inside the viewBox at the phone label size", () => {
    for (const plot of mount().querySelectorAll(".mc-distribution svg.ladder-plot")) expectLabelLanesFit(plot);
    const marked = mount().querySelector('.mc-distribution svg.ladder-plot');
    const labels = [...marked.querySelectorAll("text.ladder-label")].map((text) => [text.textContent, Number(text.getAttribute("y"))]);
    expect(labels.map(([name]) => name)).toEqual(["Original", "Peor observado"]);
    const trackY = Number(marked.querySelector(".ladder-range").getAttribute("y1"));
    expect(labels[0][1]).toBeLessThan(trackY - 17);
  });

  it("preserves coincident values and horizontal positions (S76)", () => {
    const data = {
      key: "monte_carlo", available: true, passed: true,
      result_json: { n_simulations: 10, profit_p10: 1, profit_p50: 1, profit_p90: 1, dd_p50: 1, dd_p80: 1, dd_p90: 1, dd_p95: 1 },
      distribution: { status: "recorded", value: { capital: { amount: 100 }, levels: [50, 90, 95],
        metrics: [{ name: "net_profit", unit: "account_currency", original: 1, quantiles: [1, 1, 1], worst_observed: 1, defined: 10, evaluated: 10, unavailable: 0 }] } },
    };
    const node = host(journeyPresentation([data]));
    expect(node.querySelectorAll("svg.ladder-plot")).toHaveLength(3);
    for (const dot of node.querySelectorAll(".ladder-plot circle")) expect(Number(dot.getAttribute("cx"))).toBe(180);
    for (const marker of node.querySelectorAll("[data-marker]")) expect(Number(marker.dataset.x)).toBe(180);
    expect(node.querySelector(".ladder-readout").textContent).toBe("Original: 1 · Nivel 50 %: 1 · Nivel 95 %: 1 · Peor observado: 1");
  });

  it("draws one ladder per stored metric, in order, with an accessible name", () => {
    const node = mount();
    const figures = [...node.querySelectorAll(".mc-distribution figure.mc-ladder")];
    expect(figures.map((figure) => figure.dataset.metric)).toEqual(["net_profit_pct", "max_drawdown", "return_to_drawdown"]);
    expect(node.querySelector(".mc-distribution .ladder-legend").textContent).toMatch(/Nivel.*Secuencia original.*Peor observado/);
    const svg = figures[0].querySelector("svg.ladder-plot");
    expect(svg.getAttribute("role")).toBe("img");
    expect(svg.getAttribute("aria-label")).toContain("Beneficio neto (% capital inicial)");
  });

  it("places each level on the row's own min..max axis and keeps original and worst as labelled markers", () => {
    const [figure] = mount().querySelectorAll(".mc-ladder");
    const m = metric("net_profit_pct", "percent_of_initial_capital", "lower");
    const values = [...m.quantiles, m.original, m.worst_observed];
    const dots = [...figure.querySelectorAll("circle[data-level]")];
    expect(dots.map((dot) => dot.dataset.level)).toEqual(LEVELS.map(String));
    dots.forEach((dot, index) => expect(Number(dot.getAttribute("cx")), `level ${LEVELS[index]}`).toBeCloseTo(X(m.quantiles[index], values), 1));
    const original = figure.querySelector("[data-marker='original']"), worst = figure.querySelector("[data-marker='worst_observed']");
    expect(original.tagName.toLowerCase()).not.toBe("circle");
    expect(worst.tagName.toLowerCase()).not.toBe("circle");
    expect(Number(original.getAttribute("data-x"))).toBeCloseTo(X(12.5, values), 1);
    expect(Number(worst.getAttribute("data-x"))).toBeCloseTo(16, 1);
    const labels = [...figure.querySelectorAll("svg text")].map((text) => text.textContent);
    expect(labels).toContain("Original");
    expect(labels).toContain("Peor observado");
  });

  it("prints the persisted values exactly as the table does and lists them in the aria-label", () => {
    const node = mount();
    const table = [...node.querySelectorAll(".mc-distribution-table tbody tr")].map((tr) => [...tr.children].map((cell) => cell.textContent));
    const figure = node.querySelector("[data-metric='max_drawdown']");
    const column = 2;
    const readout = figure.querySelector(".ladder-readout").textContent;
    expect(readout).toContain(`Original: ${table[0][column]}`);
    expect(readout).toContain(`Nivel 50 %: ${table[1][column]}`);
    expect(readout).toContain(`Nivel 99 %: ${table[10][column]}`);
    expect(readout).toContain(`Peor observado: ${table[11][column]}`);
    const label = figure.querySelector("svg").getAttribute("aria-label");
    expect(label).toContain(`secuencia original ${table[0][column]}`);
    expect(label).toContain(`peor observado ${table[11][column]}`);
    LEVELS.forEach((level, index) => expect(label).toContain(`nivel ${level} %: ${table[index + 1][column]}`));
    expect(table[0][column]).toBe("15,5");
    expect(table[4][column]).toBe("No disponible");
  });

  it("shows a missing level as unavailable, never as zero, and keeps the coverage counts", () => {
    const node = mount();
    const figure = node.querySelector("[data-metric='max_drawdown']");
    expect(figure.querySelectorAll("circle[data-level]")).toHaveLength(9);
    expect(figure.querySelector("circle[data-level='80']")).toBeNull();
    expect(figure.querySelector("svg").getAttribute("aria-label")).toContain("nivel 80 %: No disponible");
    expect(figure.querySelector(".ladder-readout").textContent).toContain("Niveles no disponibles: 80 %");
    expect(figure.querySelector("figcaption").textContent).toContain("Simulaciones definidas / evaluadas: 3 / 4");
    expect(figure.querySelector("figcaption").textContent).toContain("No disponibles: 1");
    const none = node.querySelector("[data-metric='return_to_drawdown']");
    expect(none.querySelector("svg")).toBeNull();
    expect(none.querySelector(".unavailable").textContent).toContain("No disponible");
    expect(none.querySelector("figcaption").textContent).toContain("0 / 4 (4 drawdown cero)");
    expect(none.querySelector("figcaption").textContent).toContain("No disponibles: 4");
  });

  it("draws no fan, cone or path and keeps the honesty copy verbatim", () => {
    const node = mount();
    expect(node.querySelectorAll("svg path, svg polygon, svg polyline, [class*='fan'], [class*='cone'], [data-fan]")).toHaveLength(0);
    expect(node.querySelectorAll("[style]")).toHaveLength(0);
    for (const text of ["Percentiles persistidos, no una distribución reconstruida.", "Cada columna se resume por separado; una fila no es una simulación conjunta."]) expect(node.textContent).toContain(text);
    expect(host(journeyPresentation([{ ...row(), distribution: { status: "not_recorded", value: null } }])).textContent).toContain("Distribución no registrada");
    expect(node.querySelector(".mc-distribution figure")).not.toBeNull();
  });

  it("lists the persisted result_json percentiles with an explicit unavailable slot", () => {
    const node = host(journeyPresentation([{ key: "monte_carlo", available: true, result_json: { value: { n_simulations: 10, profit_p10: -5, profit_p90: 30, dd_p95: 12 } } }]));
    const profit = node.querySelector('.ladder-plot[data-measure="balance"]');
    expect([...profit.querySelectorAll("[data-quantile]")].map((group) => group.dataset.quantile)).toEqual(["P10", "P90"]);
    expect(profit.getAttribute("aria-label")).toContain("P50 No disponible");
    const profitRow = node.querySelector(".percentile-row:not([data-measure])");
    expect([...profitRow.children].map((cell) => cell.textContent)).toEqual(["P10-5,00", "P50No disponible", "P9030,00"]);
    expect(profitRow.children[1].classList.contains("cell-null")).toBe(true);
    const dotX = [...profit.querySelectorAll("circle")].map((circle) => Number(circle.getAttribute("cx")));
    expect(dotX).toEqual([16, 344]);
  });

  it("gives the risk policy and the cost record the shared table idiom with unchanged labels", () => {
    const node = mount();
    const tables = [...node.querySelectorAll(".mc-distribution .mc-facts-table")];
    expect(tables).toHaveLength(2);
    for (const table of tables) {
      expect(table.classList.contains("data-table")).toBe(true);
      expect(table.closest(".data-table-wrap")).not.toBeNull();
      expect(table.querySelector("caption")).not.toBeNull();
      expect([...table.querySelectorAll("thead th")].every((th) => th.getAttribute("scope") === "col")).toBe(true);
      expect(table.querySelectorAll("tbody th[scope='row']").length).toBe(table.querySelectorAll("tbody tr").length);
    }
    expect([...tables[0].querySelectorAll("tbody th")].map((th) => th.textContent)).toEqual(["Drawdown máximo permitido (% capital inicial)", "Percentil de drawdown evaluado", "Beneficio neto P10 mínimo (% capital inicial)", "Límite de ruina", "Pérdida crítica (% capital inicial)", "Frecuencia máxima de ruina (% simulaciones)"]);
    expect(tables[0].querySelector("tbody tr:nth-child(4) td").textContent).toBe("no");
    expect([...tables[1].querySelectorAll("tbody th")].map((th) => th.textContent)).toEqual(expect.arrayContaining(["Fuente", "Moneda de la cuenta", "Operaciones cubiertas"]));
  });

  it("applies the idiom to the distribution table without touching its text", () => {
    const node = mount();
    const table = node.querySelector(".mc-distribution-table");
    expect(table.classList.contains("data-table")).toBe(true);
    expect(table.closest(".data-table-wrap")).not.toBeNull();
    expect(node.querySelector(`#${table.getAttribute("aria-describedby")}`).textContent).toContain("Cada columna se resume por separado; una fila no es una simulación conjunta.");
    expect(table.querySelector("tbody tr:nth-child(1) td").classList.contains("num")).toBe(true);
    expect(table.querySelector("tbody tr:nth-child(1) td:nth-child(4)").classList.contains("cell-null")).toBe(true);
  });

  it("renders hostile metric names, cost sources and currencies as text in every new template", () => {
    const hostile = "<script>alert(1)</script>";
    const node = mount(row([metric(hostile, "ratio", "lower")]));
    expect(node.querySelector("script")).toBeNull();
    expect(node.querySelector("figure.mc-ladder").getAttribute("data-metric")).toBe(hostile);
    expect(node.querySelector("figure.mc-ladder figcaption").textContent).toContain(hostile);
    expect(node.querySelector(".mc-cost-context .mc-facts-table").textContent).toContain(hostile);
    expect(host(journeyPresentation([row()], { monteCarloCurrency: hostile })).querySelector("script")).toBeNull();
  });
});

describe("evidence bars (T6)", () => {
  const sens = (metrics, extra = {}) => ({ key: "sensitivity", available: true, baseline_net_profit: 50, robust_point_fraction: 0.75,
    grid_points_json: { value: metrics.map((m, i) => ({ index: i, offset: i === 0 ? 0 : i, params: { lookback: 6 + i } })) },
    grid_metrics_json: { value: metrics.map((m, i) => ({ index: i, ...m })) }, ...extra });
  const render = (row) => host(journeyPresentation([row]));
  const css = readFileSync(`${process.cwd()}/report/final-results/page.css`, "utf8");
  it("draws an explicit zero line, sign classes and a value label on every bar", () => {
    const node = render(sens([{ net_profit: 50 }, { net_profit: -100 }, { net_profit: 0 }]));
    const bars = [...node.querySelectorAll(".evidence-bar")];
    expect(bars.map((bar) => bar.dataset.sign)).toEqual(["positive", "negative", "zero"]);
    for (const bar of bars) expect(bar.querySelectorAll(".bar-zero-line")).toHaveLength(1);
    expect(bars[0].querySelector(".bar-zero-line").getAttribute("x1")).toBe("66.67");
    expect(bars[0].querySelector(".bar-fill.positive").getAttribute("x")).toBe("66.67");
    expect(bars[0].querySelector(".bar-fill.positive").getAttribute("width")).toBe("33.33");
    expect(bars[1].querySelector(".bar-fill.negative").getAttribute("x")).toBe("0");
    expect(bars[1].querySelector(".bar-fill.negative").getAttribute("width")).toBe("66.67");
    expect(bars[2].querySelector(".bar-fill").getAttribute("width")).toBe("0");
    expect(bars.map((bar) => bar.querySelector(".bar-value").textContent)).toEqual(["50,00", "-100,00", "0,00"]);
  });
  it("colours the sign classes with the green and red tokens", () => {
    expect(css).toMatch(/\.bar-track \.positive\s*\{[^}]*fill:\s*var\(--green\)/);
    expect(css).toMatch(/\.bar-track \.negative\s*\{[^}]*fill:\s*var\(--red\)/);
    expect(css).toMatch(/\.bar-track \.bar-zero-line\s*\{[^}]*stroke:\s*var\(--axis\)/);
  });
  it("marks the baseline and shows the robust fraction as a headline", () => {
    const node = render(sens([{ net_profit: 50 }, { net_profit: 80 }]));
    const baseline = node.querySelectorAll('.evidence-bar[data-baseline="true"]');
    expect(baseline).toHaveLength(1);
    expect(node.querySelectorAll(".bar-baseline")).toHaveLength(2);
    const headline = node.querySelector('[data-headline="robust_point_fraction"]');
    expect(headline.textContent).toContain("75,00 %");
    expect(headline.textContent).toContain("Fracción robusta");
  });
  it("keeps a missing metric as a sin dato slot, never zero and never dropped", () => {
    const node = render(sens([{ net_profit: 50 }, { net_profit: null }, { net_profit: Infinity }, { net_profit: -20 }]));
    const bars = [...node.querySelectorAll(".evidence-bar")];
    expect(bars).toHaveLength(4);
    expect(bars.map((bar) => bar.dataset.sign)).toEqual(["positive", "none", "none", "negative"]);
    for (const bar of [bars[1], bars[2]]) {
      expect(bar.dataset.state).toBe("no-data");
      expect(bar.querySelector(".bar-value").textContent).toBe("sin dato");
      expect(bar.querySelector(".bar-fill")).toBeNull();
    }
    expect(node.querySelector(".evidence-bars").getAttribute("aria-label")).toContain("sin dato");
  });
  it("exposes the chart as an image whose label lists every value", () => {
    const node = render(sens([{ net_profit: 50 }, { net_profit: -100 }]));
    const group = node.querySelector(".evidence-bars");
    expect(group.getAttribute("role")).toBe("img");
    expect(group.getAttribute("aria-label")).toContain("50");
    expect(group.getAttribute("aria-label")).toContain("-100");
    expect(node.querySelector(".sensitivity-point-table")).not.toBeNull();
  });
  it("labels walk-forward folds with Spanish dates and headlines the profitable fraction", () => {
    const from = "2024-01-15T00:00:00Z", to = "2024-03-20T00:00:00Z";
    const node = render({ key: "classic_walk_forward", available: true, profitable_fold_fraction: 0.5,
      fold_windows_json: { value: [{ index: 0, from_utc: from, to_utc: to }, { index: 1, from_utc: to, to_utc: "2024-06-01T00:00:00Z" }] },
      fold_metrics_json: { value: [{ index: 0, net: 7 }, { index: 1, net: null }] } });
    const bars = [...node.querySelectorAll(".evidence-bar")];
    expect(bars).toHaveLength(2);
    expect(bars[0].querySelector(".bar-axis-label").textContent).toBe(`${formatSpanishDate(from)} → ${formatSpanishDate(to)}`);
    expect(bars[1].dataset.state).toBe("no-data");
    expect(node.querySelector('[data-headline="profitable_fold_fraction"]').textContent).toContain("50,00 %");
    expect(node.querySelectorAll(".bar-baseline")).toHaveLength(0);
  });
  it("renders a missing fraction as unavailable, not zero", () => {
    const node = render(sens([{ net_profit: 50 }], { robust_point_fraction: null }));
    expect(node.querySelector('[data-headline="robust_point_fraction"]').textContent).toContain("No disponible");
  });
  it("escapes hostile labels and emits no inline style", () => {
    const row = sens([{ net_profit: 5 }, { net_profit: 6 }]);
    row.grid_points_json.value[1] = { index: 1, offset: 1, param_name: "<script>alert(1)</script>", params: { "<script>alert(1)</script>": "<img src=x onerror=alert(1)>" } };
    const html = journeyPresentation([row]);
    const node = host(html);
    expect(node.querySelector("script")).toBeNull();
    expect(node.querySelector("img")).toBeNull();
    expect(html).not.toMatch(/\sstyle=/);
  });
});

describe("J7/J8 sortable comparator: ties and mixed cell types", () => {
  const table = (rows) => {
    const node = document.createElement("div");
    node.innerHTML = `<table data-sortable><thead><tr><th scope="col" aria-sort="none"><button type="button" class="sort-button">ID</button></th><th scope="col" aria-sort="none"><button type="button" class="sort-button">Value</button></th></tr></thead><tbody>${rows.map(([id, value], index) => `<tr data-name="${id}"><td data-sort-value="${index + 1}">${id}</td><td${value === undefined ? "" : ` data-sort-value="${value}"`}>${value ?? ""}</td></tr>`).join("")}</tbody></table>`;
    bindSortableTables(node);
    return node;
  };
  const names = (node) => [...node.querySelectorAll("tbody tr")].map((tr) => tr.dataset.name);
  const press = (node, index) => node.querySelectorAll("button.sort-button")[index].click();

  it("J7: ties among absent values resolve by default order, like finite ties", () => {
    const node = table([["a", undefined], ["b", undefined], ["c", "10"]]);
    press(node, 0); press(node, 0);
    expect(names(node)).toEqual(["c", "b", "a"]);
    press(node, 1);
    expect(names(node)).toEqual(["c", "a", "b"]);
  });

  it("J8: numbers sort by value, then strings, then absent, whatever the other cells hold", () => {
    const node = table([["m5", "-5"], ["p10", "10"], ["m100", "-100"], ["p9", "9"], ["na", "n/a"], ["gap", undefined]]);
    press(node, 1);
    expect(names(node)).toEqual(["m100", "m5", "p9", "p10", "na", "gap"]);
    press(node, 1);
    expect(names(node)).toEqual(["p10", "p9", "m5", "m100", "na", "gap"]);
    press(node, 1);
    expect(names(node)).toEqual(["m5", "p10", "m100", "p9", "na", "gap"]);
  });

  it("mixed numeric, text and absent cells restore default-order ties in both directions and on reset", () => {
    const rows = [["a", undefined], ["b", undefined], ["c", "10"], ["d", "-5"], ["e", "n/a"], ["f", "9"], ["g", "9"]];
    const node = table(rows);
    press(node, 0); press(node, 0); press(node, 1);
    expect(names(node)).toEqual(["d", "f", "g", "c", "e", "a", "b"]);
    press(node, 1);
    expect(names(node)).toEqual(["c", "f", "g", "d", "e", "a", "b"]);
    press(node, 1);
    expect(names(node)).toEqual(rows.map((row) => row[0]));
  });

  it("orders text with the Spanish collation and numeric substrings, not by code units or browser locale", () => {
    // Code units put "item10" before "item9" and "é" after "f"; es collation with numeric
    // reads item9 < item10 and e < é < f.
    const node = table([["i10", "item10"], ["i9", "item9"], ["f", "f"], ["acc", "é"], ["e", "e"]]);
    press(node, 1);
    expect(names(node)).toEqual(["e", "acc", "f", "i9", "i10"]);
    press(node, 1);
    expect(names(node)).toEqual(["i10", "i9", "f", "acc", "e"]);
  });

  it("J8: booleans and JSON strings are strings, ordered by localeCompare among themselves", () => {
    const node = table([["t", "true"], ["n", "7"], ["j", "{&quot;a&quot;:1}"], ["f", "false"]]);
    press(node, 1);
    expect(names(node)).toEqual(["n", "j", "f", "t"]);
    press(node, 1);
    expect(names(node)).toEqual(["n", "t", "f", "j"]);
  });
});
