import { expect, test } from "@playwright/test";

// Controlled presentation fixture only: no market measurement or native dispatch.
const item = {
  candidate_id: "20261022-xauusd-h4-macd-rsi-candidate-002",
  campaign_id: "20261022-xauusd-h4-macd-rsi-002",
  verdict: "rejected", symbol: "XAUUSD", timeframe: "H4",
  strategy_id: "20261022-xauusd-h4-macd-rsi-002",
  display_name: "controlled-presentation-fixture-with-long-source-qualified-strategy-identifier",
  design_id: "20261022-xauusd-h4-macd-rsi-002",
  completed_at_utc: "2026-10-22T20:28:16Z",
  metrics: {
    total_net_profit: 10, return_to_max_drawdown: 1, max_drawdown: 10,
    max_drawdown_percent: 0.1, profit_factor: 1.1, total_trades: 30,
  },
  source: { id: "fixture", label: "Controlled presentation fixture", campaign_id: null },
  result_key: "fixture:20261022-xauusd-h4-macd-rsi-candidate-002",
  detail_url: "/final-results-report/sources/fixture/20261022-xauusd-h4-macd-rsi-candidate-002",
};

for (const width of [1440, 390]) {
  test(`contains the final-results table and preserves column labels at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.route("**/api/final-results-report?*", (route) => route.fulfill({
      json: {
        items: [item], total: 1, counters: { approved: 0, rejected: 1, total: 1 },
        groups: [{ symbol: "XAUUSD", timeframe: "H4", count: 1 }],
        source_coverage: [], limit: 25, offset: 0,
      },
    }));
    await page.goto("/final-results");
    await expect(page.getByRole("link", { name: item.display_name, exact: true })).toBeVisible();
    const geometry = await page.evaluate(() => ({
      viewport: innerWidth, document: document.documentElement.scrollWidth,
    }));
    expect(geometry.document).toBeLessThanOrEqual(geometry.viewport);
    const labels = await page.locator(".final-results-table tbody tr:first-child td")
      .evaluateAll((cells) => cells.map((cell) => cell.getAttribute("data-label")));
    const headers = (await page.locator(".final-results-table thead th").allTextContents()).slice(1);
    expect(labels).toEqual(headers);
    if (width < 720) {
      const captionWidth = await page.locator(".final-results-table caption")
        .evaluate((cell) => cell.getBoundingClientRect().width);
      const tableWidth = await page.locator(".final-results-table")
        .evaluate((cell) => cell.getBoundingClientRect().width);
      expect(captionWidth).toBeGreaterThanOrEqual(tableWidth - 2);
      await expect(page.locator('[data-label="Max DD"] > span')).toHaveCount(1);
      const firstLabel = await page.locator(".final-results-table tbody td").first()
        .evaluate((cell) => getComputedStyle(cell, "::before").content);
      expect(firstLabel).toBe('"Source"');
    }
  });
}
