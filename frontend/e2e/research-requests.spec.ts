import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const campaignId = "20260827-gbpjpy-h1-" + "r2-breakout".repeat(12) + "-006";
const designId = "design-" + "immutable".repeat(14);
const candidateId = "candidate-" + "lineage".repeat(16);
const assumptions = ["Closed bars only", "Spread taken from the bound profile", "Closed bars only", "No weekend gaps assumed"];
const projection = (requestId: string, overrides: Record<string, unknown> = {}) => ({
  request_id: requestId, campaign_id: campaignId, candidate_id: candidateId, design_id: designId,
  execution_mode: "AUTOMATIC", stage: "READY_FOR_AUTHORING", outcome: "CHECKPOINT_COMMITTED",
  assumptions, ambiguities: [], instruction_sha256: "a".repeat(64),
  job_id: "job-" + "durable".repeat(10), action_id: "action-" + "advance".repeat(12), action: "ADVANCE",
  ...overrides,
});
const requests = [
  projection("req-ready"),
  projection("req-blocked", {
    stage: "CLARIFICATION_REQUIRED", outcome: "CLARIFICATION_REQUIRED", candidate_id: null, design_id: null,
    job_id: null, ambiguities: ["Exit rule is missing"], assumptions: [], action: "CREATE",
  }),
  projection("req-staged", { execution_mode: "STAGED", stage: "REQUEST_VALIDATED" }),
];

for (const width of [320, 390, 768, 1440]) {
  test(`request monitor keeps lineage reachable without overflow at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const methods: string[] = [];
    // Anchor to the origin: Vite also serves source modules under /src/api/.
    await page.route(new RegExp("^http://[^/]+/api/"), async (route) => {
      methods.push(route.request().method());
      const path = new URL(route.request().url()).pathname;
      if (path === "/api/results-source") return route.fulfill({ status: 404, json: {} });
      if (path === `/api/campaigns/${campaignId}/research-requests`) return route.fulfill({ json: requests });
      return route.fulfill({ status: 404, json: {} });
    });
    await page.goto("/research-requests");
    await expect(page.getByRole("heading", { name: "Research request monitoring", exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "Persisted research requests" })).toHaveAttribute("aria-live", "polite");
    await page.getByLabel("Campaign ID").fill(campaignId);
    await page.getByRole("button", { name: "Load persisted requests" }).click();

    await expect(page.getByRole("heading", { name: "Request req-ready" })).toBeVisible();
    await expect(page.locator(".requests-inventory")).toContainText("Persisted requests 3");
    await expect(page.locator(".requests-inventory")).toContainText("Ready for authoring 1 · Clarification required 1 · Request validated 1");
    // Lineage is visible without expanding anything.
    await expect(page.getByRole("link", { name: candidateId }).first()).toBeVisible();
    await expect(page.getByRole("link", { name: candidateId }).first()).toHaveAttribute("href", `/candidates/${candidateId}`);
    await expect(page.getByRole("link", { name: designId }).first()).toHaveAttribute("href", `/designs/${designId}`);
    await expect(page.getByRole("link", { name: campaignId }).first()).toHaveAttribute("href", `/campaigns/${campaignId}`);
    await expect(page.getByRole("link", { name: "job-" + "durable".repeat(10) }).first()).toHaveAttribute("href", "/operator-jobs");
    await expect(page.getByRole("button", { name: /create|advance|resume|retry/i })).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);

    const assumptionSummaries = page.locator(".research-requests summary", { hasText: "Assumptions (4)" });
    await expect(assumptionSummaries).toHaveCount(2);
    for (const summary of await assumptionSummaries.all()) {
      await summary.focus();
      await page.keyboard.press("Enter");
      await expect(summary.locator("..")).toHaveAttribute("open", "");
    }
    await expect(page.getByText("Exit rule is missing")).toBeVisible();
    await expect(page.getByText("Spread taken from the bound profile").first()).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
    expect(methods.every((method) => method === "GET")).toBe(true);
    await page.screenshot({ path: test.info().outputPath(`requests-${width}.png`), fullPage: true });
  });
}

test("a failed load keeps the typed campaign and offers no page reload", async ({ page }) => {
  await page.route(new RegExp("^http://[^/]+/api/"), async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/campaigns/unknown-campaign/research-requests") return route.fulfill({ status: 404, json: { detail: "campaign not found" } });
    if (path === "/api/campaigns/empty-campaign/research-requests") return route.fulfill({ json: [] });
    return route.fulfill({ status: 404, json: {} });
  });
  await page.goto("/research-requests");
  await page.getByLabel("Campaign ID").fill("unknown-campaign");
  await page.getByRole("button", { name: "Load persisted requests" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByLabel("Campaign ID")).toHaveValue("unknown-campaign");
  await expect(page.getByRole("button", { name: "Reload page" })).toHaveCount(0);
  await page.screenshot({ path: test.info().outputPath("requests-error.png"), fullPage: true });

  await page.getByLabel("Campaign ID").fill("empty-campaign");
  await page.getByRole("button", { name: "Load persisted requests" }).click();
  await expect(page.locator(".requests-empty")).toHaveAttribute("role", "status");
  expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
  await page.screenshot({ path: test.info().outputPath("requests-empty.png"), fullPage: true });
});
