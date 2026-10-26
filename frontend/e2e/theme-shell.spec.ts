import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import {
  approvedPackageResponse, auditResultResponse, campaignResponse, researchBindingResponse, strategyLibraryResponse,
} from "../src/test/fixtures";

/** The page background token: every route must paint the document with it. */
const BACKGROUND = "rgb(23, 27, 32)";

const campaigns = ["20260805-eurusd-h4-turtle-donchian-001", "20260827-gbpjpy-h1-r2-breakout-006", "20260928-audcad-h1-pivot-r2-technical-001"]
  .map((campaign_id, index) => campaignResponse({ id: index + 1, campaign_id, state: index === 2 ? "CAMPAIGN_REJECTED" : "ACTIVE" }));

function reportItem(candidateId: string, verdict: "approved" | "rejected") {
  const strategyId = verdict === "approved" ? "strategy-approved" : "strategy-rejected";
  return {
    candidate_id: candidateId, campaign_id: "campaign-results", verdict,
    symbol: verdict === "approved" ? "EURUSD" : "GBPJPY", timeframe: "H1",
    strategy_id: strategyId, display_name: strategyId, design_id: `design-${candidateId}`,
    completed_at_utc: "2026-01-03T12:00:00Z",
    metrics: { total_net_profit: verdict === "approved" ? 1250.5 : -420.25, return_to_max_drawdown: verdict === "approved" ? 2.1 : -0.4,
      max_drawdown: 600, max_drawdown_percent: 4.5, profit_factor: verdict === "approved" ? 1.42 : 0.83, total_trades: verdict === "approved" ? 41 : 19 },
    source: { id: "operational", label: "Operational database", campaign_id: null },
    result_key: `operational:${candidateId}`,
  };
}
const reportItems = [reportItem("cand-approved", "approved"), ...["cand-r1", "cand-r2", "cand-r3", "cand-r4"].map((id) => reportItem(id, "rejected"))];
const finalResultsCatalogue = {
  items: reportItems, total: reportItems.length,
  counters: { approved: 1, rejected: 4, total: 5 },
  groups: [{ symbol: "EURUSD", timeframe: "H1", count: 1 }, { symbol: "GBPJPY", timeframe: "H1", count: 4 }],
  limit: 25, offset: 0,
  source_coverage: [{ source_id: "operational", label: "Operational database", available: true, count: 5, schema: 85, cause: null }],
};

/** GET-only mocks keyed by pathname; anything else is a 404 the page must render as a themed state. */
function body(pathname: string): unknown {
  switch (pathname) {
    case "/api/campaigns": return campaigns;
    case "/api/research/binding": return researchBindingResponse();
    case "/api/campaigns/creation-schema": return { schema_version: 1, fields: [] };
    case "/api/execution-profiles": return [];
    case "/api/strategy-library": return { strategies: [strategyLibraryResponse()], unavailable_origins: [], partial: false };
    case "/api/approved-packages": return [approvedPackageResponse()];
    case "/api/audit-results": return [auditResultResponse(), auditResultResponse({ id: 2, verdict: "FAIL" })];
    case "/api/operator-jobs": return { items: [], next_cursor: null, summary: null };
    case "/api/campaigns/" + campaigns[1].campaign_id + "/research-requests": return [];
    case "/api/final-results-report": return finalResultsCatalogue;
    case "/api/reports": return [];
    default: return undefined;
  }
}

async function mockApi(page: Page, methods: string[]) {
  // Anchor to the origin: Vite also serves source modules under /src/api/.
  await page.route(new RegExp("^http://[^/]+/api/"), async (route) => {
    methods.push(route.request().method());
    if (route.request().method() !== "GET") return route.fulfill({ status: 405, json: {} });
    const json = body(new URL(route.request().url()).pathname);
    return json === undefined ? route.fulfill({ status: 404, json: { detail: "not mocked" } }) : route.fulfill({ json });
  });
}

const ROUTES = ["/", "/create-campaign", "/research-requests", "/operator-jobs", "/strategies", "/packages",
  "/audit-results", "/audits/run", "/final-results", "/does-not-exist"];

for (const route of ROUTES) {
  for (const width of [320, 390, 768, 1440]) {
    test(`${route} renders on the dark theme at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      const methods: string[] = [];
      await mockApi(page, methods);
      await page.goto(route);
      await expect(page.locator("main")).toBeVisible();
      await page.waitForLoadState("networkidle");
      const shell = await page.evaluate(() => ({
        background: getComputedStyle(document.documentElement).backgroundColor,
        scrollWidth: document.documentElement.scrollWidth,
        clientWidth: document.documentElement.clientWidth,
        themeColor: document.querySelector('meta[name="theme-color"]')?.getAttribute("content"),
      }));
      expect(shell.background).toBe(BACKGROUND);
      expect(shell.themeColor).toBe("#171b20");
      expect(shell.scrollWidth, `${route} at ${width}px`).toBeLessThanOrEqual(shell.clientWidth);
      expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
      expect(methods.every((method) => method === "GET")).toBe(true);
      const name = route === "/" ? "campaigns" : route.slice(1).replaceAll("/", "-");
      await page.screenshot({ path: test.info().outputPath(`${name}-${width}.png`), fullPage: true });
    });
  }
}
