import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const projection = (stage: "REQUEST_VALIDATED" | "READY_FOR_AUTHORING", action: "CREATE" | "ADVANCE") => ({
  request_id: "req-e2e", campaign_id: "campaign-e2e", candidate_id: null, design_id: null,
  execution_mode: "STAGED", stage, outcome: "CHECKPOINT_COMMITTED", assumptions: [], ambiguities: [],
  instruction_sha256: "a".repeat(64), job_id: null, action_id: `action-${action.toLowerCase()}`, action,
});

test("keyboard-accessible browser monitors MCP-authored requests without authoring", async ({ page }) => {
  let reads = 0; const mutations: string[] = [];
  await page.route(/\/api\/campaigns\/.*\/research-requests$/, async (route) => {
    const method = route.request().method();
    if (method !== "GET") {
      mutations.push(method);
      await route.fulfill({ status: 405 });
      return;
    }
    reads++;
    const state = reads === 1
      ? projection("REQUEST_VALIDATED", "CREATE")
      : { ...projection("READY_FOR_AUTHORING", "ADVANCE"), design_id: "design-e2e" };
    await route.fulfill({ json: [state], status: 200 });
  });
  await page.goto("/research-requests");
  await expect(page.getByRole("navigation", { name: "Research workflow" })).toBeVisible();
  await page.getByLabel("Campaign ID").fill("campaign-e2e");
  await expect(page.getByLabel("Instructions")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /create|advance|resume|retry/i })).toHaveCount(0);
  await page.getByRole("button", { name: "Load persisted requests" }).click();
  await expect(page.getByText("Request req-e2e")).toBeVisible();
  await expect(page.getByText("Action ID:", { exact: false })).toContainText("action-create");
  await expect(page.getByText("Operator job:", { exact: false })).toHaveCount(0);
  await page.getByRole("button", { name: "Refresh persisted requests" }).click();
  await expect(page.getByText("Ready for authoring", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("Design ID:", { exact: false })).toContainText("design-e2e");
  expect(reads).toBe(2);
  expect(mutations).toEqual([]);
  const violations = await new AxeBuilder({ page }).analyze();
  expect(violations.violations).toEqual([]);
});

test("professional dossier renders exact persisted lineage through read-only requests", async ({ page }) => {
  const methods: string[] = [];
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  const candidate = {
    id: 42, campaign_id: 7, candidate_id: "cand-professional", state: "APPROVED_FOR_DEMO",
    params: {}, lineage_strategy_id: "strategy-professional", generation: 0,
    optimization_passes: 1, parameter_count: 1, complexity_score: 1,
    created_at_utc: "2026-01-01T00:00:00Z",
  };
  const dossier = {
    candidate, outcome: "APPROVED_FOR_DEMO", outcome_reason: "Authenticated approval.",
    timeline: [], optimization_attempts: [], design: null, report_slugs: [], limitations: [],
    screening: null, funnel_calibration: null,
    professional_summary: {
      status: "PASS", profile_conformance: "PASS", statistical_sufficiency: "PASS",
      causality: "PASS", true_walk_forward: "PASS", reproducibility: "PASS", blockers: [],
    },
    professional_evidence: {
      integrity: "PASS", next_action: "Review approved package and reproducibility lineage.",
      oos_status: "PASS", total_search_cost: 2, summary_lineage_sha256: "d".repeat(64),
      staged_search: {
        integrity: "PASS", selection_total: 2,
        categories: { decisive_model4: 2 }, validation_counts: { final_oos_model4: 1 },
        roots: { decisive_root_sha256: "1".repeat(64) }, policy: {}, shortlist: {}, attempts: [],
      },
      profile: { profile_id: 7, profile_sha256: "a".repeat(64), model: 4, status: "PASS", fields: { terminal_id: { value: "research-01" } } },
      causality: { record_id: 8, status: "PASS", sha256: "b".repeat(64), recorded_at_utc: "2026-01-01T00:00:00Z" },
      true_walk_forward: { record_id: 9, status: "PASS", sha256: "c".repeat(64), recorded_at_utc: "2026-01-02T00:00:00Z" },
      attempts: [{ attempt_id: "attempt-final", stage: "final-oos", ordinal: 1, state: "COMMITTED", verdict: "PASS", receipt_sha256: "e".repeat(64), evidence_valid: true, dispatched_at_utc: "2026-01-01T00:00:00Z", committed_at_utc: "2026-01-01T01:00:00Z" }],
      walk_forward_checkpoints: [{ kind: "VALIDATION", fold_index: 1, ordinal: 1, payload: { net_profit: 2 }, payload_sha256: "f".repeat(64) }],
    }, optimization_trials: [],
  };
  await page.route(/^http:\/\/[^/]+\/api\//, async (route) => {
    methods.push(route.request().method());
    const url = route.request().url();
    // The shell's results-source probe would otherwise receive the dossier body.
    if (url.endsWith("/results-source")) return route.fulfill({ status: 404, json: {} });
    if (url.endsWith("/reports")) return route.fulfill({ json: [], status: 200 });
    if (url.endsWith("/monte-carlo-visualization")) return route.fulfill({ json: { status: "legacy_absent", artifact: null, reason: "Not recorded." }, status: 200 });
    return route.fulfill({ json: dossier, status: 200 });
  });
  await page.goto("/candidates/cand-professional");
  expect(pageErrors).toEqual([]);
  // Since 6a75dd6b the lineage lives in the collapsed "Technical evidence and lineage" disclosure.
  await page.getByText("Technical evidence and lineage", { exact: true }).click();
  await expect(page.getByRole("heading", { name: "Authenticated attempts" })).toBeVisible();
  await expect(page.getByText("attempt-final")).toBeVisible();
  await expect(page.getByText("VALIDATION fold 1 ordinal 1")).toBeVisible();
  expect(methods.length).toBeGreaterThan(0);
  expect(new Set(methods)).toEqual(new Set(["GET"]));
});

test("controlled non-edge dossier reads the same candidate from the real API", async ({ page }) => {
  const candidateId = process.env.RTB_CONTROLLED_PROOF_CANDIDATE_ID;
  test.skip(!candidateId, "RTB_CONTROLLED_PROOF_CANDIDATE_ID is required");
  const methods: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/")) methods.push(request.method());
  });

  await page.goto(`/candidates/${candidateId}`);
  await expect(page.getByRole("heading", { name: "Evidence lineage" })).toBeVisible();
  await expect(page.getByText("Integrity: PASS", { exact: true }).first()).toBeVisible();
  await expect(page.getByText(/Outcome:\s*APPROVED FOR DEMO/)).toBeVisible();
  expect(methods.length).toBeGreaterThan(0);
  expect(new Set(methods)).toEqual(new Set(["GET"]));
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
