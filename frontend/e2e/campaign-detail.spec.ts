import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const campaignId = "20260827-gbpjpy-h1-r2-breakout-006";
const designId = "20260827-gbpjpy-h1-r2-breakout-007";
const candidateId = "20260827-gbpjpy-h1-r2-breakout-c007";
const campaign = {
  id: 6, campaign_id: campaignId, state: "ACTIVE", screening_opt_in: false, activated: true,
  real_tick_admission_policy: "required",
  spec: {
    symbol: "GBPJPY", timeframe: "H1", idea: "Range breakout ".repeat(20).trim(),
    execution_fidelity: { policy: "funnel-v1", policy_sha256: "9".repeat(64) },
    robustness: { walk_forward: { folds: 5 }, sensitivity: { steps: [-0.2, -0.1, 0.1, 0.2] } },
  },
  limits: { max_candidates: 3, max_runtime_hours: 48, notes: "Bounded ".repeat(30).trim() },
  train_start_utc: "2018-01-01T00:00:00Z", train_end_utc: "2023-12-31T00:00:00Z",
  validation_start_utc: "2024-01-01T00:00:00Z", validation_end_utc: "2024-06-30T00:00:00Z",
  oos_start_utc: "2024-07-01T00:00:00Z", oos_end_utc: "2025-06-30T00:00:00Z",
  created_at_utc: "2026-08-27T00:00:00Z",
};
const reason = "Rejected at the decisive Model4 revalidation because the shortlisted point failed the profit factor floor after costs";
const comparison = { campaign_id: campaignId, rows: [
  { design_id: designId, candidate_id: candidateId, outcome: "CANDIDATE_REJECTED", reason, metrics: [
    { label: "Profit factor", value: 0.91, unit: null, provenance: "oos_results.metrics_json", unavailable_reason: null },
  ], report_slugs: [] },
  { design_id: "20260827-gbpjpy-h1-r2-breakout-008", candidate_id: null, outcome: "GENERATION_FAILED", reason: "compile", metrics: [
    { label: "Profit factor", value: null, unit: null, provenance: "strategy_designs", unavailable_reason: "No candidate was minted for this design." },
  ], report_slugs: [] },
] };
const dossier = {
  design: { design_id: designId, campaign_id: campaignId, status: "VERIFIED", candidate_id: candidateId, failure_stage: null, created_at_utc: "2026-08-27T00:00:00Z", finalized_at_utc: "2026-08-27T01:00:00Z" },
  outcome: "CANDIDATE_REJECTED", outcome_reason: reason,
  timeline: [
    { key: "generation", status: "passed", label: "Code generation", reason: "Generated and verified.", occurred_at_utc: null, source: "strategy_designs", metrics: [], thresholds: [] },
    { key: "compilation", status: "unavailable", label: "Compilation", reason: "No compilation record is persisted.", occurred_at_utc: null, source: "strategy_designs", metrics: [], thresholds: [] },
    { key: "smoke", status: "not_reached", label: "Smoke test", reason: null, occurred_at_utc: null, source: "strategy_designs", metrics: [], thresholds: [] },
  ],
  report_slugs: [], candidate_id: candidateId,
};

async function mockApi(page: Page, methods: string[]) {
  // Anchor to the origin: Vite also serves source modules under /src/api/.
  await page.route(new RegExp("^http://[^/]+/api/"), async (route) => {
    methods.push(route.request().method());
    const path = new URL(route.request().url()).pathname;
    if (path === `/api/campaigns/${campaignId}`) return route.fulfill({ json: campaign });
    if (path === `/api/campaigns/${campaignId}/comparison`) return route.fulfill({ json: comparison });
    if (path === `/api/designs/${designId}/dossier`) return route.fulfill({ json: dossier });
    if (path === "/api/reports") return route.fulfill({ json: [] });
    return route.fulfill({ status: 404, json: {} });
  });
}

async function noDocumentScroll(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
}

for (const width of [320, 390, 768, 1440]) {
  test(`campaign detail keeps declared JSON and the comparison contained at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const methods: string[] = [];
    await mockApi(page, methods);
    await page.goto(`/campaigns/${campaignId}`);
    await expect(page.getByRole("heading", { name: campaignId, level: 2 })).toBeVisible();
    await expect(page.locator(".campaign-detail .eyebrow")).toHaveText("Campaign");
    const region = page.getByRole("region", { name: "Campaign comparison results" });
    await expect(region).toBeVisible();
    await expect(region.getByRole("link", { name: designId })).toHaveAttribute("href", `/designs/${designId}`);
    await expect(region.getByRole("link", { name: candidateId })).toHaveAttribute("href", `/candidates/${candidateId}`);
    await noDocumentScroll(page);

    for (const title of ["Declared spec", "Declared limits"]) {
      const summary = page.locator(".campaign-detail summary", { hasText: title });
      await summary.focus();
      await page.keyboard.press("Enter");
      await expect(summary.locator("..")).toHaveAttribute("open", "");
    }
    await expect(page.getByText(/"policy_sha256"/)).toBeVisible();
    await noDocumentScroll(page);

    await region.getByRole("link", { name: designId }).focus();
    await page.keyboard.press("Shift+Tab");
    await expect(region).toBeFocused();
    expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
    const incomplete = (await new AxeBuilder({ page }).include("main").analyze()).incomplete.map((rule) => rule.id);
    expect(incomplete).not.toContain("aria-prohibited-attr");
    expect(methods.every((method) => method === "GET")).toBe(true);
    await page.screenshot({ path: test.info().outputPath(`campaign-${width}.png`), fullPage: true });
  });

  test(`design detail keeps the lifecycle compact at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const methods: string[] = [];
    await mockApi(page, methods);
    await page.goto(`/designs/${designId}`);
    await expect(page.getByRole("heading", { name: designId, level: 2 })).toBeVisible();
    await expect(page.locator(".design-detail .eyebrow")).toHaveText("Design");
    await expect(page.getByRole("link", { name: campaignId })).toHaveAttribute("href", `/campaigns/${campaignId}`);
    await expect(page.getByRole("link", { name: candidateId })).toHaveAttribute("href", `/candidates/${candidateId}`);
    await expect(page.getByRole("heading", { name: "Compilation: unavailable" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Smoke test: not reached" })).toBeVisible();
    await noDocumentScroll(page);
    expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
    expect(methods.every((method) => method === "GET")).toBe(true);
    await page.screenshot({ path: test.info().outputPath(`design-${width}.png`), fullPage: true });
  });
}
