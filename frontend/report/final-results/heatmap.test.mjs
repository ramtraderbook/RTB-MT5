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
