// @vitest-environment node
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterAll, beforeAll, expect, it } from "vitest";
import { chromium } from "playwright";

let browser;
beforeAll(async () => {
  browser = await chromium.launch();
}, 60000);
afterAll(async () => {
  await browser?.close();
});

const root = join(process.cwd(), "report");
const css = ["shared/tokens.css", "shared/base.css", "index/page.css"]
  .map((file) => readFileSync(join(root, file), "utf8"))
  .join("\n");

it.each([320, 390])("S31/S34: cost labels remain readable at %s px", async (width) => {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  try {
    await page.setContent(`<html lang="es"><head><style>${css}</style></head><body><div class="wrap"><main id="index-body"><section class="panel"><details class="mc-distribution" open><summary>Cost record</summary><table class="data-table mc-facts"><tbody><tr><th scope="row">Fuente</th><td>${"Observed execution costs, commission and swap source. ".repeat(10)}</td></tr><tr><th scope="row">Perfil de ejecución vinculado</th><td>${"a".repeat(64)}</td></tr><tr><th scope="row">Reloj del bróker (perfil vinculado)</th><td>${JSON.stringify({ observed: "b".repeat(180) })}</td></tr></tbody></table></details></section></main></div></body></html>`);
    const actual = await page.locator(".mc-facts th").first().evaluate((node) => {
      const range = document.createRange();
      range.selectNodeContents(node);
      return {
        lines: range.getClientRects().length,
        pageWidth: document.documentElement.scrollWidth,
        viewport: document.documentElement.clientWidth,
      };
    });
    expect(actual.pageWidth).toBeLessThanOrEqual(actual.viewport);
    expect(actual.lines, 'The short label "Fuente" must not break into characters').toBe(1);
  } finally {
    await page.close();
  }
}, 60000);
