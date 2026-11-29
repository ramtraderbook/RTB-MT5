import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const candidateId = "20260827-gbpjpy-h1-r2-breakout-c007-" + "lineage".repeat(6);
const job = (index: number, overrides: Record<string, unknown> = {}) => ({
  job_id: `job-${String(index).padStart(3, "0")}-` + "durable".repeat(4), kind: "drive", state: "succeeded",
  campaign_public_id: "20260827-gbpjpy-h1-r2-breakout-006", candidate_public_id: candidateId,
  created_at_utc: "2026-08-27T16:00:00Z", finished_at_utc: "2026-08-27T17:00:00Z", exit_code: 0,
  phase: "final-oos", completed_units: 100, total_units: 100, unit: "blocks", recorded_at_utc: "2026-08-27T16:59:56Z",
  execution_outcome: "completed", research_outcome: "oos_passed", research_stage: "final-oos",
  research_reason: "Verified", evaluation_identity: { kind: "oos_result", id: index },
  family_fingerprint: "f".repeat(64), diagnostic_category: "none",
  ...overrides,
});
const items = [
  job(1),
  job(2, { state: "failed", exit_code: 4, execution_outcome: "failed", research_outcome: "insufficient_evidence", research_stage: "native_pipeline", research_reason: "insufficient_real_tick_history", diagnostic_category: "present" }),
  job(3, { candidate_public_id: null, research_outcome: "unknown", research_stage: null, evaluation_identity: null, family_fingerprint: null }),
];
const summary = {
  execution_jobs_total: 3, execution_state_counts: { succeeded: 2, failed: 1 }, execution_outcome_counts: { completed: 2, failed: 1 },
  verified_evaluations_total: 1, oos_passed: 1, oos_failed: 0, unknown_jobs: 2, oos_pass_percent: 100, oos_failed_percent: 0,
  distinct_candidates: 1, distinct_families: 1, unknown_family_jobs: 1, execution_unit: "operator_job",
  evaluation_unit: "database_local_oos_evaluation", family_unit: "advisory_structural_family_fingerprint",
  database_local: true, family_is_economic_independence: false,
};

for (const width of [320, 390, 768, 1440]) {
  test(`operator jobs keep the table inside its region at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const methods: string[] = [];
    // Anchor to the origin: Vite also serves source modules under /src/api/.
    await page.route(new RegExp("^http://[^/]+/api/"), async (route) => {
      methods.push(route.request().method());
      const path = new URL(route.request().url()).pathname;
      if (path === "/api/operator-jobs") return route.fulfill({ json: { items, next_cursor: null, summary } });
      return route.fulfill({ status: 404, json: {} });
    });
    await page.goto("/operator-jobs");
    await expect(page.getByRole("heading", { name: "Operator jobs", exact: true })).toBeVisible();
    const results = page.getByRole("region", { name: "Operator job results" });
    await expect(results).toBeVisible();
    await expect(page.getByRole("region", { name: "Outcome summary" }).getByRole("listitem")).toHaveText([
      "Execution jobs: 3",
      "Verified database-local OOS evaluations: 1",
      "OOS passed: 1 (100%)",
      "OOS failed: 0 (0%)",
      "Positivo no concluyente: no disponible",
      "Unknown jobs: 2",
      "Distinct candidates: 1",
      "Structural family fingerprints: 1; advisory only, not independent economic strategies.",
    ]);
    await expect(page.getByText("Execution jobs: 3", { exact: true })).toBeVisible();
    await expect(results.getByRole("rowheader", { name: /^job-001-/ })).toBeVisible();
    await expect(results.getByRole("link", { name: candidateId }).first()).toHaveAttribute("href", `/candidates/${candidateId}`);
    // The candidate id stays on one line: its link is exactly one text line tall.
    const lineBox = await results.getByRole("link", { name: candidateId }).first().evaluate((node) => node.getClientRects().length);
    expect(lineBox).toBe(1);

    // The region is the tab stop right before its first link (Chromium's datetime-local
    // segments swallow forward Tab, so walk back from inside the region instead).
    await results.getByRole("link").first().focus();
    await page.keyboard.press("Shift+Tab");
    await expect(results).toBeFocused();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
    expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
    const incomplete = (await new AxeBuilder({ page }).include("main").analyze()).incomplete.map((rule) => rule.id);
    expect(incomplete).not.toContain("aria-prohibited-attr");
    expect(methods.every((method) => method === "GET")).toBe(true);
    await page.screenshot({ path: test.info().outputPath(`jobs-${width}.png`), fullPage: true });
  });
}

test("an empty list and a failed load use the page's styled states", async ({ page }) => {
  // Fail until the operator retries: dev StrictMode issues (and aborts) a duplicate first read.
  let failing = true;
  await page.route(new RegExp("^http://[^/]+/api/"), async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path !== "/api/operator-jobs") return route.fulfill({ status: 404, json: {} });
    if (failing) return route.fulfill({ status: 503, json: { detail: "unavailable" } });
    return route.fulfill({ json: { items: [], next_cursor: null, summary: { ...summary, execution_jobs_total: 0 } } });
  });
  await page.goto("/operator-jobs");
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.locator(".jobs-alert")).toBeVisible();
  await page.screenshot({ path: test.info().outputPath("jobs-error.png"), fullPage: true });
  failing = false;
  await page.getByRole("button", { name: "Retry request" }).click();
  await expect(page.locator(".jobs-empty")).toHaveAttribute("role", "status");
  expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
  await page.screenshot({ path: test.info().outputPath("jobs-empty.png"), fullPage: true });
});
