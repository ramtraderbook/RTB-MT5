import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type TestInfo } from "@playwright/test";

const origin = "http://127.0.0.1:5183";

type Fixture = { path: string; body?: unknown; html?: string };

function candidate(candidateId = "cand-rejected") {
  return {
    id: 42, campaign_id: 7, candidate_id: candidateId, state: "CANDIDATE_REJECTED",
    params: { fast_period: 12 }, lineage_strategy_id: "strategy-rejected", generation: 1,
    optimization_passes: 1, parameter_count: 1, complexity_score: 1,
    created_at_utc: "2026-01-01T00:00:00Z",
  };
}

const professionalPass = {
  status: "PASS", profile_conformance: "PASS", statistical_sufficiency: "PASS",
  causality: "PASS", true_walk_forward: "PASS", reproducibility: "PASS", blockers: [],
};

const dossier = {
  candidate: candidate(), outcome: "CANDIDATE_REJECTED",
  outcome_reason: "Persisted rejection: final OOS performance did not clear the promotion policy.",
  timeline: [{
    key: "monte_carlo", label: "Monte Carlo", status: "passed", reason: "Persisted robustness evidence passed.",
    occurred_at_utc: "2026-01-02T00:00:00Z", source: "monte_carlo_results", metrics: [], thresholds: [],
  }],
  optimization_attempts: [],
  design: { design_id: "design-rejected", campaign_id: "campaign-results", status: "MINTED", candidate_id: "cand-rejected", failure_stage: null, created_at_utc: "2026-01-01T00:00:00Z", finalized_at_utc: "2026-01-01T01:00:00Z" },
  report_slugs: [], limitations: [], screening: null, funnel_calibration: null,
  professional_summary: professionalPass,
  professional_evidence: {
    integrity: "PASS", next_action: "Professional evidence is persisted; candidate outcome remains a separate fact.",
    oos_status: "FAIL", total_search_cost: 2, summary_lineage_sha256: "a".repeat(64),
    profile: { profile_id: 7, profile_sha256: "b".repeat(64), model: 4, status: "PASS", fields: { terminal_id: { value: "research-01" } } },
    causality: null, true_walk_forward: null, attempts: [],
    staged_search: { integrity: "PASS", selection_total: 2, categories: { decisive_model4: 1 }, validation_counts: { final_oos_model4: 1 }, roots: {}, policy: null, shortlist: null, attempts: [] },
    walk_forward_checkpoints: [],
  },
  optimization_trials: [],
};

const visualization = {
  status: "available",
  reason: null,
  artifact: {
    schema_version: 1, step_axis: [0, 1, 2], unit: "USD", observed: [10000, 10025, 9980],
    percentiles: { p05: [10000, 9950, 9900], p10: [10000, 9975, 9925], p25: [10000, 10000, 9950], p50: [10000, 10020, 10010], p75: [10000, 10040, 10060], p90: [10000, 10060, 10100], p95: [10000, 10080, 10120] },
    representative_paths: Array.from({ length: 20 }, (_, index) => ({ rank: index + 1, simulation_index: index + 11, values: [10000, 10030, 10005] })),
    provenance: { seed: 7, config: { simulations: 100 }, input_sha256: "c".repeat(64), engine_version: "fixture", numpy_version: "fixture" },
  },
};

async function installIsolation(page: Page, fixtures: Fixture[], logs: string[]): Promise<void> {
  const exact = new Map(fixtures.map((fixture) => [`${origin}${fixture.path}`, fixture]));
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() !== "GET") {
      logs.push(`rejected non-GET ${request.method()} ${url.href}`);
      await route.abort();
      return;
    }
    if (url.origin !== origin) {
      logs.push(`blocked external GET ${url.href}`);
      await route.abort();
      return;
    }
    const fixture = exact.get(url.href);
    if (fixture) {
      logs.push(`fulfilled fixture GET ${url.href}`);
      await route.fulfill(fixture.html === undefined
        ? { status: 200, contentType: "application/json", body: JSON.stringify(fixture.body) }
        : { status: 200, contentType: "text/html; charset=utf-8", body: fixture.html });
      return;
    }
    if (url.pathname.startsWith("/api/")) {
      logs.push(`blocked unmatched API GET ${url.href}`);
      await route.abort();
      return;
    }
    await route.continue();
  });
}

async function screenshotEvidence(page: Page, testInfo: TestInfo, suffix: string): Promise<void> {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.screenshot({ path: testInfo.outputPath(`${suffix}-desktop-1440x900.png`), fullPage: true });
  await page.setViewportSize({ width: 360, height: 800 });
  await page.screenshot({ path: testInfo.outputPath(`${suffix}-narrow-360x800.png`), fullPage: true });
  await page.setViewportSize({ width: 1440, height: 900 });
  const initialScale = await page.evaluate(() => window.visualViewport?.scale);
  if (typeof initialScale !== "number") return;
  const cdp = await page.context().newCDPSession(page);
  try {
    await cdp.send("Emulation.setPageScaleFactor", { pageScaleFactor: 2 });
    await expect.poll(() => page.evaluate(() => window.visualViewport?.scale)).toBe(2);
    await page.screenshot({ path: testInfo.outputPath(`${suffix}-desktop-200pct-chromium.png`), fullPage: true });
  } finally {
    await cdp.send("Emulation.setPageScaleFactor", { pageScaleFactor: 1 });
    await cdp.detach();
  }
}

function generatedReportFixture(): string {
  const tokens = readFileSync(resolve(process.cwd(), "report/shared/tokens.css"), "utf8");
  const css = readFileSync(resolve(process.cwd(), "report/shared/base.css"), "utf8");
  const format = readFileSync(resolve(process.cwd(), "report/shared/format.js"), "utf8");
  const charts = readFileSync(resolve(process.cwd(), "report/shared/charts.js"), "utf8");
  return `<!doctype html><html lang="es"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'"><title>Informe generado sintético</title><style>${tokens}\n${css}\n.scroll { min-width: 0; } #wide-values { min-width: 1200px; }</style></head><body><main class="wrap"><header class="masthead"><span class="eyebrow">Fixture sintético · sin red</span><h1>20260913-eurusd-h1-a-very-long-synthetic-candidate-identifier-for-horizontal-scroll-proof-001</h1><button id="theme-toggle" type="button">Alternar tema oscuro</button></header><section class="panel"><h2>Evidencia primaria — Δ</h2><figure><figcaption>Valores simples</figcaption><div id="simple" class="chart"></div></figure><figure><figcaption>Valores de serie</figcaption><div id="series" class="chart"></div></figure><figure><figcaption>Valores de matriz</figcaption><div id="matrix" class="chart"></div></figure><figure><figcaption>Valores de dispersión</figcaption><div id="scatter" class="chart"></div></figure><figure><figcaption>Valores de degradación</figcaption><div id="degradation" class="chart"></div></figure><figure><figcaption>Serie extensa</figcaption><div id="large" class="chart"></div></figure></section><section class="panel"><h2>Wide persisted values</h2><div class="scroll" tabindex="0" aria-label="Valores amplios del fixture"><table id="wide-values"><thead><tr><th class="l">Identifier</th><th>Observado</th></tr></thead><tbody><tr><td class="l">20260913-eurusd-h1-a-very-long-synthetic-candidate-identifier-for-horizontal-scroll-proof-001</td><td>+12.00</td></tr></tbody></table></div></section></main><script>${format}</script><script>${charts}</script><script>RTBFormat.applyCopy({months_short:["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"],chart_empty_bucket:"Sin medición",range_join:"to",trade_one:"trade",trade_many:"trades",trade_abbrev:"trades",won_abbrev:"won"});var t0=Date.UTC(2025,0,1),t1=Date.UTC(2025,1,1);RTBCharts.barChart("simple",[{k:"Observado",v:12},{k:"Ausente",v:0,empty:true}],{name:"Valores simples",fmt:function(v){return RTBFormat.sgn(v);}});RTBCharts.timeSeries("series",[{t:t0,v:10},{t:t1,v:15}],{name:"Valores de serie",describe:function(p){return RTBFormat.isoDate(p.t)+" "+RTBFormat.sgn(p.v);}});RTBCharts.surfaceMatrix("matrix",{rowLabels:["Fast"],colLabels:["Slow","Ausente"],rowAxis:"Fast",colAxis:"Slow",cells:[{row:0,col:0,value:12,label:"Fast · Slow",detail:"+12.00",measured:true,discarded:false},{row:0,col:1,value:0,label:"Fast · Ausente",detail:"",measured:false,discarded:false}]},{name:"Valores de matriz",digits:2});RTBCharts.pointScatter("scatter",[{label:"Punto A",v:12,detail:"+12.00",selected:true},{label:"Punto B",v:-3,detail:"-3.00"}],{name:"Valores de dispersión"});RTBCharts.degradationCurve("degradation",[{k:"-1",v:8,detail:"-1: +8.00"},{k:"+1",v:4,detail:"+1: +4.00"}],{name:"Valores de degradación",baseline:10});var large=Array.from({length:20000},function(_,i){return {t:t0+i*86400000,v:i};});RTBCharts.timeSeries("large",large,{name:"Serie extensa",describe:function(p){return "detalle exacto "+p.v;}});document.getElementById("theme-toggle").addEventListener("click",function(){document.documentElement.dataset.theme=document.documentElement.dataset.theme==="dark"?"light":"dark";});</script></body></html>`;
}

test("fixture-only results keep campaign, candidate, professional, job, and OOS facts distinct", async ({ page }, testInfo) => {
  const logs: string[] = [];
  const pageErrors: string[] = [];
  const axeResults: Awaited<ReturnType<AxeBuilder["analyze"]>>[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));

  const encodedCampaignId = "20260913-eurusd-h1-long-encoded-%2F-campaign-001";
  await installIsolation(page, [
    { path: "/api/campaigns", body: [
      { id: 70, campaign_id: encodedCampaignId, spec: {}, limits: {}, train_start_utc: "2024-01-01T00:00:00Z", train_end_utc: "2024-12-31T00:00:00Z", validation_start_utc: "2025-01-01T00:00:00Z", validation_end_utc: "2025-03-31T00:00:00Z", oos_start_utc: "2025-04-01T00:00:00Z", oos_end_utc: "2025-06-30T00:00:00Z", state: "ACTIVE", created_at_utc: "2026-01-01T00:00:00Z", screening_opt_in: false },
      { id: 71, campaign_id: "20260912-eurusd-h1-archived-002", spec: {}, limits: {}, train_start_utc: "2023-01-01T00:00:00Z", train_end_utc: "2023-12-31T00:00:00Z", validation_start_utc: "2024-01-01T00:00:00Z", validation_end_utc: "2024-03-31T00:00:00Z", oos_start_utc: "2024-04-01T00:00:00Z", oos_end_utc: "2024-06-30T00:00:00Z", state: "ARCHIVED", created_at_utc: "2026-01-02T00:00:00Z", screening_opt_in: false },
    ] },
    { path: "/api/research/binding", body: { path: "config/active-research.json", campaign_id: encodedCampaignId, symbol: "EURUSD", period: "H1", from_date: "2024-01-01", to_date: "2024-12-31", min_trades: 30, staging_root: "C:/MT5/Research" } },
  ], logs);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Campaigns" })).toBeVisible();
  await expect(page.getByRole("link", { name: encodedCampaignId })).toHaveAttribute("href", `/campaigns/${encodeURIComponent(encodedCampaignId)}`);
  await expect(page.getByText("bind to", { exact: false })).toContainText(encodedCampaignId);
  await screenshotEvidence(page, testInfo, "campaign-list-default");
  await page.getByLabel("Campaign ID search").focus();
  await page.keyboard.type("%2F-campaign");
  await expect(page.getByText("Showing 1-1 of 1 matching campaigns (2 loaded)")).toBeVisible();
  await screenshotEvidence(page, testInfo, "campaign-list-filtered");
  await page.getByLabel("Campaign ID search").fill("no-match");
  await expect(page.getByText("No campaigns match the current filters.")).toBeVisible();
  await screenshotEvidence(page, testInfo, "campaign-list-no-match");
  await page.getByRole("button", { name: "Clear filters" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText("Showing 1-2 of 2 matching campaigns (2 loaded)")).toBeVisible();

  await installIsolation(page, [
    { path: "/api/campaigns/campaign-results", body: { id: 7, campaign_id: "campaign-results", spec: {}, limits: {}, train_start_utc: "2024-01-01T00:00:00Z", train_end_utc: "2024-12-31T00:00:00Z", validation_start_utc: "2025-01-01T00:00:00Z", validation_end_utc: "2025-03-31T00:00:00Z", oos_start_utc: "2025-04-01T00:00:00Z", oos_end_utc: "2025-06-30T00:00:00Z", state: "ACTIVE", created_at_utc: "2026-01-01T00:00:00Z", screening_opt_in: false } },
    { path: "/api/campaigns/campaign-results/comparison", body: { campaign_id: "campaign-results", rows: [
      { design_id: "design-rejected", candidate_id: "cand-rejected", outcome: "CANDIDATE_REJECTED", reason: dossier.outcome_reason, metrics: [], report_slugs: ["pipeline-report", "exploratory-report"] },
      { design_id: "design-approved", candidate_id: "cand-approved", outcome: "APPROVED_FOR_DEMO", reason: "Persisted approval.", metrics: [], report_slugs: ["missing-report"] },
    ] } },
    { path: "/api/reports", body: [
      { slug: "pipeline-report", name: "oos.html", stage: "oos", stage_base: "oos", variant: null, title: "Pipeline OOS report", phase: "candidate", kind: "pipeline", generated_at: null, size_bytes: 1, url: "/reports/cand-rejected/oos.html", profit_factor: null, return_to_max_drawdown: null, max_drawdown_percent: null, max_stagnation_days: null, trade_count: null, search_cost: null },
      { slug: "exploratory-report", name: "diagnostic.html", stage: "diagnostic", stage_base: "diagnostic", variant: null, title: "Exploratory diagnostic report", phase: "candidate", kind: "exploratory", generated_at: null, size_bytes: 1, url: "/reports/cand-rejected/diagnostic.html", profit_factor: null, return_to_max_drawdown: null, max_drawdown_percent: null, max_stagnation_days: null, trade_count: null, search_cost: null },
    ] },
  ], logs);
  await page.goto("/campaigns/campaign-results");
  const mutationProof = await page.evaluate(() => fetch("/api/mutation-proof", { method: "POST" }).then(() => "fulfilled").catch(() => "blocked"));
  expect(mutationProof).toBe("blocked");
  expect(logs).toContain(`rejected non-GET POST ${origin}/api/mutation-proof`);
  await expect(page.getByRole("heading", { name: "campaign-results" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Campaign comparison" })).toBeVisible();
  await page.getByLabel("Outcome").selectOption("CANDIDATE_REJECTED");
  await expect(page.getByText("Showing 1 of 1 matching rows (2 persisted).")).toBeVisible();
  await expect(page.getByText("Persisted rejection: final OOS performance did not clear the promotion policy.")).toBeVisible();
  await expect(page.getByRole("link", { name: /Pipeline OOS report/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Exploratory diagnostic report/ })).toBeVisible();
  await page.getByLabel("Candidate or design ID").fill("no-match");
  await expect(page.getByText("No persisted rows match these filters.")).toBeVisible();
  await page.getByRole("button", { name: "Reset filters" }).click();
  await expect(page.getByText("Showing 1-2 of 2 persisted rows.")).toBeVisible();
  await expect(page.getByText("No matching reports.")).toBeVisible();
  axeResults.push(await new AxeBuilder({ page }).analyze());
  await screenshotEvidence(page, testInfo, "campaign-comparison-mixed-report-states");

  await installIsolation(page, [
    { path: "/api/candidates/cand-rejected/dossier", body: dossier },
    { path: "/api/candidates/cand-rejected", body: { ...candidate(), oos_result: null, walk_forward_result: null, sensitivity_result: null, monte_carlo_result: null, optimization_result: null, tick_divergences: [] } },
    { path: "/api/candidates/cand-rejected/monte-carlo-visualization", body: visualization },
    { path: "/api/reports", body: [] },
    { path: "/api/operator-jobs?limit=50&candidate=cand-rejected&state=running", body: { items: [], next_cursor: null, summary: null } },
    { path: "/api/operator-jobs?limit=50&candidate=cand-rejected&state=queued", body: { items: [], next_cursor: null, summary: null } },
  ], logs);
  await page.goto("/candidates/cand-rejected");
  await expect(page.locator(".dossier-outcome p").filter({ hasText: "Outcome:" })).toContainText("CANDIDATE REJECTED");
  await expect(page.locator(".dossier-outcome p").filter({ hasText: "Reason:" })).toContainText("Persisted rejection: final OOS performance did not clear the promotion policy.");
  await expect(page.locator(".decision-summary p").filter({ hasText: "Professional evidence:" })).toContainText("PASS");
  await expect(page.getByText("OOS", { exact: true })).toHaveCount(1);
  await expect(page.getByText("FAIL", { exact: true }).first()).toBeVisible();
  await expect(page.locator(".monte-carlo-legend")).toContainText("p05–p95 (outlined band)");
  await expect(page.getByRole("table", { name: "Monte Carlo values by balance step" })).toContainText("9980");
  await page.getByRole("checkbox", { name: /Show 20 persisted representative sample paths/ }).focus();
  await page.keyboard.press("Space");
  await expect(page.getByText("Representative paths (thin line)")).toBeVisible();
  await page.locator("details.technical-evidence > summary").focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("details.technical-evidence")).toHaveAttribute("open", "");
  await expect(page.getByRole("heading", { name: "Authenticated attempts" })).toBeVisible();
  await page.setViewportSize({ width: 360, height: 800 });
  const dossierOverflowAfter = await page.evaluate(() => {
    const measure = (element: Element) => {
      const htmlElement = element as HTMLElement;
      const rect = htmlElement.getBoundingClientRect();
      return { selector: htmlElement.className || htmlElement.tagName.toLowerCase(), scrollWidth: htmlElement.scrollWidth, clientWidth: htmlElement.clientWidth, left: rect.left, right: rect.right, tabIndex: htmlElement.tabIndex };
    };
    return {
      document: { scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth },
      candidates: [document.querySelector(".candidate-dossier"), document.querySelector(".monte-carlo-fan-chart"), document.querySelector(".monte-carlo-values-wrap")]
        .filter((element): element is Element => element !== null).map(measure),
    };
  });
  const dossierOverflowAfterPath = testInfo.outputPath("candidate-dossier-overflow-after-360x800.json");
  writeFileSync(dossierOverflowAfterPath, JSON.stringify(dossierOverflowAfter, null, 2));
  await testInfo.attach("candidate-dossier-overflow-after-360x800", { path: dossierOverflowAfterPath, contentType: "application/json" });
  expect(dossierOverflowAfter.document.scrollWidth).toBeLessThanOrEqual(dossierOverflowAfter.document.clientWidth);
  const monteCarloChartScrollRegion = page.getByLabel("Monte Carlo chart scroll region");
  const monteCarloValuesScrollRegion = page.getByLabel("Monte Carlo values scroll region");
  await monteCarloChartScrollRegion.focus();
  await expect(monteCarloChartScrollRegion).toBeFocused();
  await monteCarloValuesScrollRegion.focus();
  await expect(monteCarloValuesScrollRegion).toBeFocused();
  expect(await monteCarloChartScrollRegion.evaluate((element) => element.scrollWidth > element.clientWidth)).toBe(true);
  expect(await monteCarloValuesScrollRegion.evaluate((element) => element.scrollWidth > element.clientWidth)).toBe(true);
  axeResults.push(await new AxeBuilder({ page }).analyze());
  await screenshotEvidence(page, testInfo, "candidate-dossier");

  await installIsolation(page, [
    { path: "/api/operator-jobs?limit=200", body: { items: [{ job_id: "job-failed-3", kind: "drive", state: "failed", execution_outcome: "failed", research_outcome: "unknown", research_stage: null, research_reason: "No OOS result was persisted.", evaluation_identity: null, family_fingerprint: "fixture-family", diagnostic_category: "present", campaign_public_id: "campaign-results", candidate_public_id: "cand-rejected", created_at_utc: "2026-01-03T00:00:00Z", finished_at_utc: "2026-01-03T00:01:00Z", exit_code: 3, phase: "drive", completed_units: null, total_units: null, unit: null, recorded_at_utc: "2026-01-03T00:01:00Z" }], next_cursor: null, summary: { execution_jobs_total: 1, execution_state_counts: { failed: 1 }, execution_outcome_counts: { failed: 1 }, verified_evaluations_total: 0, oos_passed: 0, oos_failed: 0, oos_pass_percent: null, oos_failed_percent: null, unknown_jobs: 1, distinct_candidates: 1, distinct_families: 1, unknown_family_jobs: 0, execution_unit: "operator_job", evaluation_unit: "database_local_oos_evaluation", family_unit: "advisory_structural_family_fingerprint", database_local: true, family_is_economic_independence: false } } },
  ], logs);
  await page.goto("/operator-jobs");
  await expect(page.getByRole("cell", { name: "Failed", exact: true }).first()).toBeVisible();
  await expect(page.getByRole("cell", { name: "Unknown", exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "Not recorded", exact: true })).toHaveCount(3);
  const exitCode = page.getByRole("cell", { name: "3", exact: true });
  await expect(exitCode).toBeVisible();
  await expect(page.getByText("Verified database-local OOS evaluations: 0")).toBeVisible();
  await page.setViewportSize({ width: 360, height: 800 });
  const jobResults = page.getByLabel("Operator job results");
  await jobResults.focus();
  for (let index = 0; index < 50; index += 1) await page.keyboard.press("ArrowRight");
  expect(await jobResults.evaluate((element) => element.scrollLeft >= element.scrollWidth - element.clientWidth - 1)).toBe(true);
  const exitBounds = await exitCode.boundingBox();
  expect(exitBounds).not.toBeNull();
  expect(exitBounds!.x).toBeGreaterThanOrEqual(0);
  expect(exitBounds!.x + exitBounds!.width).toBeLessThanOrEqual(360);
  await page.screenshot({ path: testInfo.outputPath("operator-job-outcome-horizontal-end-360x800.png"), fullPage: true });
  axeResults.push(await new AxeBuilder({ page }).analyze());
  await screenshotEvidence(page, testInfo, "operator-job-outcome");
  const proof = await page.evaluate(() => fetch("/api/unexpected-proof").then(() => "fulfilled").catch(() => "blocked"));
  expect(proof).toBe("blocked");
  expect(logs).toContain(`${"blocked unmatched API GET"} ${origin}/api/unexpected-proof`);

  await installIsolation(page, [{ path: "/synthetic-generated-report.html", html: generatedReportFixture() }], logs);
  await page.goto("/synthetic-generated-report.html");
  await expect(page.getByRole("heading", { name: /very-long-synthetic-candidate-identifier/i })).toBeVisible();
  for (const id of ["simple", "series", "matrix", "scatter", "degradation"]) {
    const summary = page.locator(`#${id} details > summary`);
    await summary.focus();
    await page.keyboard.press("Enter");
    await expect(page.locator(`#${id} details`)).toHaveAttribute("open", "");
  }
  await expect(page.locator("#simple .chart-data")).toContainText("Observado");
  await expect(page.locator("#simple .chart-data")).toContainText("Ausente");
  await expect(page.locator("#matrix .chart-data")).toContainText("Sin medición");
  await expect(page.locator("#scatter .chart-data")).toContainText("Punto A");
  await expect(page.locator("#degradation .chart-data")).toContainText("+1: +4.00");
    const largeDisclosure = page.locator("#large details");
    await largeDisclosure.locator("summary").focus();
    await page.keyboard.press("Enter");
    await expect(largeDisclosure).toHaveAttribute("open", "");
    const largePager = largeDisclosure.locator("input[type='range']");
    await largePager.focus();
    await expect(largePager).toHaveAttribute("aria-valuetext", "1 / 200");
    await page.keyboard.press("ArrowRight");
    await expect(largePager).toHaveAttribute("aria-valuetext", "2 / 200");
    await page.keyboard.press("End");
    await expect(largePager).toHaveAttribute("aria-valuetext", "200 / 200");
    await expect(largeDisclosure.locator("tbody tr")).toHaveCount(100);
    await expect(largeDisclosure).toContainText("detalle exacto 19999");
    await page.screenshot({ path: testInfo.outputPath("synthetic-generated-report-large-final-page.png"), fullPage: true });
  await page.locator("#simple svg rect[fill='transparent']").first().hover();
  await expect(page.locator("#simple .tip.on")).toContainText("Observado");
  const lightGround = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  await page.getByRole("button", { name: "Alternar tema oscuro" }).click();
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe("dark");
  await expect.poll(() => page.evaluate(() => getComputedStyle(document.body).backgroundColor)).not.toBe(lightGround);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.screenshot({ path: testInfo.outputPath("synthetic-generated-report-dark-desktop-1440x900.png"), fullPage: true });
  await page.getByRole("button", { name: "Alternar tema oscuro" }).click();
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe("light");
  await page.setViewportSize({ width: 360, height: 800 });
  expect(await page.locator("[aria-label='Valores amplios del fixture']").evaluate((element) => element.scrollWidth > element.clientWidth)).toBe(true);
  axeResults.push(await new AxeBuilder({ page }).analyze());
  await screenshotEvidence(page, testInfo, "synthetic-generated-report");

  const unexpectedTraffic = logs.filter((entry) => entry.startsWith("blocked") && !entry.endsWith("/api/unexpected-proof"));
  expect(unexpectedTraffic).toEqual([]);
  expect(pageErrors).toEqual([]);
  const routingLogPath = testInfo.outputPath("request-routing-log.json");
  const pageErrorLogPath = testInfo.outputPath("page-error-log.json");
  writeFileSync(routingLogPath, JSON.stringify(logs, null, 2));
  writeFileSync(pageErrorLogPath, JSON.stringify(pageErrors, null, 2));
  await testInfo.attach("request-routing-log", { path: routingLogPath, contentType: "application/json" });
  await testInfo.attach("page-error-log", { path: pageErrorLogPath, contentType: "application/json" });
  expect(axeResults.flatMap((result) => result.violations)).toEqual([]);
});
