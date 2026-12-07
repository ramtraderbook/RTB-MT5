import { runInNewContext } from "node:vm";
import { bindCardNavigation } from "./catalogue.mjs";
import { translatedRules } from "./narrative.mjs";
import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
import { journeyPresentation } from "./presentation.mjs";

const node = (html) => { const host = document.createElement("div"); host.innerHTML = html; return host; };
const field = (value) => ({ available: true, value });
function gridPass() {
  const points = [], metrics = [], scores = [];
  for (const stop of [1, 1.5, 2, 2.5, 3]) for (const ma of [100, 150, 200, 250, 300]) {
    const index = points.length;
    points.push({ index, params: { InpMaPeriod: ma, InpSLAtrMult: stop } });
    metrics.push({ index, net_profit: index < 16 ? -50 : 155.3, max_drawdown: 215.1, total_trades: 130 });
    scores.push(index < 16 ? null : 0.72);
  }
  return { grid_points_json: field(points), grid_metrics_json: field(metrics), scores_json: field(scores), best_index: 20, best_score: 0.72, objective_name: "net_profit_over_max_drawdown", passed: true };
}
describe("Monte Carlo visual evidence", () => {
  it("labels retained levels and keeps exceptional coverage and cost provenance", () => {
    const metric = (name, defined) => ({ name, unit: "account_currency", original: 1, quantiles: [2, 3], worst_observed: 4, defined, evaluated: 10, unavailable: 10 - defined });
    const row = { key: "monte_carlo", available: true, result_json: field({ n_simulations: 10, cost_stress: { declaration: { source: "Full source text", observed_at_utc: "2026-01-01", valid_from: "2026-01-01", valid_to: "2026-12-31" } } }), distribution: { status: "recorded", value: { capital: { amount: 100 }, levels: [50, 95], metrics: [metric("net_profit", 10), metric("max_drawdown", 10), metric("expectancy", 9)] } } };
    const host = node(journeyPresentation([row]));
    expect(host.querySelector(".mc-level-legend").textContent).toContain("50 %");
    expect(host.querySelector(".mc-level-legend").textContent).toContain("95 %");
    expect(host.querySelectorAll(".mc-ladder figcaption span")).toHaveLength(1);
    expect(host.querySelector('.mc-ladder[data-metric="expectancy"] figcaption span').textContent).toBe("Simulaciones definidas / evaluadas: 9 / 10 · No disponibles: 1");
    expect(host.querySelector(".mc-shared-coverage").textContent).toBe("Salvo donde se indique otra cobertura: Simulaciones definidas / evaluadas: 10 / 10 · No disponibles: 0");
    expect(host.querySelector(".mc-cost-context details summary").textContent).toContain("Fuente");
    expect(host.querySelector(".mc-cost-context details").textContent).toContain("Full source text");
    expect(host.querySelector(".mc-cost-context").textContent).toContain("2026-12-31");
    expect(host.querySelector(".mc-scroll-cue")).not.toBeNull();
    const table = host.querySelector(".mc-distribution-table");
    const note = host.querySelector(".mc-distribution-note");
    expect(note?.textContent).toBe("Cada columna se resume por separado; una fila no es una simulación conjunta. «Peor observado» es el extremo de 10 simulaciones, no una garantía futura.");
    expect(table.closest(".data-table-wrap").contains(note)).toBe(false);
    expect(table.getAttribute("aria-describedby")).toBe(note.id);
  });
});

describe("report refinement reader contracts", () => {
  it("renders all measured grid cells compactly, separating excluded scores from absent measurements", () => {
    const host = node(journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [gridPass()] }]));
    expect(host.querySelectorAll(".heatmap-cell")).toHaveLength(25);
    expect(host.querySelectorAll('.heatmap-cell[data-state="excluded"]')).toHaveLength(16);
    expect(host.querySelectorAll('.heatmap-cell[data-state="scored"]')).toHaveLength(9);
    expect(host.querySelectorAll('.heatmap-cell[data-selected="true"]')).toHaveLength(1);
    expect(host.querySelector(".optimization-visual > div > p").textContent).toBe(
      "25 registros con beneficio o puntuación · 9 puntuados · 16 excluidos de selección.",
    );
    expect(host.querySelectorAll(".optimization-point")).toHaveLength(0);
    const excludedNet = host.querySelector('.heatmap-cell[data-state="excluded"] strong');
    // The excluded cell shows the RAW signed amount. This label used to demand "USD" from a
    // pass that declares no currency at all, which the presenter stopped satisfying when it
    // stopped inventing one: the expectation was obsolete, not a missing behaviour. The
    // amount stays signed, two decimals of the presenter's own grammar, and the currency
    // basis is stated once by the map's legend instead of being guessed per cell.
    expect(excludedNet.textContent).toContain("-50");
    expect(excludedNet.textContent).not.toContain("USD");
    expect(host.querySelector(".heatmap-legend").textContent).toContain("divisa no documentada");
    expect(host.querySelector('.heatmap-cell[data-state="scored"] strong').textContent).toContain("×");
    expect([...host.querySelectorAll(".optimization-heatmap .heatmap-axis-value")].map(el => el.textContent)).toContain("1.5");
  });
  it("keeps genuine zero scores and measured zero-valid grids distinct", () => {
    const pass = gridPass();
    pass.scores_json = field(Array(25).fill(null));
    pass.grid_metrics_json.value.forEach((metric) => { metric.net_profit = -5; });
    pass.best_index = null;
    let host = node(journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [pass] }]));
    expect(host.querySelector(".optimization-visual > div > p").textContent).toBe(
      "25 registros con beneficio o puntuación · 0 puntuados · 25 excluidos de selección.",
    );
    expect(host.querySelectorAll('[data-state="excluded"]')).toHaveLength(25);
    expect(host.querySelector('[data-selected="true"]')).toBeNull();
    pass.scores_json.value[0] = 0;
    host = node(journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [pass] }]));
    expect(host.querySelector('[data-grid-cell="0"]').dataset.state).toBe("scored");
    expect(host.querySelector('[data-grid-cell="0"] strong').textContent).toBe("0 ×");
  });
  it("selects the optimization winner by array position, not provider point identifier", () => {
    const pass = { grid_points_json: field([{ index: 1, params: { n: 6 } }, { index: 2, params: { n: 8 } }]), grid_metrics_json: field([{ ordinal: 1, objective: 4.3 }, { ordinal: 2, objective: 3.8 }]), scores_json: field([4.3, 3.8]), best_index: 0, best_score: 4.3 };
    const host = node(journeyPresentation([{ key: "optimization", kind: "optimization", available: true, passes: [pass] }]));
    const selected = host.querySelector('[data-selected="true"]');
    expect(selected).not.toBeNull();
    expect(selected.textContent).toContain("4,3");
  });
  it("shows unavailable analytical stages and execution receipts in compact explanatory disclosures", () => {
    const host = node(journeyPresentation([{ key: "true_walk_forward", kind: "attempts", available: false, unavailable_reason: "true walk-forward was not persisted" }, { key: "professional_attempts", kind: "attempts", attempts: [] }]));
    expect(host.querySelectorAll(".journey-entry")).toHaveLength(0);
    expect(host.querySelector("details.stage-coverage").open).toBe(false);
    expect(host.textContent).toContain("Verificación de ejecución");
    expect(host.textContent).toContain("No hay un registro");
  });
  it("formats probabilities as percentages and plots existing quantiles without invented distributions", () => {
    const host = node(journeyPresentation([{ key: "monte_carlo", available: true, result_json: field({ n_simulations: 1000, profit_p10: -100, profit_p50: 200, profit_p90: 900, dd_p50: 100, dd_p90: 500, prob_end_negative: 0.312 }) }]));
    expect(host.querySelector(".ladder-plot")).not.toBeNull();
    expect(host.querySelectorAll('.ladder-plot [data-quantile]')).toHaveLength(5);
    expect(host.textContent).toContain("31,20 %");
    expect(host.querySelector(".histogram")).toBeNull();
  });
  it("defaults to dark before styles and loads a CSP-safe persistent theme bootstrap", () => {
    const html = readFileSync(`${process.cwd()}/report/final-results/index.html`, "utf8");
    expect(html).toContain('data-theme="dark"');
    expect(html.indexOf('src="final-results/theme.js"')).toBeLessThan(html.indexOf('rel="stylesheet"'));
    expect(html).toContain('id="theme-toggle"');
    expect(html).not.toMatch(/<script[^>]*>\s*[^<\s]/);
  });
  it("keeps selector secondary text readable in both themes and selection states", () => {
    const css = readFileSync(`${process.cwd()}/report/final-results/page.css`, "utf8");
    const tokens = (selector) => Object.fromEntries([...css.match(selector)[1].matchAll(/--([\w-]+):\s*(#[\da-f]+)/gi)].map((match) => [match[1], match[2]]));
    const dark = tokens(/:root\s*\{([^}]+)\}/);
    const light = { ...dark, ...tokens(/:root\[data-theme="light"\]\s*\{([^}]+)\}/) };
    const secondary = css.match(/\.selector small\s*\{([^}]+)\}/)[1];
    const opacity = Number(secondary.match(/opacity:\s*([\d.]+)/)?.[1] ?? 1);
    const rgb = (hex) => {
      const full = hex.length === 4 ? [...hex.slice(1)].map((digit) => digit.repeat(2)).join("") : hex.slice(1);
      return [0, 2, 4].map((offset) => parseInt(full.slice(offset, offset + 2), 16) / 255);
    };
    const luminance = (channels) => channels.map((value) => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
    for (const theme of [dark, light]) {
      for (const active of [false, true]) {
        const foreground = rgb(theme[active ? "on-accent" : "muted"]);
        const background = rgb(theme[active ? "navy" : "paper"]);
        const text = luminance(foreground.map((value, index) => value * opacity + background[index] * (1 - opacity)));
        const surface = luminance(background);
        expect((Math.max(text, surface) + 0.05) / (Math.min(text, surface) + 0.05)).toBeGreaterThanOrEqual(4.5);
      }
    }
  });
});


describe("native navigation and persisted appearance", () => {
  it("opens generous non-interactive card space without hijacking controls, charts, modifiers or selection", () => {
    const host = node('<article class="card"><h3><a href="?source=operational&candidate=real">Real title</a></h3><p class="card-sub">Context</p><details><summary>Evidence</summary></details><div class="mini-chart-host"><svg></svg></div></article>');
    document.body.append(host);
    const navigate = vi.fn();
    bindCardNavigation(host, navigate);
    host.querySelector(".card-sub").click();
    expect(navigate).toHaveBeenCalledTimes(1);
    for (const selector of ["summary", "svg"]) host.querySelector(selector).dispatchEvent(new MouseEvent("click", { bubbles: true }));
    host.querySelector(".card-sub").dispatchEvent(new MouseEvent("click", { bubbles: true, ctrlKey: true }));
    const selection = vi.spyOn(window, "getSelection").mockReturnValue({ toString: () => "selected text" });
    host.querySelector(".card-sub").click();
    expect(navigate).toHaveBeenCalledTimes(1);
    selection.mockRestore(); host.remove();
  });
  it("applies saved appearance before DOM readiness and persists an explicit selector change", () => {
    const source = readFileSync(`${process.cwd()}/report/final-results/theme.js`, "utf8");
    let ready, change;
    const control = { value: "", addEventListener: (_name, listener) => { change = listener; } };
    const document = { documentElement: { dataset: {} }, readyState: "loading", addEventListener: (_name, listener) => { ready = listener; }, getElementById: () => control, querySelectorAll: () => [] };
    const storage = { getItem: () => "light", setItem: vi.fn() };
    runInNewContext(source, { document, localStorage: storage });
    expect(document.documentElement.dataset.theme).toBe("light");
    ready(); expect(control.value).toBe("light");
    control.value = "dark"; change();
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(storage.setItem).toHaveBeenCalledWith("rtb-final-results-theme", "dark");
    runInNewContext(source, { document, localStorage: { getItem: () => { throw Error("disabled"); } } });
    expect(document.documentElement.dataset.theme).toBe("dark");
  });
  it("does not infer translations from strategy names or partly matching source rules", () => {
    expect(translatedRules("Turtle / Donchian", "exit channel 20")).toBeNull();
    const entry = "On a completed H1 bar, previous close <= current broker-day standard daily R2 and the signal close > R2; enter long at the next H1 open only if entry > stop and no symbol position is open.";
    const exit = "Exit only at stop loss or take profit; stop is the lowest close of the prior N completed bars excluding the signal bar and target is entry + 3 * (entry - stop).";
    const translated = translatedRules(entry, exit);
    expect(translated.entry).toContain("siguiente apertura H1");
    expect(translated.exit).toContain("excluida la vela señal");
    expect(translatedRules(entry + " Changed logic.", exit)).toBeNull();
  });
});

// Slice 2 unit D (T7, T8): the layout rules live in one marked block at the end of the
// stylesheet, so each assertion reads the final cascade for its selector.
describe("B2 execution and period layout", () => {
  const css = readFileSync(`${process.cwd()}/report/final-results/page.css`, "utf8");
  it("aligns execution cards intrinsically and keeps five period figures compact", () => {
    expect(css).toMatch(/\.phase-grid\s*\{[^}]*align-items:\s*start/);
    expect(css).toMatch(/\.comparison-metrics\s*\{[^}]*grid-template-columns:\s*repeat\(5,/);
    expect(css).toMatch(/\.comparison-metrics\s*\{[^}]*grid-template-columns:\s*repeat\(2,/);
  });
});

describe("B1 catalogue composition", () => {
  const css = readFileSync(`${process.cwd()}/report/final-results/page.css`, "utf8");
  const html = readFileSync(`${process.cwd()}/report/final-results/index.html`, "utf8");
  it("places the live result count beside the view controls", () => {
    expect(html).toMatch(/class="catalogue-toolbar"[\s\S]*id="status"[\s\S]*class="catalogue-view-control"/);
  });
  it("provides count-aware cards and a two-column mobile table", () => {
    expect(css).toMatch(/\.cards:has\(> \.card:only-child\)/);
    expect(css).toMatch(/\.cards:has\(> \.card:nth-child\(2\):last-child\)/);
    expect(css).toMatch(/\.catalogue-table tbody tr\s*\{[^}]*grid-template-columns:\s*repeat\(2/);
    expect(css).toMatch(/\.catalogue-table caption\s*\{[^}]*caption-side:\s*top/);
  });
});

describe("catalogue and detail layout rules", () => {
  const css = readFileSync(`${process.cwd()}/report/final-results/page.css`, "utf8");
  const start = css.indexOf("/* Slice 2 unit D");
  const block = start < 0 ? "" : css.slice(start);
  const rule = (source, selector) => {
    const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, (character) => `\\${character}`);
    const match = source.match(new RegExp(`(?:^|\\n)\\s*${escaped}\\s*\\{([^}]*)\\}`));
    expect(match, selector).not.toBeNull();
    return match[1];
  };
  const mediaBlock = (query) => {
    const at = block.indexOf(`@media ${query}`);
    expect(at, query).toBeGreaterThanOrEqual(0);
    let depth = 0, end = at;
    for (let index = block.indexOf("{", at); index < block.length; index += 1) {
      if (block[index] === "{") depth += 1;
      if (block[index] === "}" && (depth -= 1) === 0) { end = index; break; }
    }
    return block.slice(at, end + 1);
  };

  it("declares the unit D block and keeps it free of fixed widths and inline styling hooks", () => {
    expect(start).toBeGreaterThan(0);
    expect(block).not.toMatch(/(?:^|[;{\s])(?:width|min-width):\s*(?:[4-9]\d{2,}|[1-9]\d{3,})px/);
    expect(block).not.toMatch(/#[\da-f]{3,8}\b/i);
  });
  it("keeps catalogue group headers sticky within their own group", () => {
    const heading = rule(block, ".group-heading");
    expect(heading).toMatch(/position:\s*sticky/);
    expect(heading).toMatch(/top:\s*0/);
    expect(heading).toMatch(/z-index:\s*\d/);
    expect(heading).toMatch(/background:\s*var\(--paper\)/);
    expect(rule(block, ".group")).not.toMatch(/overflow:\s*(?:hidden|auto|clip)/);
  });
  it("styles the filter form as a compact toolbar, the counters as tiles and the cards as a grid", () => {
    expect(rule(block, "#filters")).toMatch(/display:\s*flex/);
    expect(rule(block, "#filters")).toMatch(/flex-wrap:\s*wrap/);
    expect(rule(block, "#filters label")).toMatch(/flex:\s*1 1/);
    expect(rule(block, ".counters")).toMatch(/gap:\s*var\(--space-3\)/);
    expect(rule(block, ".counters .kpi-tile")).toMatch(/background:\s*var\(--paper\)/);
    expect(rule(block, ".counters .kpi-tile")).toMatch(/border-radius/);
    expect(rule(block, ".cards")).toMatch(/grid-template-columns:\s*repeat\(auto-fill,\s*minmax\(min\(100%,/);
    expect(rule(block, ".card")).toMatch(/display:\s*flex/);
    expect(rule(block, ".card")).toMatch(/flex-direction:\s*column/);
    expect(rule(block, ".card-stats")).toMatch(/grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/);
    expect(rule(block, ".coverage-item.callout")).toMatch(/border-left-color:\s*var\(--warning\)/);
  });
  it("makes the section nav sticky only from 1024 px", () => {
    const wide = mediaBlock("(min-width: 1024px)");
    expect(wide).toMatch(/\.section-nav\s*\{[^}]*position:\s*sticky/);
    expect(wide).toMatch(/\.section-nav\s*\{[^}]*top:\s*0/);
    expect(wide).toMatch(/\.section-nav\s*\{[^}]*background:\s*var\(--ground\)/);
    expect(block.replace(wide, "")).not.toMatch(/\.section-nav\s*\{[^}]*position:\s*sticky/);
  });
  it("defines one ascending spacing scale and a prose measure, and uses them", () => {
    const rootBlock = css.match(/:root\s*\{([^}]+)\}/)[1];
    const scale = [1, 2, 3, 4, 5, 6].map((step) => Number(rootBlock.match(new RegExp(`--space-${step}:\\s*(\\d+)px`))?.[1]));
    expect(scale.every(Number.isFinite)).toBe(true);
    expect([...scale].sort((a, b) => a - b)).toEqual(scale);
    expect(new Set(scale).size).toBe(6);
    expect(rootBlock).toMatch(/--prose-width:\s*\d+ch/);
    expect(block.match(/var\(--space-\d\)/g).length).toBeGreaterThanOrEqual(12);
    expect(rule(block, ".section-intro, .strategy-description, .detail-meta, .notice > span")).toMatch(/max-width:\s*var\(--prose-width\)/);
    expect(rule(block, ".section")).toMatch(/margin-top:\s*var\(--space-6\)/);
  });
  it("draws the phase selector as one segmented control with a clear pressed state", () => {
    const control = rule(block, ".selector.segmented");
    expect(control).toMatch(/display:\s*inline-flex/);
    expect(control).toMatch(/max-width:\s*100%/);
    expect(rule(block, '.selector.segmented button[aria-pressed="true"]')).toMatch(/background:\s*var\(--heading\)/);
    expect(rule(block, ".selector.segmented button + button")).toMatch(/border-left:\s*1px solid var\(--line\)/);
  });
});
