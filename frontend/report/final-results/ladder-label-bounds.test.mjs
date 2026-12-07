// @vitest-environment node
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { chromium } from "playwright";
import { journeyPresentation } from "./presentation.mjs";

const css = readFileSync(fileURLToPath(new URL("./page.css", import.meta.url)), "utf8");
const available = existsSync(chromium.executablePath());
let browser;
const row = {
  key: "monte_carlo", available: true, passed: true,
  result_json: { n_simulations: 10, profit_p10: 1, profit_p50: 1, profit_p90: 1,
    dd_p50: 1, dd_p80: 1, dd_p90: 1, dd_p95: 1 },
  distribution: { status: "recorded", value: { capital: { amount: 100 },
    levels: [50, 90, 95], metrics: [{ name: "net_profit", unit: "account_currency",
      original: 1, quantiles: [1, 1, 1], worst_observed: 1,
      defined: 10, evaluated: 10, unavailable: 0 }] } },
};

beforeAll(async () => { if (available) browser = await chromium.launch({ headless: true }); }, 60000);
afterAll(async () => { await browser?.close(); });

describe("Monte Carlo label bounds at the actual rendered font size (S76)", () => {
  for (const theme of ["dark", "light"]) for (const width of [320, 390, 768, 1440]) {
    const name = `${theme} ${width}: every coincident-quantile and marker label fits its viewBox`;
    it.skipIf(!available)(available ? name : `${name}; skipped: Chromium missing at ${chromium.executablePath()}`, async () => {
      const page = await browser.newPage({ viewport: { width, height: 1000 } });
      try {
        await page.setContent(`<!doctype html><html lang="es" data-theme="${theme}"><head><style>${css}</style></head><body><main class="wrap"><h1>Controlled evidence</h1>${journeyPresentation([row])}</main></body></html>`);
        await page.evaluate(() => document.fonts.ready);
        const plots = await page.locator("svg.ladder-plot").evaluateAll(nodes => nodes.map(svg => ({
          width: svg.viewBox.baseVal.width, height: svg.viewBox.baseVal.height,
          labels: [...svg.querySelectorAll("text.ladder-label")].map(text => {
            const b = text.getBBox();
            return { text: text.textContent, baseline: Number(text.getAttribute("y")),
              x: b.x, y: b.y, right: b.x + b.width, bottom: b.y + b.height };
          }),
        })));
        expect(plots).toHaveLength(3);
        expect(plots[0].labels).toHaveLength(0);
        expect(plots[1].labels).toHaveLength(0);
        expect(plots[2].labels.length).toBeGreaterThan(0);
        for (const plot of plots.slice(2)) {
          const baselines = plot.labels.map(l => l.baseline).sort((a, b) => a - b);
          expect(baselines[0]).toBeGreaterThan(0);
          for (let i = 1; i < baselines.length; i++) expect(baselines[i] - baselines[i - 1]).toBeGreaterThanOrEqual(17);
          for (const label of plot.labels) {
            expect(label.x, label.text).toBeGreaterThanOrEqual(0);
            expect(label.y, label.text).toBeGreaterThanOrEqual(0);
            expect(label.right, label.text).toBeLessThanOrEqual(plot.width);
            expect(label.bottom, label.text).toBeLessThanOrEqual(plot.height);
          }
        }
      } finally { await page.close(); }
    }, 60000);
  }
});
