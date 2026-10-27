// @vitest-environment node
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { afterAll, beforeAll, expect, it } from "vitest";
import { chromium } from "playwright";

const executable = chromium.executablePath();
const available = existsSync(executable);
const reason = `skipped: Playwright Chromium executable not found at ${executable}`;
if (!available) console.warn(reason);
const chromiumIt = available ? it : it.skip;

let browser;
beforeAll(async () => { if (available) browser = await chromium.launch(); }, 60000);
afterAll(async () => { await browser?.close(); });
const root = join(process.cwd(), "report");
const css = ["shared/tokens.css", "shared/base.css", "index/page.css"]
  .map(file => readFileSync(join(root, file), "utf8")).join("\n");
const labels = ["Fuente", "Perfil de ejecución vinculado",
  "Multiplicadores por día del corte (lunes a domingo)",
  "Swap adicional por lote y noche de cargo (mín.–máx.)",
  "Reloj del bróker (perfil vinculado)"];

chromiumIt.each(["light", "dark"].flatMap(theme =>
  [320, 390, 768, 1440].map(width => [theme, width])))
(`S34: ordinary label words stay intact, values wrap (%s/%s)${available ? "" : ` [${reason}]`}`, async (theme, width) => {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  try {
    await page.setContent(`<html lang="es" data-theme="${theme}"><head><style>${css}</style></head>
      <body><div class="wrap"><main id="index-body"><section class="panel">
      <details class="mc-distribution" open><summary>Cost record</summary>
      <table class="data-table mc-facts"><tbody>${labels.map(label =>
        `<tr><th scope="row">${label}</th><td>${JSON.stringify({ hash: "a".repeat(500) })}</td></tr>`
      ).join("")}</tbody></table></details></section></main></div></body></html>`);
    const actual = await page.evaluate(() => {
      const splits = [];
      document.querySelectorAll(".mc-facts th").forEach(th => {
        const walker = document.createTreeWalker(th, NodeFilter.SHOW_TEXT);
        let node;
        while ((node = walker.nextNode())) {
          for (const match of node.textContent.matchAll(/\p{L}+/gu)) {
            const lines = new Set();
            for (let i = match.index; i < match.index + match[0].length; i++) {
              const range = document.createRange();
              range.setStart(node, i); range.setEnd(node, i + 1);
              lines.add(Math.round(range.getBoundingClientRect().y));
            }
            if (lines.size > 1) splits.push(match[0]);
          }
        }
      });
      return { splits, pageFits: document.documentElement.scrollWidth <= document.documentElement.clientWidth,
        values: [...document.querySelectorAll(".mc-facts td")].map(td => {
          const range = document.createRange(); range.selectNodeContents(td);
          return { fits: td.scrollWidth <= td.clientWidth,
            lines: new Set([...range.getClientRects()].map(r => Math.round(r.y))).size };
        }) };
    });
    expect(actual.splits).toEqual([]);
    expect(actual.pageFits).toBe(true);
    expect(actual.values.every(value => value.fits && value.lines > 1)).toBe(true);
  } finally { await page.close(); }
}, 60000);
