import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { candidateDetailResponse, candidateResponse } from "../src/test/fixtures";

const candidateId = "20260827-gbpjpy-h1-r2-breakout-c007";
const digest = "14b747946688216ee75bead4516a49d7e25a9181405391fcb9609c5c60476dbb";
const metric = (label: string, value: number | string, provenance: string) => ({ label, value, unit: null, provenance, unavailable_reason: null });
const candidate = candidateResponse({
  id: 7, candidate_id: candidateId, state: "OPTIMIZED",
  params: { InpCommissionGBPPerLotRoundTrip: 7, InpEntryChannelBars: 20, InpRewardRisk: 2 },
});
const dossier = {
  candidate, outcome: "OPTIMIZED", outcome_reason: `compile:selected-generation:${digest}`,
  timeline: [
    { key: "compilation", status: "passed", label: "Compilation", reason: `compile:selected-generation:${digest}`, occurred_at_utc: "2026-08-27T01:00:00Z", source: "strategy_designs", metrics: [], thresholds: [] },
    { key: "optimization", status: "passed", label: "Optimization", reason: "funnel-selection:model1:pass=1", occurred_at_utc: "2026-08-27T02:00:00Z", source: "persisted_gate_result", metrics: [
      metric("Highest observed objective score", 4.1409, "optimization_results.best_score"),
      metric("Optimization pass 1 · grid metrics · item 1 · net profit", 1211.09, "optimization_results.pass[1].grid_metrics_json[0].net_profit"),
    ], thresholds: [] },
    { key: "oos", status: "not_reached", label: "Out-of-sample", reason: "Pipeline stopped", occurred_at_utc: null, source: "pipeline_order", metrics: [], thresholds: [] },
  ],
  optimization_attempts: [],
  design: { design_id: "20260827-gbpjpy-h1-r2-breakout-007", campaign_id: "20260827-gbpjpy-h1-r2-breakout-006", status: "VERIFIED", candidate_id: candidateId, failure_stage: null, created_at_utc: "2026", finalized_at_utc: "2026" },
  report_slugs: [], limitations: [], screening: null, funnel_calibration: null,
  professional_summary: null, professional_evidence: null,
  optimization_trials: [{ pass_number: 1, ordinal: 1, parameters: { InpEntryChannelBars: 20 }, metrics: {}, verdict: "observed", tester_receipt_sha256: "e".repeat(64) }],
};
const readiness = {
  candidate_state: "OPTIMIZED", next_stage: "OUT_OF_SAMPLE_PASSED", binding_matches: true, ready: false,
  blockers: ["Close the research terminal before driving."], powershell_command: "python -m rtb.orchestrator --candidate-id " + candidateId + " --db research.db --registry config/terminals.yaml",
  processes: [{ pid: 4242, executable_path: "C:/MT5/Research-01/terminal64.exe", command_line: "C:/MT5/Research-01/terminal64.exe /portable /config:" + "C:/MT5/Research-01/config/" + "tester".repeat(8) + ".ini", blocks_selected_terminal: true, registered_terminal_id: "research_01", guard_classification: "FOREIGN" }],
  preview: {
    complexity: { observed: 3, limit: 50, status: "below" },
    tick_coverage: { status: "covered", windows: [{ start_utc: "2025-01-01T00:00:00Z", end_exclusive_utc: "2026-01-01T00:00:00Z", tradable_minutes: 372_000, covered_minutes: 372_000, missing_ranges: [] }], reason: null },
    requested: { status: "known", terminal_id: "research_01", profile: "config/pipeline.json", symbol: "GBPJPY", period: "H1", windows: [{ start_utc: "2025-01-01T00:00:00Z", end_exclusive_utc: "2026-01-01T00:00:00Z" }] },
    predeclared: { immutable_robustness_config_pin: true, real_tick_admission_policy: "real-ticks-only", screening_opt_in: false },
  },
};

async function mockApi(page: Page, methods: string[]) {
  // Anchor to the origin: Vite also serves source modules under /src/api/.
  await page.route(new RegExp("^http://[^/]+/api/"), async (route) => {
    methods.push(route.request().method());
    const url = new URL(route.request().url());
    const path = url.pathname;
    if (path === `/api/candidates/${candidateId}/dossier`) return route.fulfill({ json: dossier });
    if (path === `/api/candidates/${candidateId}`) return route.fulfill({ json: candidateDetailResponse({ ...candidate }) });
    if (path === `/api/candidates/${candidateId}/monte-carlo-visualization`) return route.fulfill({ json: { status: "legacy_absent", artifact: null, reason: "Not recorded." } });
    if (path === `/api/candidates/${candidateId}/readiness`) return route.fulfill({ json: readiness });
    if (path === "/api/operator-jobs") return route.fulfill({ json: { items: [], next_cursor: null } });
    if (path === "/api/reports") return route.fulfill({ json: [] });
    return route.fulfill({ status: 404, json: {} });
  });
}

for (const width of [320, 390, 768, 1440]) {
  test(`candidate detail contains every table at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const methods: string[] = [];
    await mockApi(page, methods);
    await page.goto(`/candidates/${candidateId}`);
    await expect(page.getByRole("heading", { name: candidateId, level: 2 })).toBeVisible();
    await page.getByRole("button", { name: "Check readiness" }).click();
    await expect(page.getByRole("region", { name: "Terminal processes" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);

    // Every table sits in a named wrapper that the keyboard reaches with Tab.
    const wrappers = await page.locator(".candidate-detail table").evaluateAll((tables) =>
      tables.map((table) => table.closest("[tabindex='0'][aria-label]")?.getAttribute("aria-label") ?? null));
    expect(wrappers.every((label) => label !== null)).toBe(true);
    const expected = new Set(wrappers as string[]);
    const reached = new Set<string>();
    await page.locator("main").focus();
    for (let step = 0; step < 120 && reached.size < expected.size; step++) {
      await page.keyboard.press("Tab");
      const label = await page.evaluate(() => {
        const active = document.activeElement;
        return active?.querySelector("table") ? active.getAttribute("aria-label") : null;
      });
      if (label) reached.add(label);
    }
    expect([...reached].sort()).toEqual([...expected].sort());

    expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
    expect(methods.every((method) => method === "GET")).toBe(true);
    await page.screenshot({ path: test.info().outputPath(`candidate-${width}.png`), fullPage: true });
  });
}

const monteCarloStage = { key: "monte_carlo", status: "passed", label: "Monte Carlo", reason: "Persisted", occurred_at_utc: "2026-08-27T03:00:00Z", source: "persisted_gate_result", metrics: [
  metric("Simulation summary · dd p50", 10, "monte_carlo_results.result_json.dd_p50"),
  metric("Simulation summary · dd p90", 30, "monte_carlo_results.result_json.dd_p90"),
  metric("Observed maximum drawdown", 25, "monte_carlo_results.real_max_drawdown"),
], thresholds: [] };
const fanArtifact = {
  schema_version: 1, step_axis: [0, 1, 2], unit: "account_currency_balance", observed: [1000, 1010, 1005],
  percentiles: { p05: [1000, 980, 970], p10: [1000, 985, 975], p25: [1000, 995, 990], p50: [1000, 1005, 1000], p75: [1000, 1015, 1010], p90: [1000, 1020, 1020], p95: [1000, 1025, 1030] },
  representative_paths: Array.from({ length: 20 }, (_, rank) => ({ rank, simulation_index: rank, values: [1000, 980, 980] })),
  provenance: { seed: 17, config: { dropout_rate: 0.1 }, input_sha256: "a".repeat(64), engine_version: "v1", numpy_version: "2.0" },
};

test("the fan chart legend and its lines resolve to the same themed colors", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const methods: string[] = [];
  await mockApi(page, methods);
  // Registered after mockApi, so these two routes take precedence for the same URLs.
  await page.route(`**/api/candidates/${candidateId}/dossier`, (route) => route.fulfill({ json: { ...dossier, timeline: [...dossier.timeline, monteCarloStage] } }));
  await page.route(`**/api/candidates/${candidateId}/monte-carlo-visualization`, (route) => route.fulfill({ json: { status: "available", artifact: fanArtifact, reason: null } }));
  await page.goto(`/candidates/${candidateId}`);
  const legend = page.locator(".monte-carlo-legend");
  await expect(legend).toBeVisible();
  const colors = await page.evaluate(() => {
    const style = (selector: string) => getComputedStyle(document.querySelector(selector)!);
    return {
      medianLine: style(".monte-carlo-median").stroke, medianSwatch: style(".monte-carlo-legend-median").borderBottomColor,
      observedLine: style(".monte-carlo-observed").stroke, observedSwatch: style(".monte-carlo-legend-observed").borderBottomColor,
      drawdownObserved: style(".monte-carlo-drawdown-observed").stroke, drawdownProjection: style(".monte-carlo-drawdown-projection").stroke,
    };
  });
  expect(colors.medianSwatch).toBe(colors.medianLine);
  expect(colors.observedSwatch).toBe(colors.observedLine);
  expect(colors.drawdownObserved).toBe(colors.observedLine);
  expect(colors.drawdownProjection).toBe(colors.medianLine);
  expect(colors.medianLine).not.toBe(colors.observedLine);
  expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
  expect(methods.every((method) => method === "GET")).toBe(true);
  await page.screenshot({ path: test.info().outputPath("candidate-fan-chart-1440.png"), fullPage: true });
  await page.locator(".monte-carlo-fan-chart").screenshot({ path: test.info().outputPath("fan-chart-figure.png") });
  await page.locator(".monte-carlo-drawdown-scroll").screenshot({ path: test.info().outputPath("drawdown-chart-figure.png") });
});
