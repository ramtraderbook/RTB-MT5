import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const projection = (stage: "REQUEST_VALIDATED" | "READY_FOR_AUTHORING", action: "CREATE" | "ADVANCE") => ({
  request_id: "req-e2e", campaign_id: "campaign-e2e", candidate_id: null, design_id: null,
  execution_mode: "STAGED", stage, outcome: "CHECKPOINT_COMMITTED", assumptions: [], ambiguities: [],
  instruction_sha256: "a".repeat(64), job_id: null, action_id: `action-${action.toLowerCase()}`, action,
});

test("keyboard-accessible staged workflow suppresses duplicates and resumes", async ({ page }) => {
  let creates = 0; let advances = 0;
  await page.route(/\/api\/(campaigns\/.*\/research-requests|research-requests\/.*\/advance)$/, async (route) => {
    if (route.request().url().endsWith("/advance")) { advances++; await route.fulfill({ json: projection("READY_FOR_AUTHORING", "ADVANCE"), status: 202 }); return; }
    if (route.request().url().includes("research-requests")) { creates++; await new Promise((resolve) => setTimeout(resolve, 100)); await route.fulfill({ json: projection("REQUEST_VALIDATED", "CREATE"), status: 202 }); return; }
  });
  await page.goto("/research-requests");
  await expect(page.getByRole("navigation", { name: "Research workflow" })).toBeVisible();
  await page.getByLabel("Campaign ID").fill("campaign-e2e");
  await page.getByLabel("Instructions").fill("Trade the trend on closed bars.");
  const create = page.getByRole("button", { name: "Create research request" });
  await create.click();
  await expect(page.getByRole("button", { name: "Creating request…" })).toBeDisabled();
  await expect(page.getByText("Request req-e2e")).toBeVisible();
  await expect(page.getByText("Action ID:", { exact: false })).toContainText("action-create");
  await expect(page.getByText("Operator job:", { exact: false })).toHaveCount(0);
  expect(creates).toBe(1);
  await page.getByRole("button", { name: "Resume next checkpoint" }).click();
  await expect(page.getByText("Ready for authoring", { exact: true }).first()).toBeVisible();
  expect(advances).toBe(1);
  const violations = await new AxeBuilder({ page }).analyze();
  expect(violations.violations).toEqual([]);
});

test("audit result is attributed to the exact edited candidate", async ({ page }) => {
  await page.route("**/api/audits/run", async (route) => route.fulfill({ status: 200, json: {
    id: 1, approved_package_id: 2, audit_hash: "a".repeat(64), deals_sha256: "b".repeat(64), terminal_id: "demo-terminal",
    account_login: 1, account_kind: "demo", window_start_utc: "2026-01-01T00:00:00Z", window_end_utc: "2026-01-02T00:00:00Z",
    verdict: "BLOCKED", blocked_reason: "Evidence mismatch", comparison: null, threshold_config: {}, deal_count: 0, recorded_at_utc: "2026-01-02T00:00:00Z",
  }}));
  await page.goto("/audits/run?candidate_id=1");
  await page.getByLabel("Terminal ID").fill("demo-terminal");
  await page.getByLabel("Candidate ID").fill("42");
  await page.getByLabel("Window start (UTC)").fill("2026-01-01T00:00:00Z");
  await page.getByLabel("Window end (UTC)").fill("2026-01-02T00:00:00Z");
  await page.getByRole("button", { name: "Run audit" }).click();
  await expect(page.getByText("Candidate: 42")).toBeVisible();
  await expect(page.getByText("Verdict: BLOCKED")).toBeVisible();
});
