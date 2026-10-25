import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { renderCombinedChart, renderMiniChart, renderRunChart } from "./charts.mjs";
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
  it("uses phase rather than verdict for mini/main paths and synchronized markers", () => {
    for (const render of [renderMiniChart, renderRunChart]) {
      for (const verdict of ["approved", "rejected"]) {
        const target = host();
        render(target, run(verdict), { phase: "oos" });
        expect(target.querySelector(".balance-path.oos-path")).not.toBeNull();
        target.querySelector("svg[tabindex]").dispatchEvent(new KeyboardEvent("keydown", { key: "End" }));
        expect(target.querySelector(".chart-marker.oos-marker")).not.toBeNull();
        expect(target.querySelector("output").dataset.sampleTime).toBe(samples[1].time_utc);
        render(target, run(verdict), { phase: "is" });
        expect(target.querySelector(".balance-path.is-path")).not.toBeNull();
        expect(target.querySelector(".balance-path.oos-path")).toBeNull();
      }
    }
  });
  it("keeps drawdown distinct from balance and comparison paths without changing samples", () => {
    const target = host();
    const later = run("approved");
    later.balance.samples = samples.map((sample) => ({ ...sample, time_utc: sample.time_utc.replace("2024", "2025") }));
    renderCombinedChart(target, run("rejected"), later);
    expect(target.querySelectorAll(".balance-path")).toHaveLength(2);
    expect(target.querySelectorAll(".drawdown-area")).toHaveLength(2);
    target.querySelector("svg[tabindex]").dispatchEvent(new KeyboardEvent("keydown", { key: "End" }));
    expect(target.querySelector(".chart-marker.oos-marker")).not.toBeNull();
    expect(target.querySelector(".drawdown-marker.oos-marker")).not.toBeNull();
    expect(css).toMatch(/\.balance-path\.oos-path[^}]*stroke-dasharray/);
    expect(css).toMatch(/\.drawdown-path[^}]*var\(--drawdown\)/);
  });
  it("reserves the dashed chart stroke for OOS and gives baseline/reset their own marks", () => {
    const rules = [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)].map(([, selector, body]) => [selector.trim(), body]);
    const dashed = rules.filter(([selector, body]) => /stroke-dasharray/.test(body) || (/legend-line/.test(selector) && /dashed/.test(body)));
    expect(dashed.length).toBeGreaterThan(0);
    for (const [selector] of dashed) expect(selector, selector).toMatch(/oos/);
    expect(css).toMatch(/\.legend-line\.capital\s*\{/);
    expect(css).toMatch(/\.legend-line\.reset-mark\s*\{/);
    const target = host();
    const later = run("approved");
    later.balance.samples = samples.map((sample) => ({ ...sample, time_utc: sample.time_utc.replace("2024", "2025") }));
    renderCombinedChart(target, run("rejected"), later);
    expect(target.querySelector(".reset-label").textContent).toBe("Inicio OOS");
    const titles = [...target.querySelectorAll(".chart-pane-title")].map((node) => node.textContent).join(" | ");
    expect(titles).not.toMatch(/discontinu/);
    expect(titles).toContain("línea fina continua: capital inicial");
    expect(titles).toContain("cero: línea fina continua");
    expect(target.querySelector("svg").getAttribute("aria-label")).not.toMatch(/discontinu/);
  });
  it("uses the same monetary/risk roles for persisted Monte Carlo quantiles", () => {
    const target = host();
    target.innerHTML = journeyPresentation([{ key: "monte_carlo", available: true, result_json: { value: { profit_p10: 10, profit_p50: 20, profit_p90: 30, dd_p50: 5, dd_p90: 15 } } }]);
    expect(target.querySelectorAll('.quantile-plot[data-measure="balance"] [data-quantile]')).toHaveLength(3);
    expect(target.querySelectorAll('.quantile-plot[data-measure="drawdown"] [data-quantile]')).toHaveLength(2);
  });
});
