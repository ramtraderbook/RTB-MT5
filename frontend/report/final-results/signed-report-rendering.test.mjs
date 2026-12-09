// @vitest-environment node
import { createServer } from 'node:http';
import { existsSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';

const directory = fileURLToPath(new URL('.', import.meta.url));
const available = existsSync(chromium.executablePath());
let browser, server, origin;
beforeAll(async () => {
  if (!available) return;
  server = createServer((request, response) => {
    const name = decodeURIComponent(new URL(request.url, 'http://localhost').pathname.slice(1));
    if (!/^[\w.-]+\.(mjs|css)$/.test(name)) { response.writeHead(404).end(); return; }
    try { response.writeHead(200, { 'Content-Type': name.endsWith('.mjs') ? 'text/javascript' : 'text/css' }); response.end(readFileSync(`${directory}/${name}`)); }
    catch { response.writeHead(404).end(); }
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  origin = `http://127.0.0.1:${server.address().port}`;
  browser = await chromium.launch({ headless: true });
}, 60000);
afterAll(async () => { await browser?.close(); if (server) await new Promise(resolve => server.close(resolve)); });

describe('signed report rendering', () => {
  for (const width of [1920, 1366]) it.skipIf(!available)(`${width}px: Monte Carlo slider stays within its label`, async () => {
    const page = await browser.newPage({ viewport: { width, height: 1000 } });
    try {
      await page.goto(`${origin}/page.css`);
      await page.setContent(`<head><link rel="stylesheet" href="${origin}/page.css"><link rel="stylesheet" href="${origin}/edge-reference.css"></head><body><main style="width: 900px" id="host"></main></body>`);
      const dimensions = await page.evaluate(async origin => {
        const { renderMonteCarloReference } = await new Function('url', 'return import(url)')(`${origin}/edge-reference.mjs`);
        const point = { trade_index: 0, original: 100, p5: 100, p25: 100, p50: 100, p75: 100, p95: 100 };
        document.querySelector('#host').innerHTML = renderMonteCarloReference({ available: true, rows: [], bands: [point] });
        const label = document.querySelector('.edge-slider');
        return { scroll: label.scrollWidth, client: label.clientWidth };
      }, origin);
      expect(dimensions.scroll).toBeLessThanOrEqual(dimensions.client);
    } finally { await page.close(); }
  }, 60000);
  for (const width of [320, 390]) it.skipIf(!available)(`${width}px: breakdown values do not overlap`, async () => {
    const page = await browser.newPage({ viewport: { width, height: 1000 } });
    try {
      await page.goto(`${origin}/page.css`);
      await page.setContent(`<html data-theme="dark"><head><link rel="stylesheet" href="${origin}/page.css"><link rel="stylesheet" href="${origin}/edge-reference.css"><link rel="stylesheet" href="${origin}/polish.css"></head><body><main id="host"></main></body></html>`);
      await page.evaluate(async origin => {
        const { mountBreakdowns } = await new Function('url', 'return import(url)')(`${origin}/breakdowns-panel.mjs`);
        const trades = Array.from({ length: 7 }, (_, i) => ({ net: 12345 + i, direction: 'long', open_time: `2024-01-0${i + 1}T00:00:00Z`, close_time: `2024-01-0${i + 1}T01:00:00Z`, duration_seconds: [600, 7200, 36000, 100000, 400000, 1000000, 2000000][i] }));
        mountBreakdowns(document.querySelector('#host'), { selected_model4_is: { trade_ledger: { status: 'available', trades } }, final_oos: { trade_ledger: { status: 'available', trades: [] } } });
      }, origin);
      await page.waitForTimeout(100);
      for (const selector of ['.breakdowns__day', '.breakdowns__duration']) {
        const labels = await page.locator(`${selector} .breakdowns__value`).evaluateAll(nodes => nodes.filter(n => getComputedStyle(n).visibility === 'visible').map(n => { const r = n.getBoundingClientRect(); return { font: parseFloat(getComputedStyle(n).fontSize), left: r.left, right: r.right, top: r.top, bottom: r.bottom }; }));
        expect(labels.length).toBeGreaterThan(0);
        for (const label of labels) expect(label.font).toBeGreaterThanOrEqual(11);
        for (let i = 0; i < labels.length; i++) for (let j = i + 1; j < labels.length; j++) {
          const a = labels[i], b = labels[j]; expect(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top).toBe(true);
        }
      }
      for (const selector of ['.breakdowns__month', '.breakdowns__hour']) {
        const items = await page.locator(`${selector} .breakdowns__labels > span`).evaluateAll(nodes => nodes.filter(n => getComputedStyle(n).visibility === 'visible').map(n => [...n.children].map(child => { const range = document.createRange(); range.selectNodeContents(child); const r = range.getBoundingClientRect(); return { left: r.left, right: r.right, text: child.textContent }; })));
        expect(items.length).toBeGreaterThan(1);
        for (const item of items) { expect(item[0].text).not.toBe(''); expect(item[1].text).not.toBe(''); }
        for (let i = 1; i < items.length; i++) for (let row = 0; row < 2; row++) expect(items[i][row].left - items[i - 1][row].right).toBeGreaterThanOrEqual(3.5);
      }
    } finally { await page.close(); }
  }, 60000);
  it.skipIf(!available)('320px: signed trade cells retain contrast at the scroll edge', async () => {
    const page = await browser.newPage({ viewport: { width: 320, height: 1000 } });
    try {
      await page.goto(`${origin}/page.css`);
      await page.setContent(`<html data-theme="dark"><head><link rel="stylesheet" href="${origin}/page.css"></head><body><main id="host"></main></body></html>`);
      const result = await page.evaluate(async origin => {
        const { mountTradesTable } = await new Function('url', 'return import(url)')(`${origin}/trades-table.mjs`);
        const trades = [1000, -1000].map((net, i) => ({ net, direction: 'long', symbol: 'TEST', open_time: '2024-01-01T00:00:00Z', close_time: `2024-01-0${i + 2}T00:00:00Z` }));
        mountTradesTable(document.querySelector('#host'), { selected_model4_is: { trade_ledger: { status: 'available', trades } } });
        const scroll = document.querySelector('.trades-table__scroll'); const cell = scroll.querySelector('td[data-column="net"]');
        scroll.scrollLeft = cell.offsetLeft + cell.offsetWidth - scroll.clientWidth;
        const rgb = color => color.match(/[\d.]+/g).slice(0, 3).map(Number);
        const lum = color => rgb(color).map(n => { n /= 255; return n <= .04045 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4; }).reduce((sum, n, i) => sum + n * [.2126, .7152, .0722][i], 0);
        const background = getComputedStyle(scroll); const bg = lum(background.backgroundColor);
        return { image: background.backgroundImage, ratios: [...scroll.querySelectorAll('td.trades-table__positive, td.trades-table__negative')].map(td => { const fg = lum(getComputedStyle(td).color); return (Math.max(fg, bg) + .05) / (Math.min(fg, bg) + .05); }) };
      }, origin);
      expect(result.image).toBe('none'); expect(result.ratios).toHaveLength(2); for (const ratio of result.ratios) expect(ratio).toBeGreaterThanOrEqual(4.5);
    } finally { await page.close(); }
  }, 60000);
});
