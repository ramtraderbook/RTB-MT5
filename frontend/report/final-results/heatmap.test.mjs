import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { bindHeatmapNavigation, journeyPresentation } from "./presentation.mjs";

const css = readFileSync(`${process.cwd()}/report/final-results/page.css`, "utf8");
const field = (value) => ({ available: true, value });
function pass(scores) {
  const points = [], metrics = [];
  for (const stop of [1, 2]) for (const ma of [100, 200, 300]) {
    const index = points.length;
    points.push({ index, params: { InpMaPeriod: ma, InpSLAtrMult: stop } });
    metrics.push({ index, net_profit: 10, max_drawdown: 5, total_trades: 30 });
  }
  return { grid_points_json: field(points), grid_metrics_json: field(metrics), scores_json: field(scores), best_index: 4, best_score: 2, objective_name: "net_profit_over_max_drawdown", passed: true };
}
function mount(scores = [1, 2, 3, 1.5, 2, null]) {
  const host = document.createElement("div");
  host.innerHTML = journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [pass(scores)] }]);
  document.body.append(host);
  return host;
}
const key = (cell, name, extra = {}) => cell.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true, ...extra }));

describe("optimization heatmap accessibility and magnitude", () => {
  it("formats noisy parameter values on axes and accessible cells without changing evidence", () => {
    const sample=pass([1,2,3,1,2,3]), points=sample.grid_points_json.value;
    points.forEach(p=>{ if(p.params.InpSLAtrMult===1) p.params.InpSLAtrMult=2.5999999999999996; });
    const host=document.createElement('div'); host.innerHTML=journeyPresentation([{key:'optimization',kind:'optimization',available:true,passes:[sample]}]);
    expect(host.querySelector('.optimization-heatmap').textContent).toContain('2,6');
    expect(host.querySelector('[data-grid-cell="0"]').getAttribute('aria-label')).toContain('2,6');
    expect(host.querySelector('.raw-evidence pre').textContent).toContain('2.5999999999999996');
  });
  it("reveals evidence on hover as well as focus", () => {
    expect(css).toMatch(/\.heatmap-cell:hover \.cell-evidence/);
    expect(css).toMatch(/\.heatmap-cell:focus \.cell-evidence/);
  });
  it("offers a single tab stop: the selected cell", () => {
    const host = mount();
    const cells = [...host.querySelectorAll(".heatmap-cell")];
    expect(cells.filter((c) => c.getAttribute("tabindex") === "0")).toHaveLength(1);
    expect(host.querySelector('.heatmap-cell[tabindex="0"]').dataset.selected).toBe("true");
    expect(cells.filter((c) => c.getAttribute("tabindex") === "-1")).toHaveLength(5);
  });
  it("falls back to the first cell when nothing is selected", () => {
    const host = document.createElement("div");
    const unselected = pass([1, 2, 3, 1.5, 2, 1]);
    unselected.best_index = null;
    host.innerHTML = journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [unselected] }]);
    const stops = host.querySelectorAll('.heatmap-cell[tabindex="0"]');
    expect(stops).toHaveLength(1);
    expect(stops[0]).toBe(host.querySelector(".heatmap-cell"));
  });
  it("moves focus and the tab stop with arrows, Home and End, idempotently", () => {
    const host = mount();
    bindHeatmapNavigation(host);
    bindHeatmapNavigation(host);
    const cells = [...host.querySelectorAll(".heatmap-cell")];
    const start = host.querySelector('.heatmap-cell[tabindex="0"]');
    expect(cells.indexOf(start)).toBe(4);
    key(start, "ArrowLeft");
    expect(document.activeElement).toBe(cells[3]);
    expect(cells.filter((c) => c.getAttribute("tabindex") === "0")).toEqual([cells[3]]);
    key(cells[3], "ArrowUp");
    expect(document.activeElement).toBe(cells[0]);
    key(cells[0], "ArrowRight");
    key(document.activeElement, "ArrowDown");
    expect(document.activeElement).toBe(cells[4]);
    key(cells[4], "ArrowRight");
    expect(document.activeElement).toBe(cells[5]);
    key(cells[5], "ArrowRight");
    expect(document.activeElement).toBe(cells[5]);
    key(cells[5], "Home");
    expect(document.activeElement).toBe(cells[3]);
    key(cells[3], "End");
    expect(document.activeElement).toBe(cells[5]);
    expect(cells.filter((c) => c.getAttribute("tabindex") === "0")).toHaveLength(1);
    // A second binding must not double-handle a key (one step per press).
    key(cells[5], "ArrowLeft");
    expect(document.activeElement).toBe(cells[4]);
  });
  it("unifies the selection label and documents the keyboard", () => {
    const host = mount();
    const legend = host.querySelector(".heatmap-legend").textContent;
    expect(legend).toContain("★ Seleccionada: configuración elegida por el objetivo");
    expect(legend).not.toContain("★ Configuración elegida");
    expect(legend).toContain("no equivalen a pruebas fallidas");
    expect(legend).toContain("flechas");
    expect(host.querySelector('.heatmap-cell[data-selected="true"] small').textContent).toBe("★ Seleccionada");
  });
  it("tints scored cells by normalized score and leaves other cells untouched", () => {
    const host = mount([1, 2, 3, 1.5, 2, null]);
    bindHeatmapNavigation(host);
    const magnitude = (i) => host.querySelector(`[data-grid-cell="${i}"]`).style.getPropertyValue("--magnitude");
    expect(magnitude(0)).toBe("0");
    expect(magnitude(2)).toBe("1");
    expect(magnitude(1)).toBe("0.5");
    expect(host.querySelector('[data-grid-cell="5"]').style.getPropertyValue("--magnitude")).toBe("");
    expect(css).toMatch(/\.heatmap-cell\[data-state="scored"\][^}]*--magnitude/);
  });
  it("uses full magnitude when every scored cell is equal", () => {
    const host = mount([2, 2, 2, 2, 2, 2]);
    bindHeatmapNavigation(host);
    expect(host.querySelector('[data-grid-cell="0"]').style.getPropertyValue("--magnitude")).toBe("1");
  });
});

describe("optimization heatmap under the final-results CSP", () => {
  // backend/src/rtb/api/routes/reports.py serves final-results.html with style-src 'self'
  // and no 'unsafe-inline': inline style attributes are dropped, so markup must carry none.
  it("emits no inline style attribute and carries the magnitude as data", () => {
    const html = journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [pass([1, 2, 3, 1.5, 2, null])] }]);
    expect(html).not.toMatch(/\sstyle=/);
    const host = document.createElement("div");
    host.innerHTML = html;
    expect(host.querySelector('[data-grid-cell="1"]').dataset.magnitude).toBe("0.5");
    expect(host.querySelector('[data-grid-cell="5"]').dataset.magnitude).toBeUndefined();
  });
  it("falls back to the plain scored ground when the binder never runs", () => {
    expect(css).toMatch(/\.heatmap-cell\[data-state="scored"\]\s*\{[^}]*var\(--magnitude, \.25\)/);
    expect(css).not.toContain('[style*="--magnitude"]');
  });
});

describe("optimization heatmap roving tab stop edge cases", () => {
  it("moves into the nearest occupied half-plane when its column has no next cell", () => {
    const host = document.createElement("div");
    const input = pass([1, 2, 3, 1.5, 2, null]);
    input.grid_points_json.value = input.grid_points_json.value.filter(p => [0, 4].includes(p.index));
    host.innerHTML = journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [input] }]);
    document.body.append(host);
    bindHeatmapNavigation(host);
    const first = host.querySelector('[data-grid-cell="0"]');
    const second = host.querySelector('[data-grid-cell="1"]');
    first.focus(); key(first, "ArrowDown");
    expect(document.activeElement).toBe(second);
    expect(second.getAttribute("tabindex")).toBe("0");
    key(second, "ArrowUp");
    expect(document.activeElement).toBe(first);
  });
  it("moves the tab stop to a cell focused by pointer", () => {
    const host = mount();
    bindHeatmapNavigation(host);
    const cells = [...host.querySelectorAll(".heatmap-cell")];
    cells[1].focus();
    expect(cells.filter((c) => c.getAttribute("tabindex") === "0")).toEqual([cells[1]]);
  });
  it("keeps every point of a duplicated configuration reachable by keyboard", () => {
    const host = document.createElement("div");
    const duplicated = pass([1, 2, 3, 1.5, 2, null, 1]);
    duplicated.grid_points_json.value.push({ index: 6, params: { InpMaPeriod: 100, InpSLAtrMult: 1 } });
    duplicated.grid_metrics_json.value.push({ index: 6, net_profit: 10, max_drawdown: 5, total_trades: 30 });
    host.innerHTML = journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [duplicated] }]);
    document.body.append(host);
    bindHeatmapNavigation(host);
    const shared = [...host.querySelector(".optimization-heatmap tbody td").querySelectorAll(".heatmap-cell")];
    expect(shared).toHaveLength(2);
    shared[0].focus();
    key(shared[0], "ArrowRight");
    expect(document.activeElement).toBe(shared[1]);
  });
});

describe("optimization heatmap legend, values, axes and marker (T4)", () => {
  const cellText = (host, index) => host.querySelector(`[data-grid-cell="${index}"] strong`).textContent;
  it("prints the gradient legend extremes from the rendered scored cells", () => {
    const host = mount([1, 2, 3, 1.5, 2, null]);
    const scale = host.querySelector(".heatmap-scale");
    expect(scale).not.toBeNull();
    const scored = [...host.querySelectorAll('.heatmap-cell[data-state="scored"]')];
    const byMagnitude = [...scored].sort((a, b) => Number(a.dataset.magnitude) - Number(b.dataset.magnitude));
    expect(scale.querySelector("[data-scale-min]").textContent).toBe(byMagnitude[0].querySelector("strong").textContent);
    expect(scale.querySelector("[data-scale-max]").textContent).toBe(byMagnitude.at(-1).querySelector("strong").textContent);
    expect(scale.querySelector(".scale-bar").hasAttribute("style")).toBe(false);
    expect(scale.querySelector(".scale-bar").getAttribute("aria-hidden")).toBe("true");
  });
  it("draws the gradient bar in CSS over the scored hue, never inline", () => {
    expect(css).toMatch(/\.scale-bar\s*\{[^}]*linear-gradient\([^}]*color-mix\(in srgb, var\(--scored-hue\)[^}]*var\(--paper\)/);
    expect(css).not.toMatch(/\.scale-bar\s*\{[^}]*#[\da-f]{3,8}\b/i);
  });
  it("omits the gradient legend when no cell is scored", () => {
    const host = mount([null, null, null, null, null, null]);
    expect(host.querySelector(".heatmap-scale")).toBeNull();
  });
  it("shows net and score as text per cell, hidden below 768 px by CSS only", () => {
    const host = mount([1, 2, 3, 1.5, 2, null]);
    const figures = host.querySelector('[data-grid-cell="2"] .cell-figures');
    expect(figures.textContent).toContain("Neto 10");
    expect(figures.textContent).not.toContain("Puntuación 3 ×");
    expect(cellText(host, 2)).toBe("3 ×");
    expect(host.querySelector(".heatmap-legend").closest("details:not([open])")).not.toBeNull();
    expect(host.querySelector(".heatmap-key").closest(".heatmap-wrap")).toBeNull();
    expect(host.querySelector('[data-grid-cell="5"] .cell-figures').textContent).not.toContain("Puntuación");
    expect(host.innerHTML).not.toMatch(/\sstyle=/);
    expect(css).toMatch(/@media \(max-width: 767px\)[^{]*\{[^}]*\.cell-figures\s*\{\s*display:\s*none/);
    // The evidence stays reachable for assistive technology when the text is hidden.
    expect(host.querySelector('[data-grid-cell="2"]').getAttribute("aria-label")).toMatch(/Neto 10.*Puntuación 3/);
    expect(cellText(host, 2)).toContain("3");
  });
  it("formats representation noise on both axes", () => {
    const host = document.createElement("div");
    const input = pass([1, 2, 3, 1.5, 2, null]);
    input.grid_points_json.value[0].params.InpSLAtrMult = 2.5999999999999996;
    input.grid_points_json.value[0].params.InpMaPeriod = 24.999999999999996;
    host.innerHTML = journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [input] }]);
    expect([...host.querySelectorAll(".optimization-heatmap tbody th")].map(x => x.textContent)).toContain("2,6");
    expect([...host.querySelectorAll(".optimization-heatmap thead th")].map(x => x.textContent)).toContain("25");
  });
  it("titles both axes with the escaped parameter names", () => {
    const host = document.createElement("div");
    const hostile = pass([1, 2, 3, 1.5, 2, null]);
    for (const point of hostile.grid_points_json.value) { point.params = { "<script>alert(1)</script>": point.params.InpMaPeriod, InpSLAtrMult: point.params.InpSLAtrMult }; }
    host.innerHTML = journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [hostile] }]);
    expect(host.querySelector("script")).toBeNull();
    const x = host.querySelector('[data-axis="x"]'), y = host.querySelector('[data-axis="y"]');
    expect(x.textContent).toContain("<script>alert(1)</script>");
    expect(y.textContent).toContain("Stop · múltiplo de ATR");
    expect(x.textContent).toContain("Eje horizontal");
    expect(y.textContent).toContain("Eje vertical");
    for (const label of [x, y]) expect(label.closest("details:not([open]), [hidden], .visually-hidden")).toBeNull();
    expect(host.querySelector(".optimization-heatmap thead th").textContent).not.toContain("Stop · múltiplo de ATR");
  });
  it("marks exactly the selected cell with a distinct outlined class", () => {
    const host = mount();
    const marked = host.querySelectorAll(".heatmap-cell.is-selected");
    expect(marked).toHaveLength(1);
    expect(marked[0].dataset.selected).toBe("true");
    expect(css).toMatch(/\.heatmap-cell\.is-selected\s*\{[^}]*outline:\s*3px solid var\(--selected\)/);
  });
  it("keys every state: scored, excluded, unscored and unmeasured", () => {
    const host = mount();
    const states = [...host.querySelectorAll(".heatmap-key [data-key-state]")].map((node) => node.dataset.keyState);
    expect(states).toEqual(["scored", "excluded", "unscored", "unmeasured"]);
    expect(host.querySelector(".heatmap-key").textContent).toContain("Excluida de la selección");
    expect(host.querySelector(".heatmap-key").textContent).toContain("Medida sin puntuación");
    expect(host.querySelector(".heatmap-key").textContent).toContain("Sin medición");
    expect(host.querySelector(".heatmap-key .key-selected").textContent).toContain("Seleccionada");
  });
  it("keeps the data-magnitude contract and one tab stop with the new chrome", () => {
    const host = mount();
    expect(host.querySelector('[data-grid-cell="1"]').dataset.magnitude).toBe("0.5");
    expect(host.querySelectorAll('.heatmap-cell[tabindex="0"]')).toHaveLength(1);
  });
});

describe("optimization points list shares the heatmap idiom (T4)", () => {
  function listHost(overrides = {}) {
    const host = document.createElement("div");
    const points = [{ index: 0, params: { a: 1 } }, { index: 1, params: { a: 1 } }, { index: 2, params: { a: 1 } }];
    const metrics = points.map((p) => ({ index: p.index, net_profit: 10, max_drawdown: 5, total_trades: 30 }));
    host.innerHTML = journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [{ grid_points_json: field(points), grid_metrics_json: field(metrics), scores_json: field([1, 3, null]), best_index: 1, best_score: 3, objective_name: "net_profit_over_max_drawdown", passed: true, ...overrides }] }]);
    document.body.append(host);
    return host;
  }
  it("tints scored points by the same normalized magnitude through CSSOM", () => {
    const host = listHost();
    expect(host.innerHTML).not.toMatch(/\sstyle=/);
    bindHeatmapNavigation(host);
    const magnitude = (i) => host.querySelectorAll(".optimization-point")[i].style.getPropertyValue("--magnitude");
    expect(magnitude(0)).toBe("0");
    expect(magnitude(1)).toBe("1");
    expect(magnitude(2)).toBe("");
    expect(css).toMatch(/\.optimization-point\[data-state="scored"\][^}]*--magnitude/);
  });
  it("carries the selected marker class, the gradient legend and the state key", () => {
    const host = listHost();
    expect(host.querySelectorAll(".optimization-point.is-selected")).toHaveLength(1);
    expect(host.querySelector(".optimization-points + .heatmap-scale, .optimization-visual .heatmap-scale")).not.toBeNull();
    expect(host.querySelector(".optimization-visual .heatmap-key")).not.toBeNull();
    expect(host.querySelector(".heatmap-scale [data-scale-min]").textContent).toBe("1 ×");
    expect(host.querySelector(".heatmap-scale [data-scale-max]").textContent).toBe("3 ×");
  });
});
