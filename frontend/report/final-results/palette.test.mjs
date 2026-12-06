import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { JSDOM } from "jsdom";
import { configureCharts, renderCombinedChart, renderMiniChart, renderRunChart } from "./charts.mjs";
import { createFakeCharts } from "./chart-fake.mjs";
import { journeyPresentation } from "./presentation.mjs";

const css = readFileSync(`${process.cwd()}/report/final-results/page.css`, "utf8");
const tokens = (pattern) => Object.fromEntries([...css.match(pattern)[1].matchAll(/--([\w-]+):\s*([^;]+);/g)].map((match) => [match[1], match[2].trim()]));
const dark = tokens(/:root\s*\{([^}]+)\}/);
const light = { ...dark, ...tokens(/:root\[data-theme="light"\]\s*\{([^}]+)\}/) };
const rgb = (hex) => {
  expect(hex).toMatch(/^#[\da-f]{3}(?:[\da-f]{3})?$/i);
  const digits = hex.length === 4 ? [...hex.slice(1)].map((value) => value.repeat(2)).join("") : hex.slice(1);
  return [0, 2, 4].map((index) => parseInt(digits.slice(index, index + 2), 16) / 255);
};
const luminance = (channels) => channels.map((x) => x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4).reduce((sum, x, i) => sum + x * [0.2126, 0.7152, 0.0722][i], 0);
const contrast = (a, b) => {
  const [x, y] = [luminance(a), luminance(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
};
// OKLab (Ottosson) for perceptual separation of the categorical chart roles.
const oklab = (channels) => {
  const [r, g, b] = channels.map((x) => x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4);
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s];
};
const deltaE = (a, b) => Math.hypot(...oklab(rgb(a)).map((value, index) => value - oklab(rgb(b))[index])) * 100;
const chroma = (hex) => Math.hypot(oklab(rgb(hex))[1], oklab(rgb(hex))[2]);
const samples = [
  { time_utc: "2024-01-01T00:00:00Z", balance: 100, drawdown: 0 },
  { time_utc: "2024-01-02T00:00:00Z", balance: 90, drawdown: -10 },
];
const run = (verdict) => ({ verdict, capital: { initial: 100 }, balance: { available: true, samples } });
const host = () => document.createElement("div");
const laterRun = (verdict) => {
  const later = run(verdict);
  later.balance.samples = samples.map((sample) => ({ ...sample, time_utc: sample.time_utc.replace("2024", "2025") }));
  return later;
};
// The real stylesheet, applied to a document whose theme attribute is set, so the chart
// reads the same plain-hex tokens a browser would resolve.
const themedDocument = (theme) => {
  const dom = new JSDOM(`<!doctype html><html data-theme="${theme}"><head><style>${css}</style></head><body><div id="host"></div></body></html>`);
  return dom.window.document;
};

describe("summary sign contrast", () => {
  for (const [name, theme] of Object.entries({ dark, light })) {
    it(`${name}: sign text stays AA on paper and all monthly tint levels`, () => {
      for (const [ink, ground] of [["green", "positive-ground"], ["red", "negative-ground"]]) {
        for (const share of [0, 0.4, 0.7, 1]) {
          const background = rgb(theme.paper).map((channel, index) => channel * (1 - share) + rgb(theme[ground])[index] * share);
          expect(contrast(rgb(theme[ink]), background), `${ink}/${share}`).toBeGreaterThanOrEqual(4.5);
        }
      }
    });
  }
});

describe("coherent report foreground palette", () => {
  it("preserves every established dark surface, including control and status backgrounds", () => {
    expect(dark).toMatchObject({ ground: "#0c1520", paper: "#142131", surface: "#1a2b3e", navy: "#e2edf8", "positive-ground": "#18372d", "negative-ground": "#392d27" });
    expect(dark["scored-ground"]).toBe("color-mix(in srgb, #79b7ff 13%, var(--paper))");
  });
  for (const [name, theme] of Object.entries({ dark, light })) {
    it(`${name}: keeps text, status, hover/focus and important chart marks above contrast thresholds`, () => {
      for (const background of ["ground", "paper", "surface"]) {
        for (const foreground of ["heading", "text", "muted", "link", "section-index"]) {
          expect(contrast(rgb(theme[foreground]), rgb(theme[background])), `${foreground}/${background}`).toBeGreaterThanOrEqual(4.5);
        }
        for (const foreground of ["balance", "comparison", "drawdown", "axis", "control-line", "focus", "selected"]) {
          expect(contrast(rgb(theme[foreground]), rgb(theme[background])), `${foreground}/${background}`).toBeGreaterThanOrEqual(3);
        }
      }
      for (const [foreground, background] of [["green", "positive-ground"], ["red", "negative-ground"], ["warning", "negative-ground"], ["muted", "paper"], ["on-accent", "navy"]]) {
        expect(contrast(rgb(theme[foreground]), rgb(theme[background])), `${foreground}/${background}`).toBeGreaterThanOrEqual(4.5);
      }
      const scoreBase = rgb(name === "dark" ? "#79b7ff" : "#2a78d6");
      const scored = rgb(theme.paper).map((channel, index) => channel * 0.87 + scoreBase[index] * 0.13);
      expect(contrast(rgb(theme.text), scored)).toBeGreaterThanOrEqual(4.5);
      expect(contrast(rgb(theme.selected), scored)).toBeGreaterThanOrEqual(3);
    });
  }
  for (const [name, theme] of Object.entries({ dark, light })) {
    it(`${name}: separates IS, OOS and drawdown as distinct, saturated hues`, () => {
      for (const [a, b] of [["balance", "comparison"], ["balance", "drawdown"], ["comparison", "drawdown"]]) {
        expect(deltaE(theme[a], theme[b]), `${a}/${b}`).toBeGreaterThanOrEqual(15);
      }
      for (const role of ["balance", "comparison", "drawdown"]) expect(chroma(theme[role]), role).toBeGreaterThanOrEqual(0.1);
    });
  }
  it("uses phase rather than verdict for mini and main charts", () => {
    for (const verdict of ["approved", "rejected"]) {
      const target = host();
      renderMiniChart(target, run(verdict), { phase: "oos" });
      expect(target.querySelector(".balance-path.oos-path")).not.toBeNull();
      target.querySelector("svg[tabindex]").dispatchEvent(new KeyboardEvent("keydown", { key: "End" }));
      expect(target.querySelector(".chart-marker.oos-marker")).not.toBeNull();
      expect(target.querySelector("output").dataset.sampleTime).toBe(samples[1].time_utc);
      renderMiniChart(target, run(verdict), { phase: "is" });
      expect(target.querySelector(".balance-path.is-path")).not.toBeNull();
      expect(target.querySelector(".balance-path.oos-path")).toBeNull();

      const fake = createFakeCharts();
      configureCharts(fake.api);
      const main = host();
      renderRunChart(main, run(verdict), { phase: "oos" });
      expect(fake.charts[0].series[0].options.lineStyle).toBe(fake.LineStyle.Dashed);
      main.querySelector(".chart-frame").dispatchEvent(new KeyboardEvent("keydown", { key: "End" }));
      expect(main.querySelector("output").dataset.sampleTime).toBe(samples[1].time_utc);
      renderRunChart(main, run(verdict), { phase: "is" });
      expect(fake.charts.at(-1).series[0].options.lineStyle).toBe(fake.LineStyle.Solid);
    }
    configureCharts(null);
  });
  for (const theme of ["dark", "light"]) {
    it(`${theme}: paints IS, OOS and drawdown with the stylesheet's own tokens, distinct from one another`, () => {
      const fake = createFakeCharts();
      configureCharts(fake.api);
      const document = themedDocument(theme);
      const target = document.getElementById("host");
      renderCombinedChart(target, run("rejected"), laterRun("approved"));
      const [isBalance, oosBalance, isDrawdown, oosDrawdown] = fake.charts[0].series;
      const tokens = theme === "dark" ? dark : light;
      expect(isBalance.options.lineColor).toBe(tokens.balance);
      expect(oosBalance.options.lineColor).toBe(tokens.comparison);
      expect(isDrawdown.options.lineColor).toBe(tokens.drawdown);
      expect(oosDrawdown.options.lineColor).toBe(tokens.drawdown);
      expect(new Set([isBalance, oosBalance, isDrawdown].map((series) => series.options.lineColor)).size).toBe(3);
      expect(fake.charts[0].options.layout.background.color).toBe(tokens.paper);
      expect(fake.markers[0].list[0].color).toBe(tokens.heading);
      expect(fake.charts[0].series[0].priceLines[0].options.color).toBe(tokens.axis);
      configureCharts(null);
    });
  }
  it("keeps drawdown distinct from balance and comparison series without changing samples", () => {
    const fake = createFakeCharts();
    configureCharts(fake.api);
    const target = host();
    renderCombinedChart(target, run("rejected"), laterRun("approved"));
    const [isBalance, oosBalance, isDrawdown, oosDrawdown] = fake.charts[0].series;
    expect(isBalance.data.map((point) => point.value)).toEqual(samples.map((sample) => sample.balance));
    expect(oosBalance.data.map((point) => point.value)).toEqual(samples.map((sample) => sample.balance));
    expect(isDrawdown.data.map((point) => point.value)).toEqual(samples.map((sample) => sample.drawdown));
    expect(oosDrawdown.data).toHaveLength(2);
    target.querySelector(".chart-frame").dispatchEvent(new KeyboardEvent("keydown", { key: "End" }));
    expect(target.querySelector("output").textContent).toContain("Balance realizado: 90");
    expect(css).toMatch(/\.balance-path\.oos-path[^}]*stroke-dasharray/);
    configureCharts(null);
  });
  it("reserves the dashed chart stroke for OOS and gives baseline/reset their own marks", () => {
    const rules = [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)].map(([, selector, body]) => [selector.trim(), body]);
    const dashed = rules.filter(([selector, body]) => /stroke-dasharray/.test(body) || (/legend-line/.test(selector) && /dashed/.test(body)));
    expect(dashed.length).toBeGreaterThan(0);
    for (const [selector] of dashed) expect(selector, selector).toMatch(/oos/);
    expect(css).toMatch(/\.legend-line\.capital\s*\{/);
    expect(css).toMatch(/\.legend-line\.reset-mark\s*\{/);
    const fake = createFakeCharts();
    configureCharts(fake.api);
    const target = themedDocument("dark").getElementById("host");
    renderCombinedChart(target, run("rejected"), laterRun("approved"));
    const [isBalance, oosBalance, isDrawdown, oosDrawdown] = fake.charts[0].series;
    // Dashes belong to the OOS series only; the capital and zero references are solid.
    expect([isBalance, isDrawdown].map((series) => series.options.lineStyle)).toEqual([fake.LineStyle.Solid, fake.LineStyle.Solid]);
    expect([oosBalance, oosDrawdown].map((series) => series.options.lineStyle)).toEqual([fake.LineStyle.Dashed, fake.LineStyle.Dashed]);
    for (const series of fake.charts[0].series) for (const line of series.priceLines) expect(line.options.lineStyle).toBe(fake.LineStyle.Solid);
    expect(fake.markers[0].list[0].text).toBe("Inicio OOS");
    const titles = [...target.querySelectorAll(".chart-pane-title")].map((node) => node.textContent).join(" | ");
    expect(titles).not.toMatch(/discontinu/);
    expect(titles).toContain("línea fina continua: capital inicial");
    expect(titles).toContain("cero: línea fina continua");
    expect(target.querySelector(".chart-frame").getAttribute("aria-label")).not.toMatch(/discontinu/);
    configureCharts(null);
  });
  // T1: the shared table idiom is one set of classes; the sign tint is built only from the
  // existing ground/ink tokens, so the text on it is validated in both themes.
  for (const [name, theme] of Object.entries({ dark, light })) {
    it(`${name}: keeps every text role at 4.5:1 on the soft sign tints and the zebra row`, () => {
      for (const [ink, ground] of [["green", "positive-ground"], ["red", "negative-ground"]]) {
        expect(contrast(rgb(theme[ink]), rgb(theme[ground])), `${ink}/${ground}`).toBeGreaterThanOrEqual(4.5);
        for (const text of ["heading", "text", "muted"]) expect(contrast(rgb(theme[text]), rgb(theme[ground])), `${text}/${ground}`).toBeGreaterThanOrEqual(4.5);
      }
      for (const text of ["heading", "text", "muted", "link"]) expect(contrast(rgb(theme[text]), rgb(theme.surface)), `${text}/zebra surface`).toBeGreaterThanOrEqual(4.5);
    });
  }
  it("defines the shared table idiom once, with tokens only", () => {
    const rule = (selector) => {
      const index = css.indexOf(`\n${selector} {`);
      expect(index, selector).toBeGreaterThanOrEqual(0);
      return css.slice(index, css.indexOf("}", index));
    };
    expect(rule("table.data-table")).toMatch(/font-variant-numeric:\s*tabular-nums/);
    expect(rule(".data-table-wrap")).toMatch(/overflow-x:\s*auto/);
    expect(rule(".data-table-wrap")).toMatch(/max-width:\s*100%/);
    expect(rule(".data-table thead th")).toMatch(/position:\s*sticky/);
    expect(rule(".data-table .num")).toMatch(/text-align:\s*right/);
    expect(css).toMatch(/\.data-table tbody tr:nth-child\(even\)/);
    expect(rule(".data-table .sign-positive")).toMatch(/background:\s*var\(--positive-ground\)/);
    expect(rule(".data-table .sign-positive")).toMatch(/color:\s*var\(--green\)/);
    expect(rule(".data-table .sign-negative")).toMatch(/background:\s*var\(--negative-ground\)/);
    expect(rule(".data-table .sign-negative")).toMatch(/color:\s*var\(--red\)/);
    expect(rule(".data-table .cell-null")).toMatch(/color:\s*var\(--muted\)/);
    // The idiom adds no color of its own: no hex outside the two token blocks.
    const idiom = css.slice(css.indexOf("Shared table idiom"));
    expect(idiom.length).toBeGreaterThan(0);
    expect(idiom).not.toMatch(/#[\da-f]{3,8}\b/i);
  });
  it("tints the KPI cards with the existing sign grounds and no new color", () => {
    const block = (selector) => css.match(new RegExp(`\\n${selector.replaceAll(".", "\\.")} \\{([^}]*)\\}`))?.[1] || "";
    expect(block(".summary-card.tone-positive")).toMatch(/background:\s*var\(--positive-ground\)/);
    expect(block(".summary-card.tone-negative")).toMatch(/background:\s*var\(--negative-ground\)/);
    expect(block(".summary-card .summary-source")).toMatch(/color:\s*var\(--muted\)/);
    expect(block(".summary-card .summary-unit")).toMatch(/color:\s*var\(--muted\)/);
    expect(css.slice(css.indexOf("KPI card meta"))).not.toMatch(/#[\da-f]{3,8}\b/i);
  });
  it("uses the same monetary/risk roles for persisted Monte Carlo quantiles", () => {
    const target = host();
    target.innerHTML = journeyPresentation([{ key: "monte_carlo", available: true, result_json: { value: { profit_p10: 10, profit_p50: 20, profit_p90: 30, dd_p50: 5, dd_p90: 15 } } }]);
    expect(target.querySelectorAll('.ladder-plot[data-measure="balance"] [data-quantile]')).toHaveLength(3);
    expect(target.querySelectorAll('.ladder-plot[data-measure="drawdown"] [data-quantile]')).toHaveLength(2);
  });
});

// T9: the palette keeps its validated tokens; unit D adds no color, and the evidence-bar fills are
// graphics, so they are held to the 3:1 non-text threshold on both surfaces they can sit on.
describe("slice 2 palette closure", () => {
  for (const [name, theme] of Object.entries({ dark, light })) {
    it(`${name}: draws the evidence-bar fills at 3:1 or more on the surface and the paper`, () => {
      for (const fill of ["green", "red"]) {
        for (const ground of ["surface", "paper"]) expect(contrast(rgb(theme[fill]), rgb(theme[ground])), `${fill}/${ground}`).toBeGreaterThanOrEqual(3);
      }
    });
  }
  it("binds the bar fills to those tokens and keeps hex literals inside the two token blocks", () => {
    expect(css).toMatch(/\.bar-track \.positive \{ fill: var\(--green\); \}/);
    expect(css).toMatch(/\.bar-track \.negative \{ fill: var\(--red\); \}/);
    expect(css).toMatch(/\.bar-track \.bar-ground \{ fill: var\(--surface\); \}/);
    const afterTokens = css.slice(css.indexOf('[data-theme="light"]'));
    expect(afterTokens.slice(afterTokens.indexOf("}"))).not.toMatch(/#[\da-f]{3,8}\b/i);
  });
  it("keeps every color token a parseable hex literal in both themes", () => {
    const colorTokens = ["ground", "paper", "surface", "navy", "heading", "text", "muted", "line", "balance", "comparison", "drawdown", "green", "red", "warning", "positive-ground", "negative-ground", "scored-hue", "score", "section-index", "link", "focus", "selected", "control-line", "grid", "axis", "on-accent"];
    for (const theme of [dark, light]) for (const token of colorTokens) expect(() => rgb(theme[token]), token).not.toThrow();
  });
});

// The label ink is read from the real stylesheet applied to the real markup (not assumed to be
// --muted or --text), and held to 4.5:1 on the lightest (8 %), fallback (13 %) and maximum (28 %)
// rendered score tint, for the heatmap cell figures and every small label of the points list.
describe("score tint label ink", () => {
  const tintShare = { minimum: 0.08, base: 0.13, maximum: 0.28 };
  const inkOn = (theme, grid) => {
    const points = Array.from({ length: 4 }, (_, index) => ({ index, params: grid ? { a: index % 2, b: Math.floor(index / 2) } : { a: index } }));
    const html = journeyPresentation([{ kind: "optimization", available: true, passes: [{ best_index: 3, grid_points_json: { value: points }, grid_metrics_json: { value: points.map((point) => ({ index: point.index, net_profit: 10 })) }, scores_json: { value: [1, 2, 3, 4] } }] }]);
    const { window } = new JSDOM(`<!doctype html><html data-theme="${theme}"><head><style>${css}</style></head><body>${html}</body></html>`);
    const root = window.getComputedStyle(window.document.documentElement);
    const resolve = (value) => value.replace(/var\((--[^)]+)\)/g, (_, token) => root.getPropertyValue(token).trim());
    const labels = [...window.document.querySelectorAll(grid ? '.heatmap-cell[data-state="scored"] .cell-figures > span, .heatmap-cell[data-state="scored"] small' : '.optimization-point[data-state="scored"] > span, .optimization-point[data-state="scored"] > small, .optimization-point[data-state="scored"] > p, .optimization-point[data-state="scored"] dt')];
    expect(labels.length, `${theme}/${grid ? "grid" : "list"} labels`).toBeGreaterThan(0);
    return labels.map((label) => resolve(window.getComputedStyle(label).color));
  };
  for (const [name, theme] of Object.entries({ dark, light })) {
    for (const grid of [true, false]) {
      it(`${name}: ${grid ? "heatmap cell figures" : "points list labels"} stay at 4.5:1 on every rendered score tint`, () => {
        const hue = rgb(theme["scored-hue"]);
        for (const [step, share] of Object.entries(tintShare)) {
          const tint = rgb(theme.paper).map((channel, index) => channel * (1 - share) + hue[index] * share);
          for (const ink of inkOn(name, grid)) expect(contrast(rgb(ink), tint), `${name}/${grid ? "grid" : "list"}/${step}`).toBeGreaterThanOrEqual(4.5);
        }
      });
    }
  }
});

describe("percentile ladder labels on phones", () => {
  it("raises .ladder-label to 17 viewBox units at max-width 480px, as the index does", () => {
    const media = css.match(/@media \(max-width:\s*480px\)\s*\{\s*\.ladder-label\s*\{([^}]*)\}\s*\}/);
    expect(media, "a 480px media rule scoped to .ladder-label").not.toBeNull();
    expect(media[1]).toMatch(/font-size:\s*17px/);
    expect(media[1]).not.toMatch(/#[0-9a-fA-F]{3,8}\b|style=/);
  });
});

describe("documented operation count layout", () => {
  const rule = (selector) => {
    const body = css.match(new RegExp(`${selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*\\{([^}]*)\\}`))?.[1];
    expect(body, selector).toBeDefined();
    return body;
  };

  it("keeps the phase documented count at the openings line's text size, without a headline tile", () => {
    expect(rule(".phase-documented-count .documented-operations")).toMatch(/min-height:\s*0/);
    expect(rule(".phase-documented-count .documented-operations")).toMatch(/padding:\s*0/);
    expect(rule(".phase-documented-count .documented-operations")).toMatch(/border:\s*0/);
    for (const selector of [".phase-documented-count .documented-operations dt", ".phase-documented-count .documented-operations dd > span"]) {
      expect(rule(selector)).toMatch(/font-size:\s*12px/);
      expect(rule(selector)).toMatch(/display:\s*inline/);
    }
    expect(rule(".phase-documented-count .documented-operations dd")).toMatch(/display:\s*inline/);
    expect(rule(".phase-documented-count .documented-operations dd")).toMatch(/margin:\s*0/);
    expect(rule(".phase-documented-count .documented-operations dd small")).toMatch(/display:\s*block/);
    expect(rule(".phase-documented-count .documented-operations dd small")).toMatch(/font-size:\s*12px/);
    // The governing openings line and the main summary headline retain their existing rules.
    expect(css).toMatch(/\.phase-card p\s*\{[^}]*font-size:\s*12px/);
    expect(css).toMatch(/\.summary-card dd > span\s*\{[^}]*font-size:\s*29px/);
  });

  it("fills the last catalogue row with an odd fifth cell, leaving even four-cell grids unchanged", () => {
    const selector = ".card-stats > div:last-child:nth-child(odd)";
    expect(rule(selector)).toMatch(/grid-column:\s*1\s*\/\s*-1/);
    const document = themedDocument("dark");
    for (const count of [4, 5]) {
      document.getElementById("host").innerHTML = `<dl class="card-stats">${"<div><dt>Count</dt><dd>75</dd></div>".repeat(count)}</dl>`;
      expect(document.querySelectorAll(selector)).toHaveLength(count % 2);
    }
    expect(css).toMatch(/\.card-stats\s*\{[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/);
  });
});

describe("the primary summary level-four heading", () => {
  it("takes the heading typography the level-one to level-three rule gives", () => {
    const shared = css.match(/(?:^|\n)([^{}\n]*\bh3\b[^{}\n]*)\{([^}]*)\}/);
    expect(shared, "the shared heading rule").not.toBeNull();
    const scoped = css.match(/\.primary-summary \.snapshot-head h4\s*\{([^}]*)\}/);
    const sharedCovers = /\bh4\b/.test(shared[1]) && /var\(--serif\)/.test(shared[2]) && /font-weight:\s*600/.test(shared[2]);
    const scopedCovers = scoped !== null && /font-family:\s*var\(--serif\)/.test(scoped[1]) && /font-weight:\s*600/.test(scoped[1]);
    expect(sharedCovers || scopedCovers).toBe(true);
  });
});
