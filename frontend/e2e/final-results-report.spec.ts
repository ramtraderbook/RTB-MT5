import { writeFileSync } from "node:fs";
import { AxeBuilder } from "@axe-core/playwright";
import { expect, test, type Locator, type Page, type TestInfo } from "@playwright/test";

const reportPath = "/reports/final-results.html";
const pilotSource = "pilot-20260920-xauusd-h1-turtle-donchian-006";
const expectedTotal = Number.parseInt(process.env.RTB_FINAL_RESULTS_EXPECTED_TOTAL ?? "5", 10);
// Five is the verified isolated-pilot baseline. CI/operators must override it when their registered sources differ.
if (!Number.isSafeInteger(expectedTotal) || expectedTotal < 1) throw new Error("RTB_FINAL_RESULTS_EXPECTED_TOTAL must be a positive integer when supplied.");

type Traffic = { failure?: string; method: string; status?: number; url: string };
type RequestFailure = { error: string; method: string; url: string };
type BrowserEvidence = {
  traffic: Traffic[];
  requestFailures: RequestFailure[];
  pageErrors: string[];
  consoleErrors: string[];
};

function observePage(page: Page, evidence: BrowserEvidence): void {
  page.on("request", (request) => evidence.traffic.push({ method: request.method(), url: request.url() }));
  page.on("requestfailed", (request) => {
    const error = request.failure()?.errorText ?? "unknown transport failure";
    for (let index = evidence.traffic.length - 1; index >= 0; index -= 1) {
      const entry = evidence.traffic[index];
      if (entry.url === request.url() && entry.status === undefined && entry.failure === undefined) {
        entry.failure = error;
        break;
      }
    }
    evidence.requestFailures.push({ error, method: request.method(), url: request.url() });
  });
  page.on("response", (response) => {
    for (let index = evidence.traffic.length - 1; index >= 0; index -= 1) {
      const entry = evidence.traffic[index];
      if (entry.url === response.url() && entry.status === undefined) {
        entry.status = response.status();
        break;
      }
    }
  });
  page.on("pageerror", (error) => evidence.pageErrors.push(error.message));
  page.on("console", (message) => { if (message.type() === "error") evidence.consoleErrors.push(message.text()); });
}

function overflow(page: Page): Promise<{ scrollWidth: number; clientWidth: number }> {
  return page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
  }));
}

async function assertNoOverflow(page: Page): Promise<void> {
  const dimensions = await overflow(page);
  expect(dimensions.scrollWidth).toBeLessThanOrEqual(dimensions.clientWidth);
}

async function expectScreenAlignedMarkers(page: Page, selector: string): Promise<void> {
  const positions = await page.locator(`${selector} .chart-marker`).evaluateAll((nodes) => nodes.map((node) => {
    const marker = node as SVGCircleElement;
    const bounds = marker.getBoundingClientRect();
    return { x: bounds.left + bounds.width / 2, visible: marker.getAttribute("visibility"), width: bounds.width };
  }));
  expect(positions).toHaveLength(2);
  expect(positions.every((point) => point.visible === "visible" && point.width > 0)).toBe(true);
  expect(Math.abs(positions[0].x - positions[1].x)).toBeLessThan(0.5);
}

async function expectTextFragments(locator: Locator, expected: readonly string[]): Promise<void> {
  for (const fragment of expected) await expect(locator).toContainText(fragment);
}

async function attachSummary(testInfo: TestInfo, summary: object): Promise<void> {
  const path = testInfo.outputPath("frc-05-summary.json");
  writeFileSync(path, `${JSON.stringify(summary, null, 2)}\n`);
  await testInfo.attach("frc-05-summary", { path, contentType: "application/json" });
}

async function capture(page: Page, testInfo: TestInfo, name: string): Promise<void> {
  await page.screenshot({ path: testInfo.outputPath(`${name}.png`), fullPage: true });
}

async function axe(page: Page, label: string, results: Record<string, number>): Promise<void> {
  const outcome = await new AxeBuilder({ page }).analyze();
  results[label] = outcome.violations.length;
  expect(outcome.violations).toEqual([]);
}

function sourceQualifiedUrl(candidateId: string): string {
  return `${reportPath}?source=${encodeURIComponent(pilotSource)}&candidate=${encodeURIComponent(candidateId)}`;
}

test("FRC-05: standalone final-results report accepts registered real sources without Vite", async ({ page, browser }, testInfo) => {
  test.setTimeout(90_000);
  const traffic: Traffic[] = [];
  const pageErrors: string[] = [];
  const consoleErrors: string[] = [];
  const requestFailures: RequestFailure[] = [];
  const axeResults: Record<string, number> = {};
  const evidence = { traffic, requestFailures, pageErrors, consoleErrors };
  const baseURL = testInfo.project.use.baseURL;
  if (typeof baseURL !== "string") throw new Error("The isolated API baseURL must be configured.");
  observePage(page, evidence);

  await page.goto(reportPath, { waitUntil: "networkidle" });
  await expect(page.getByRole("heading", { name: "Resultados finales" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.getByLabel("Tema de la página")).toHaveValue("dark");
  await expect(page.locator(".coverage-item.available")).toHaveCount(2);
  await expect(page.locator(".coverage-item")).toContainText(["Base operativa", "Piloto 006"]);
  await expect(page.locator("#status")).toContainText(`${expectedTotal} evaluaciones coincidentes`);
  await expect(page.locator(".card")).toHaveCount(expectedTotal);
  await assertNoOverflow(page);
  await axe(page, "catalogue", axeResults);
  await capture(page, testInfo, "frc-05-catalogue-desktop");
  await page.getByLabel("Tema de la página").selectOption("light");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.reload({ waitUntil: "networkidle" });
  await expect(page.getByLabel("Tema de la página")).toHaveValue("light");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await axe(page, "catalogue-light", axeResults);
  await page.getByLabel("Tema de la página").selectOption("dark");

  const pilotCard = page.locator(`.card:has(a[href*="source=${pilotSource}"])`);
  await expect(pilotCard).toBeVisible();
  await expect(pilotCard).toContainText(/Turtle|Donchian/i);
  const pilotHref = await pilotCard.getByRole("link", { name: /Ver informe/ }).getAttribute("href");
  expect(pilotHref).toContain(`source=${encodeURIComponent(pilotSource)}`);
  const pilotCandidate = new URL(pilotHref!, "http://local").searchParams.get("candidate");
  expect(pilotCandidate).toBeTruthy();

  await page.locator("#filters input[name='search']").fill("Turtle");
  await page.getByRole("button", { name: "Aplicar filtros" }).click();
  await expect(page.locator(".card")).toHaveCount(1);
  await expect(page).toHaveURL(/search=Turtle/);
  const filteredPilotHref = await pilotCard.getByRole("link", { name: /Ver informe/ }).getAttribute("href");
  expect(filteredPilotHref).toContain(`source=${encodeURIComponent(pilotSource)}`);
  expect(filteredPilotHref).toContain("search=Turtle");

  const detailResponse = page.waitForResponse((response) => response.url().includes(`/final-results-report/sources/${pilotSource}/`) && response.status() === 200);
  const strategyTitle = pilotCard.locator("h3").getByRole("link", { name: /Turtle|Donchian/i });
  await expect(strategyTitle).toHaveAttribute("href", filteredPilotHref!);
  await strategyTitle.focus();
  await page.keyboard.press("Enter");
  const pilotPayload = await (await detailResponse).json() as {
    verdict?: string;
    recorded_summary?: { completion?: string; recorded_at_utc?: string };
    selected_model4_is?: {
      model?: string;
      authentication?: { status?: string };
      curve_authentication?: { status?: string };
      metrics?: { total_net_profit?: number; total_trades?: number };
      balance?: { samples: unknown[] };
      receipt_context?: { available?: boolean; model?: string; report_sha256?: string };
    };
    final_oos?: { authentication?: { status?: string }; balance?: { samples: {time_utc: string; balance: number; drawdown: number}[] }; receipt_context?: { available?: boolean; model?: string; requested_parameters?: Record<string, number>; effective_parameters?: Record<string, number> } };
  };
  await expect(page.getByRole("heading", { name: /Turtle|Donchian/i })).toBeVisible();
  await expect(page.locator(".breadcrumb")).toContainText("Piloto 006");
  await expect(page.locator(".detail-head")).toContainText("XAUUSD · H1");
  expect(pilotPayload.verdict).toBe("approved");
  await expect(page.locator(".badge.approved")).toBeVisible();
  expect(pilotPayload.recorded_summary?.completion).toBeTruthy();
  await expect(page.locator(".recorded-summary")).toBeHidden();
  const recordedDisclosure = page.locator("#evidencia details").filter({ has: page.locator(".recorded-summary") });
  await recordedDisclosure.locator("summary").click();
  const recordedSummary = await page.locator(".recorded-summary").innerText();
  expect(recordedSummary).toContain("Completa");
  expect(recordedSummary).toContain("867,32 USD");
  expect(recordedSummary).toContain("3,73");
  expect(recordedSummary).toContain("179,9 USD");
  expect(recordedSummary).toContain("1,72 %");
  expect(recordedSummary).toContain("18");
  await recordedDisclosure.locator("summary").click();
  await expect(page.locator(".recorded-summary")).toBeHidden();
  await expect(page.locator(".selector")).toContainText("IS revalidado M4 autenticado");
  await page.getByRole("button", { name: /OOS final/ }).click();
  await expectTextFragments(page.locator("#runview"), ["867,32 USD", "3,73", "1,72 %", "18"]);
  await expectTextFragments(page.locator("#ejecuciones"), ["673,69 USD", "190", "859,67 USD", "189"]);
  await expectTextFragments(page.locator("#como-opera"), ["Cuándo entra", "Cuándo sale", "Cómo controla el riesgo", "Configuración seleccionada", "compra a Ask", "No vuelve a entrar en esa misma vela."]);
  await expectTextFragments(page.locator("#recorrido"), ["Optimización", "Sensibilidad", "Walk-forward", "Monte Carlo"]);
  await expect(page.locator(".phase-card")).toHaveCount(3);
  await expect(page.locator(".phase-card[data-phase='exploratory-is'], .phase-card[data-phase='selected-is'], .phase-card[data-phase='final-oos']")).toHaveCount(3);
  const finalAuthenticated = pilotPayload.final_oos?.authentication?.status === "authenticated"
    && pilotPayload.final_oos?.receipt_context?.available === true
    && pilotPayload.final_oos?.receipt_context?.model === "M4";
  expect(finalAuthenticated).toBe(true);
  await expect(page.locator("#runview")).toContainText("M4 autenticado");
  expect(pilotPayload.selected_model4_is).toMatchObject({
    model: "M4",
    authentication: { status: "authenticated" },
    curve_authentication: { status: "authenticated" },
    metrics: { total_net_profit: 673.69, total_trades: 190 },
    receipt_context: {
      available: true,
      model: "M4",
      report_sha256: "876443ba5b7d521ea8296a489be02f9cc355abe758ca4ee57953f138155a672e",
    },
  });
  expect(pilotPayload.selected_model4_is?.balance?.samples).toHaveLength(381);
  await expect(page.getByRole("button", { name: "IS revalidado M4 autenticado", exact: true })).toBeVisible();
  await expect(page.locator(".phase-card").filter({ hasText: "IS revalidado M4 autenticado" })).toContainText("Curva vinculada al intento y al informe del recibo autenticado.");
  const executionCoverage = page.locator("#recorrido details.stage-coverage");
  await expect(executionCoverage).not.toHaveAttribute("open");
  await executionCoverage.locator(":scope > summary").click();
  await expect(executionCoverage).toContainText("Verificación de ejecución");
  await expect(executionCoverage.locator(".attempt-chronology li")).toHaveText([
    "Revalidación IS · intento 1Superado · Recibo autenticado",
    "OOS final · intento 1Superado · Recibo autenticado",
  ]);
  await executionCoverage.locator(":scope > summary").click();
  await axe(page, "pilot-detail", axeResults);

  const oosChart = page.locator(".run-chart-host svg[tabindex='0']");
  await oosChart.hover({ position: { x: 300, y: 80 } });
  await expect(page.locator(".run-chart-host .chart-tooltip")).toBeVisible();
  await capture(page, testInfo, "frc-05-pilot-oos-tooltip");
  await oosChart.focus();
  await page.keyboard.press("Home");
  await expectScreenAlignedMarkers(page, ".run-chart-host");
  await expect(page.locator(".run-chart-host .chart-tooltip")).toContainText(pilotPayload.final_oos!.balance!.samples[0].time_utc);
  await expect(page.locator(".run-chart-host .chart-tooltip")).toBeVisible();
  await page.keyboard.press("End");
  await expectScreenAlignedMarkers(page, ".run-chart-host");
  const lastSample = pilotPayload.final_oos!.balance!.samples.at(-1)!;
  await expect(page.locator(".run-chart-host .chart-tooltip")).toHaveAttribute("data-sample-time", lastSample.time_utc);
  await expect(page.locator(".run-chart-host .chart-tooltip")).toContainText(`${new Intl.NumberFormat("es-ES", { maximumFractionDigits: 2 }).format(lastSample.balance)} USD`);
  await page.keyboard.press("Escape");
  await expect(page.locator(".run-chart-host .chart-tooltip")).toBeHidden();

  const parameters = page.locator("#runview details").filter({ has: page.locator("summary:text-is('Parámetros completos de la ejecución')") });
  await parameters.locator("summary").click();
  await expect(parameters.locator("[data-parameter]")).toHaveCount(10);
  for (const [key, value] of Object.entries(pilotPayload.final_oos!.receipt_context!.effective_parameters!)) {
    await expect(parameters.locator(`[data-parameter="${key}"]`)).toHaveCount(2);
    for (const row of await parameters.locator(`[data-parameter="${key}"]`).all()) await expect(row.locator("dd")).toHaveText(String(value));
  }
  await parameters.locator("summary").click();
  await expect(page.locator("#recorrido .bar-track[style]")).toHaveCount(0);
  const widths = await page.locator("#recorrido .evidence-bars").first().locator("rect.positive").evaluateAll((nodes) => nodes.map((node) => node.getBoundingClientRect().width));
  expect(new Set(widths.map((width) => Math.round(width))).size).toBeGreaterThan(1);
  await page.getByRole("button", { name: "IS revalidado M4 autenticado", exact: true }).click();
  await expect(page.locator("#runview")).toContainText("673,69 USD");
  await capture(page, testInfo, "frc-05-selected-is");
  await page.getByRole("button", { name: /Vista del período/ }).click();
  await expect(page.locator(".combined-chart-host .balance-path")).toHaveCount(2);
  await expect(page.locator(".combined-chart-host .reset-marker")).toHaveCount(1);
  await expect(page.locator("#runview")).toContainText("No existe una estadística global de cuenta");
  await axe(page, "combined", axeResults);
  await capture(page, testInfo, "frc-05-combined");

  const candidateRequestCount = () => traffic.filter((item) => item.url.includes(`/final-results-report/sources/${pilotSource}/`)).length;
  const candidateRequestsBeforeAnchor = candidateRequestCount();
  await page.getByRole("link", { name: "Recorrido de evaluación" }).click();
  await expect(page).toHaveURL(/search=Turtle.*#recorrido$/);
  await page.waitForTimeout(150);
  expect(candidateRequestCount()).toBe(candidateRequestsBeforeAnchor);

  await page.goBack({ waitUntil: "networkidle" });
  await expect(page).toHaveURL(/search=Turtle/);
  await expect(page).not.toHaveURL(/#recorrido$/);
  await expect(page.getByRole("heading", { name: /Turtle|Donchian/i })).toBeVisible();
  expect(candidateRequestCount()).toBe(candidateRequestsBeforeAnchor);

  await page.goBack({ waitUntil: "networkidle" });
  await expect(page.getByRole("heading", { name: "Resultados finales" })).toBeVisible();
  await expect(page.locator(".card")).toHaveCount(1);
  await expect(page.locator("#filters input[name='search']")).toHaveValue("Turtle");
  await expect(page).toHaveURL(/search=Turtle/);
  expect(candidateRequestCount()).toBe(candidateRequestsBeforeAnchor);

  const detailResponseAfterForward = page.waitForResponse((response) => response.url().includes(`/final-results-report/sources/${pilotSource}/`) && response.status() === 200);
  await page.goForward({ waitUntil: "networkidle" });
  await detailResponseAfterForward;
  await expect(page).toHaveURL(new RegExp(`search=Turtle.*source=${pilotSource}.*candidate=${pilotCandidate}`));
  await expect(page.getByRole("heading", { name: /Turtle|Donchian/i })).toBeVisible();
  expect(candidateRequestCount()).toBe(candidateRequestsBeforeAnchor + 1);

  await page.goForward({ waitUntil: "networkidle" });
  await expect(page).toHaveURL(/search=Turtle.*#recorrido$/);
  await expect(page.getByRole("heading", { name: /Turtle|Donchian/i })).toBeVisible();
  expect(candidateRequestCount()).toBe(candidateRequestsBeforeAnchor + 1);

  await page.goto(reportPath, { waitUntil: "networkidle" });
  const rejectedCard = page.locator(".card").filter({ hasText: "Base operativa" }).filter({ has: page.locator(".badge.rejected") }).first();
  await expect(rejectedCard).toBeVisible();
  const rejectedHref = await rejectedCard.getByRole("link", { name: /Ver informe/ }).getAttribute("href");
  expect(rejectedHref).toContain("source=operational");
  await page.goto(`${reportPath}${rejectedHref}`, { waitUntil: "networkidle" });
  await expect(page.locator(".badge.rejected")).toBeVisible();
  await expect(page.locator(".recorded-summary")).toContainText("Resultado económico persistido");
  await expect(page.locator("#runview")).toContainText("Modelo no autenticado");
  await expect(page.locator("#runview")).toContainText("Evidencia de ejecución registrada; modelo no autenticado.");
  await expect(page.locator("#runview .chart-pane-title").first()).toContainText("Balance realizado");
  await expect(page.locator("#runview svg")).toHaveCount(2);
  await expect(page.locator("#runview svg.result-chart")).toHaveCount(2);
  await expect(page.locator("#runview svg.drawdown-chart")).toHaveCount(1);
  await expect(page.locator("#runview")).not.toContainText("M4 autenticado");
  await axe(page, "rejected-detail", axeResults);
  await capture(page, testInfo, "frc-05-rejected");
  await page.getByRole("button", { name: "IS histórico documentado", exact: true }).click();
  await expect(page.locator("#runview")).toContainText("Informe histórico vinculado por identidad; no es una revalidación M4 ni un recibo autenticado.");
  await expect(page.locator("#runview")).not.toContainText("M4 autenticado");
  await expect(page.locator("#runview .balance-path")).toHaveCount(1);
  await expect(page.locator("#runview svg.drawdown-chart")).toHaveCount(1);
  await axe(page, "historical-is", axeResults);

  const mobileContext = await browser.newContext({
    baseURL,
    viewport: { width: 390, height: 844 },
    hasTouch: true,
    isMobile: true,
  });
  try {
    const mobilePage = await mobileContext.newPage();
    observePage(mobilePage, evidence);
    await mobilePage.goto(sourceQualifiedUrl(pilotCandidate!), { waitUntil: "networkidle" });
    await assertNoOverflow(mobilePage);
    const mobileChart = mobilePage.locator(".run-chart-host svg[tabindex='0']");
    const urlBeforeTouch = mobilePage.url();
    await mobileChart.tap({ position: { x: 180, y: 80 } });
    expect(mobilePage.url()).toBe(urlBeforeTouch);
    await expect(mobilePage.locator(".run-chart-host .chart-tooltip")).toBeVisible();
    await expectScreenAlignedMarkers(mobilePage, ".run-chart-host");
    await axe(mobilePage, "mobile", axeResults);
    await capture(mobilePage, testInfo, "frc-05-mobile-touch");
  } finally {
    await mobileContext.close();
  }

  await page.goto(sourceQualifiedUrl(pilotCandidate!), { waitUntil: "networkidle" });
  const cdp = await page.context().newCDPSession(page);
  try {
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 720,
      height: 450,
      deviceScaleFactor: 2,
      mobile: false,
      screenWidth: 1440,
      screenHeight: 900,
    });
    await expect.poll(() => page.evaluate(() => ({
      innerWidth: window.innerWidth,
      devicePixelRatio: window.devicePixelRatio,
    }))).toEqual({ innerWidth: 720, devicePixelRatio: 2 });
    await assertNoOverflow(page);
    await capture(page, testInfo, "frc-05-desktop-200pct");
  } finally {
    await cdp.send("Emulation.clearDeviceMetricsOverride");
    await cdp.detach();
  }

  const baseOrigin = new URL(baseURL).origin;
  const foreignRequests = traffic.filter((item) => new URL(item.url).origin !== baseOrigin);
  const nonGetRequests = traffic.filter((item) => item.method !== "GET");
  const ordinaryFailures = traffic.filter((item) => (item.status ?? 0) >= 400 && (item.status ?? 0) < 600);
  const viteAssets = traffic.filter((item) => /(?:@vite|vite\/client|src\/main\.[jt]sx?)/.test(new URL(item.url).pathname));
  await attachSummary(testInfo, {
    expected_total: expectedTotal,
    traffic,
    request_failures: requestFailures,
    page_errors: pageErrors,
    console_errors: consoleErrors,
    axe_violations: axeResults,
    foreign_requests: foreignRequests,
    non_get_requests: nonGetRequests,
    ordinary_failures: ordinaryFailures,
    vite_assets: viteAssets,
  });
  expect(pageErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
  expect(requestFailures).toEqual([]);
  expect(foreignRequests).toEqual([]);
  expect(nonGetRequests).toEqual([]);
  expect(ordinaryFailures).toEqual([]);
  expect(viteAssets).toEqual([]);
});
