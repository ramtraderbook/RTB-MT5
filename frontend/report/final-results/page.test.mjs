import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import { afterEach, describe, expect, it, vi } from "vitest";
import { JSDOM } from "jsdom";
import { renderCatalogueCharts } from "./catalogue.mjs";
import { configureCharts, renderCombinedChart, renderMiniChart, renderRunChart, reportedCalendarDate, reportedCalendarInstant } from "./charts.mjs";
import { applyFakeTokens, createFakeCharts } from "./chart-fake.mjs";
import { formatSpanishNumber, formatEvidenceNumber, formatDisplayNumber } from "./format.mjs";
import { catalogueQuery, facets, mergePage, requestPath, routeFromUrl } from "./helpers.mjs";

const finalResultsDirectory = fileURLToPath(pathToFileURL(`${process.cwd()}/report/final-results/`));

it("excludes the decorative brand mark from the link name", () => {
  const html = readFileSync(`${finalResultsDirectory}/index.html`, "utf8");
  const document = new JSDOM(html).window.document;
  const link = document.querySelector(".brand-home");
  expect(link.querySelector(".brand-mark").getAttribute("aria-hidden")).toBe("true");
  expect(link.getAttribute("aria-label")).toMatch(/^RTB/);
});

const samples = [
  { time_utc: "2024-01-01T00:00:00Z", balance: 100, drawdown: 0 },
  { time_utc: "2024-01-03T00:00:00Z", balance: 120, drawdown: 0 },
  { time_utc: "2024-01-05T00:00:00Z", balance: 110, drawdown: -10 },
];

function withDom(run) {
  const dom = new JSDOM("<main><div id='host'></div></main>", { pretendToBeVisual: true });
  const previous = { document: globalThis.document, window: globalThis.window };
  globalThis.document = dom.window.document;
  globalThis.window = dom.window;
  try { return run(dom.window.document, dom.window); }
  finally { globalThis.document = previous.document; globalThis.window = previous.window; }
}

// The recording fake the page under test receives in place of the vendored library;
// the page-level cases assert on what the page asked of it.
let shellFake = null;
function mockVendor() {
  shellFake = createFakeCharts();
  vi.doMock("./vendor-lightweight-charts.mjs", () => shellFake.api);
  return shellFake;
}

function withFakeDom(run) {
  return withDom((document, window) => {
    const fake = createFakeCharts();
    configureCharts(fake.api);
    applyFakeTokens(document, "dark");
    try { return run(document, window, fake); } finally { configureCharts(null); }
  });
}

function chartRun(label = "OOS final M4") {
  return { label, balance: { available: true, samples } };
}

function capturedApiDto() {
  const path = `${process.cwd()}/../backend/tests/fixtures/historical_metrics/captured-api-dto.json`;
  const artifact = JSON.parse(readFileSync(path, "utf8"));
  expect(artifact.schema_id).toBe("rtb.final-results.captured-api-dto");
  expect(artifact.schema_version).toBe(1);
  expect(artifact.dto_sha256).toMatch(/^[0-9a-f]{64}$/);
  expect(artifact.source_documents.map(({ stage }) => stage)).toEqual(["in-sample", "out-of-sample"]);
  expect(artifact.source_identity.candidate_id).toBe("20260805-xauusd-h4-macd-rsi-c001");
  expect(artifact.dto.candidate_id).toBe(artifact.source_identity.candidate_id);
  return artifact.dto;
}

/* THE MOCK REGISTERED RUN — and "mock" in the name is load-bearing.
 *
 * It is built HERE, it carries only mock identifiers and a mock currency, and its one job is to
 * make the page render the AUTHENTICATED branch of the registered-run disclosure beside the
 * captured historical curve. It is NOT the captured XAUUSD run, NOT a native attempt, NOT a
 * receipt, NOT an operator decision and NOT historical evidence. The label that uses it asserts
 * the captured fixture's own `recorded_only` status and its own count of 75 in the same breath,
 * so the simulation can never be read as authenticating that captured history. */
function mockAuthenticatedRegisteredRun() {
  return {
    available: true,
    kind: "mock_ui_branch_run",
    label: "Ejecución registrada simulada (rama UI)",
    model: "M4",
    stage: "final-oos",
    symbol: "MOCKUI",
    timeframe: "M15",
    authentication: { available: true, status: "authenticated", limitation: null, mock_only: true },
    curve_authentication: { status: "authenticated", mock_only: true },
    attempt: { attempt_id: "mock-attempt-ui-branch-0001" },
    profile: { profile_id: "mock-profile-ui-branch-0001" },
    receipt_context: {
      available: true,
      model: "M4",
      mock_only: true,
      currency: { status: "available", value: "MOCKCUR" },
      observed_clock: { status: "available", value: "utc" },
      effective_window: { from_utc: "2025-01-01", to_utc: "2025-06-30" },
      receipt_reference: { status: "available", value: "mock-receipt-ui-branch-0001" },
    },
    metrics: { total_net_profit: 1000, total_trades: 2, final_balance: 2000, profit_factor: 1.5, max_drawdown: 100 },
    final_balance: 2000,
    capital: { available: true, initial: 1000, at_utc: "2025-01-01T00:00:00Z" },
    balance: { available: true, kind: "realized_balance", samples: [
      { time_utc: "2025-01-01T00:00:00Z", balance: 1000, drawdown: 0 },
      { time_utc: "2025-06-30T00:00:00Z", balance: 2000, drawdown: 0 },
    ] },
  };
}

function mockAuthenticatedArchiveRun() {
  const digest = "a".repeat(64), attempt = "b".repeat(64);
  const run = mockAuthenticatedRegisteredRun();
  run.attempt = { attempt_id: attempt };
  run.receipt_context.report_sha256 = digest;
  run.artifact_provenance = { kind: "receipt_hash_bound_native_archive", sha256: digest };
  run.snapshot = { available: false, identity: null, unavailable_reason: "no_authenticated_attempt_binding_for_this_role" };
  const item = (field, value, unit = "account_currency") => ({ field, identifier: field, value, unit,
    status: value == null ? "unavailable" : "available", source: "native_mt5", basis: "native_report_summary",
    population: "not_applicable", count_basis: "not_applicable", reason: value == null ? "No documentado en el archivo" : null });
  run.archive_detail = { available: true, role: "selected_is", source: "receipt_hash_bound_native_archive", attempt_id: attempt,
    report_sha256: digest, summary: { available: true, values: [item("net_profit", 1000), item("gross_profit", 1200),
      item("max_drawdown", 100), item("profit_factor", 1.5, "ratio"), item("native_total_trades", 2, "count"),
      item("max_stagnation_days", null, "days")] }, groups: [] };
  return run;
}

function mockRecordedRun(role, id, net, status = "recorded_only") {
  const run = mockAuthenticatedArchiveRun();
  const summary = structuredClone(run.archive_detail.summary);
  summary.values.find((item) => item.field === "net_profit").value = net;
  delete run.archive_detail;
  delete run.artifact_provenance;
  run.backtest_id = id;
  run.metrics.total_net_profit = net;
  run.authentication = { status };
  run.snapshot = { available: false, identity: null, unavailable_reason: "no_retained_extension_for_the_declared_association" };
  run.recorded_detail = { available: true, source: "persisted_backtest_scalars", role, backtest_id: id, summary, groups: [] };
  return run;
}

describe("final-results routes and chart inspection", () => {
  it("uses captured historical IS and OOS in the summary with qualified labels", async () => {
    const payload = capturedApiDto();
    payload.selected_is = payload.selected_model4_is = { available: false };
    payload.final_oos = { available: false };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, '', `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector('.summary-content')).not.toBeNull());
      expect(document.querySelector('[data-summary-view="is"]').textContent).toContain('IS histórico documentado');
      expect(document.querySelector('.summary-content').textContent).toContain('OOS histórico documentado');
      expect(document.querySelector('.summary-content').textContent).toContain('3.038,87');
      document.querySelector('[data-summary-view="comparativo"]').click();
      const headers = [...document.querySelectorAll('.summary-content thead th')].map(node => node.textContent);
      expect(headers.some(text => text.includes('IS histórico documentado'))).toBe(true);
      expect(headers.some(text => text.includes('OOS histórico documentado'))).toBe(true);
    }, { stage: null });
  });
  it("opens the first Resumen stage and switches its own views", async () => {
    const payload = capturedApiDto();
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector('[data-stage-key="summary"][aria-selected="true"]')).not.toBeNull());
      const tabs = document.querySelectorAll('.stage-rail [role="tab"]');
      expect(tabs[0].dataset.stageKey).toBe("summary");
      expect(document.querySelector('.stage-position').textContent).toContain(`Etapa 1 de ${tabs.length}`);
      expect([...document.querySelectorAll('[data-summary-view]')].map(button => button.dataset.summaryView)).toEqual(['is', 'oos', 'comparativo', 'sensitivity', 'monte_carlo']);
      const selector = document.querySelector('.summary-selector');
      expect(selector.getAttribute('role')).toBe('tablist');
      expect(selector.getAttribute('aria-label')).toBeTruthy();
      const summaryTabs = [...selector.querySelectorAll('[role="tab"]')];
      expect(summaryTabs).toHaveLength(5);
      const checkTab = (tab) => {
        expect(tab.getAttribute('aria-selected')).toBe('true');
        expect(tab.tabIndex).toBe(0);
        expect(tab.hasAttribute('aria-pressed')).toBe(false);
        const panel = document.getElementById(tab.getAttribute('aria-controls'));
        expect(panel.getAttribute('role')).toBe('tabpanel');
        expect(panel.getAttribute('aria-labelledby')).toBe(tab.id);
        expect(panel.hidden).toBe(false);
        for (const other of summaryTabs.filter(item => item !== tab)) {
          expect(other.getAttribute('aria-selected')).toBe('false');
          expect(other.tabIndex).toBe(-1);
          expect(document.getElementById(other.getAttribute('aria-controls')).hidden).toBe(true);
        }
      };
      checkTab(summaryTabs[1]);
      summaryTabs[1].focus();
      for (const [key, index] of [['ArrowLeft', 0], ['ArrowLeft', 4], ['ArrowRight', 0], ['End', 4], ['Home', 0]]) {
        document.activeElement.dispatchEvent(new window.KeyboardEvent('keydown', { key, bubbles: true }));
        expect(document.activeElement).toBe(summaryTabs[index]);
        checkTab(summaryTabs[index]);
      }
      document.querySelector('[data-summary-view="sensitivity"]').click();
      expect(document.querySelector('[data-summary-view="sensitivity"]').getAttribute('aria-selected')).toBe('true');
      expect(document.querySelector('[data-edge-summary="sensitivity"]').hidden).toBe(false);
      document.querySelector('[data-summary-view="monte_carlo"]').click();
      expect(document.querySelector('[data-edge-summary="monte_carlo"]').hidden).toBe(false);
      document.querySelector('[data-summary-view="oos"]').click();
      expect(document.querySelector('[data-summary-view="oos"]').getAttribute('aria-selected')).toBe('true');
      document.querySelector('[data-summary-view="comparativo"]').click();
      expect(document.querySelector('[data-summary-view="comparativo"]').getAttribute('aria-selected')).toBe('true');
      expect(document.querySelector('.summary-content').textContent).toContain('Diferencia (OOS − IS)');
      document.querySelector('[data-stage-key="final_oos_m4"]').click();
      expect(document.querySelector('#stage-result').hidden).toBe(false);
    }, { stage: null });
  });
  it("inserts the equity rail entry and lazily mounts once, disposing on detail replacement", async () => {
    const payload = capturedApiDto();
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      const base = `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`;
      window.history.pushState(null, '', base); window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector('[data-stage-key="summary"][aria-selected="true"]')).not.toBeNull());
      const tabs = [...document.querySelectorAll('.stage-rail [role="tab"]')];
      expect(tabs.map(tab => tab.dataset.stageKey)).toEqual(['summary', 'equity', 'breakdowns', 'trades', ...payload.journey.map(row => row.key), 'como-opera', 'evidencia']);
      expect(tabs[2].textContent).toContain('Análisis de resultados');
      expect(tabs[3].textContent).toContain('Operaciones');
      expect(document.querySelector('.trades-table')).toBeNull();
      tabs[3].click();
      const trades = document.querySelector('.trades-table');
      expect(trades).not.toBeNull();
      tabs[0].click(); tabs[3].click();
      expect(document.querySelectorAll('.trades-table')).toHaveLength(1);
      expect(document.querySelector('.breakdowns')).toBeNull();
      tabs[2].click();
      const breakdowns = document.querySelector('.breakdowns');
      expect(breakdowns).not.toBeNull();
      tabs[0].click(); tabs[2].click();
      expect(document.querySelectorAll('.breakdowns')).toHaveLength(1);
      expect(tabs[1].textContent).toContain('Curva de capital');
      expect(document.querySelector('.equity-chart')).toBeNull();
      tabs[1].click();
      const panel = document.getElementById(tabs[1].getAttribute('aria-controls'));
      expect(panel.hidden).toBe(false);
      expect(panel.querySelector('.equity-chart')).not.toBeNull();
      expect([...panel.querySelectorAll('h2, h3')].filter(h => h.textContent === 'Curva de capital')).toHaveLength(1);
      const chart = shellFake.charts.find(item => panel.contains(item.container));
      expect(chart).toBeTruthy();
      tabs[0].click(); tabs[1].click();
      expect(shellFake.charts.filter(item => panel.contains(item.container))).toHaveLength(1);
      window.history.pushState(null, '', '/reports/final-results.html?source=operational&candidate=other');
      window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(chart.removed).toBe(true));
      expect(breakdowns.isConnected).toBe(false);
      expect(trades.isConnected).toBe(false);
    }, { stage: null });
  });
  it("restores URL stages on popstate and replaces keyboard and selector navigation", async () => {
    const payload = capturedApiDto();
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      const base = `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`;
      window.history.pushState(null, '', base); window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector('[aria-selected="true"]')).not.toBeNull());
      const selected = () => document.querySelector('[role="tab"][aria-selected="true"]');
      const push = vi.spyOn(window.history, 'pushState'), replace = vi.spyOn(window.history, 'replaceState');
      const oos = selected(); oos.click(); expect(push).not.toHaveBeenCalled();
      const other = document.querySelector('[data-stage-key="como-opera"]'); other.click();
      expect(push).toHaveBeenCalledTimes(1); expect(window.location.hash).toBe('#como-opera');
      other.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Home', bubbles: true }));
      expect(replace).toHaveBeenCalled(); expect(push).toHaveBeenCalledTimes(1);
      window.history.replaceState(null, '', base); window.dispatchEvent(new window.PopStateEvent('popstate'));
      expect(selected().dataset.stageKey).toBe('summary');
      window.history.replaceState(null, '', `${base}#como-opera`); window.dispatchEvent(new window.PopStateEvent('popstate'));
      expect(selected().dataset.stageKey).toBe('como-opera');
      window.history.replaceState(null, '', `/reports/final-results.html#${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(selected()?.dataset.stageKey).toBe('summary'));
      document.querySelector('[data-stage-key="como-opera"]').click();
      expect(window.location.search).toContain(`candidate=${payload.candidate_id}`);
      expect(window.location.hash).toBe('#como-opera');
    });
  });

  it("recovers the original detail after a subsequent detail load fails", async () => {
    const payload = capturedApiDto(); let calls = 0;
    await withShell(() => vi.fn((url) => {
      if (String(url).endsWith('/edge-reference')) return Promise.resolve(new Response(JSON.stringify({})));
      if (!String(url).includes('/final-results-report/sources/')) return Promise.resolve(new Response(JSON.stringify({ items: [], total: 0, groups: [] })));
      calls += 1; return calls === 2 ? Promise.reject(new Error('failed')) : Promise.resolve(new Response(JSON.stringify(payload)));
    }), async (document, window) => {
      const base = `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`;
      window.history.pushState(null, '', base); window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector('[data-stage-key="como-opera"]')).not.toBeNull());
      window.history.pushState(null, '', '/reports/final-results.html?source=operational&candidate=other'); window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector('#detail').textContent).toContain('Resultado final no disponible'));
      window.history.pushState(null, '', base); window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector('[data-stage-key="final_oos_m4"][aria-selected="true"]')).not.toBeNull());
      expect(calls).toBe(3);
    });
  });

  it("keeps results reachable for empty journeys and unknown stage hashes", async () => {
    const payload = capturedApiDto(); payload.journey = [];
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, '', `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}#etapa-x`);
      window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector('[role="tab"][aria-selected="true"]')).not.toBeNull());
      expect(document.querySelector('[role="tab"][aria-selected="true"]').dataset.stageKey).toBe('summary');
      document.querySelector('[data-stage-key="como-opera"]').click();
      document.querySelector('[data-stage-key="final_oos_m4"]').click();
      expect(document.querySelector('#stage-result').hidden).toBe(false);
    });
  });

  it("keeps empty phase selection and combined view synchronized across URL events", async () => {
    const payload = capturedApiDto();
    payload.final_oos = { available: false }; payload.historical_reported_oos = { available: false };
    payload.journey.find((row) => row.key === 'final_oos_m4').evidence = { available: false };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      const base = `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`;
      window.history.pushState(null, '', base); window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector('[data-view="oos"]')).not.toBeNull());
      expect(document.querySelector('[data-view="oos"]').textContent).toContain('OOS final · Sin registro disponible');
      expect(document.querySelector('[data-view="oos"]').disabled).toBe(true);
      expect(document.querySelector('[data-view][aria-pressed="true"]')).toBeNull();
      const push = vi.spyOn(window.history, 'pushState'), replace = vi.spyOn(window.history, 'replaceState');
      document.querySelector('[data-view="is"]').click();
      expect(replace).toHaveBeenCalled(); expect(push).not.toHaveBeenCalled();
      document.querySelector('[data-view="combined"]').click();
      const hash = window.location.hash;
      window.dispatchEvent(new window.PopStateEvent('popstate')); window.dispatchEvent(new window.HashChangeEvent('hashchange'));
      expect(window.location.hash).toBe(hash);
      expect(document.querySelector('[data-view="combined"]').getAttribute('aria-pressed')).toBe('true');
      window.history.replaceState(null, '', `${base}#etapa-final_oos_m4`);
      window.dispatchEvent(new window.HashChangeEvent('hashchange'));
      expect(document.querySelector('[data-stage-key="final_oos_m4"]').getAttribute('aria-selected')).toBe('true');
      expect(document.querySelector('[data-view][aria-pressed="true"]')).toBeNull();
      window.dispatchEvent(new window.PopStateEvent('popstate'));
      expect(document.querySelector('[data-view][aria-pressed="true"]')).toBeNull();
    });
  });

  it("shows absent journey caveats and original disclosure in their stage panels", async () => {
    const payload = capturedApiDto();
    payload.journey = [
      { key: 'true_walk_forward', kind: 'attempts', label: 'Walk-forward', available: false },
      { key: 'sensitivity', kind: 'robustness', label: 'Sensibilidad', available: false, absence_context: 'stopped_after_oos_rejection' },
      { key: 'professional_attempts', kind: 'attempts', label: 'Verificación', attempts: [] },
    ];
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, '', `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector('[data-stage-key="true_walk_forward"]')).not.toBeNull());
      for (const [key, text] of [['true_walk_forward', 'No hay un registro vinculado de reoptimización por ventana'], ['sensitivity', 'no se interpreta como una prueba ejecutada y fallida'], ['professional_attempts', 'No hay un registro de recibos de ejecución']]) {
        document.querySelector(`[data-stage-key="${key}"]`).click();
        const panel = document.querySelector(`#stage-panel-${key}`);
        expect(panel.textContent).toContain(text);
        expect(panel.querySelector('details summary').textContent).toContain('Registro técnico original');
      }
    });
  });

  it("labels a tablist containing only stage tabs", async () => {
    const payload = capturedApiDto();
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, '', `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`); window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector('[role="tablist"]')).not.toBeNull());
      const list = document.querySelector('[role="tablist"]');
      expect([...list.children].every((child) => child.getAttribute('role') === 'tab')).toBe(true);
      expect(document.getElementById(list.getAttribute('aria-labelledby')).textContent).toBe('Etapas registradas');
      expect(list.contains(document.querySelector('.stage-position'))).toBe(false);
    });
  });

  it("renders historical and registered stat rows safely with hostile currency", async () => {
    const payload = capturedApiDto();
    payload.final_oos = mockAuthenticatedRegisteredRun();
    payload.final_oos.currency = { status: 'available', value: '<b>x</b>' };
    payload.historical_reported_oos.currency = { status: 'available', value: '<b>x</b>' };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, '', `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`); window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector('#historical-oos-panel')).not.toBeNull());
      const card = document.querySelector('#historical-oos-panel');
      expect(card.querySelector('.chart-stats .primary strong').textContent).toContain('<b>x</b>');
      expect(card.querySelector('.chart-stats').compareDocumentPosition(card.querySelector('.historical-run-chart-host')) & window.Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      expect(card.querySelector('aside.chart-reading')).toBeNull();
      expect(document.querySelector('#runview .run-chart-host').parentElement.querySelector('.chart-stats strong').textContent).toContain('<b>x</b>');
      expect(document.querySelector('#runview b')).toBeNull();
      expect(card.textContent).toContain('Divisa: <b>x</b>');
    });
  });

  it('exposes accessible rail arrows only when scrolling is possible', async () => {
    const payload = capturedApiDto();
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, '', `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector('.stage-rail')).not.toBeNull());
      const rail = document.querySelector('.stage-rail');
      const container = rail.parentElement;
      const next = container.querySelector('[data-rail-next]');
      const previous = container.querySelector('[data-rail-previous]');
      expect(next?.getAttribute('aria-label')).toBe('Desplazar etapas a la derecha');
      expect(previous?.getAttribute('aria-label')).toBe('Desplazar etapas a la izquierda');
      Object.defineProperties(rail, { scrollWidth: { configurable: true, value: 800 }, clientWidth: { configurable: true, value: 400 } });
      rail.dispatchEvent(new window.Event('scroll'));
      expect(container.dataset.railOverflow).toBe('true');
      expect(next.disabled).toBe(false);
      expect(previous.disabled).toBe(true);
      Object.defineProperty(rail, 'scrollLeft', { configurable: true, value: 400 });
      rail.dispatchEvent(new window.Event('scroll'));
      expect(next.disabled).toBe(true);
      expect(previous.disabled).toBe(false);
    });
  });
  it("offsets narrow stage scrolling by the sticky rail without affecting desktop", async () => {
    const payload = capturedApiDto();
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      let narrow = true; window.matchMedia = vi.fn(() => ({ matches: narrow }));
      window.HTMLElement.prototype.scrollIntoView = vi.fn();
      window.history.pushState(null, '', `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`); window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector('.stage-main')).not.toBeNull());
      const rail = document.querySelector('.stage-rail-container'), main = document.querySelector('.stage-main');
      rail.getBoundingClientRect = () => ({ height: 96, bottom: 96 });
      main.getBoundingClientRect = () => ({ top: 50 });
      document.querySelector('[data-stage-key="como-opera"]').click();
      expect(main.style.scrollMarginTop).toBe('96px'); expect(main.scrollIntoView).toHaveBeenCalled();
      narrow = false; main.style.scrollMarginTop = ''; main.scrollIntoView.mockClear();
      document.querySelector('[data-stage-key="evidencia"]').click();
      expect(main.style.scrollMarginTop).toBe(''); expect(main.scrollIntoView).not.toHaveBeenCalled();
    });
  });

  it('abbreviates catalogue headings while retaining their accessible names', async () => {
    const catalogue = { ...EMPTY_CATALOGUE, total: 1, items: [{ candidate_id: 'sample', strategy_id: 'Example', symbol: 'XAUUSD', timeframe: 'H1', metrics: {} }] };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(catalogue)))), async (document) => {
      await vi.waitFor(() => expect(document.querySelector('.card')).not.toBeNull());
      document.querySelector('[data-catalogue-view="table"]').click();
      const dd = document.querySelector('[data-catalogue-sort="dd"]');
      expect(dd.textContent).toBe('DD monetario (%)');
      expect(dd.getAttribute('aria-label')).toBe('DD del evento de DD monetario máximo (%)');
      const ratio = document.querySelector('[data-catalogue-sort="ratio"]');
      expect(ratio.textContent).toBe('Beneficio / DD');
      expect(ratio.getAttribute('aria-label')).toBe('Beneficio / DD monetario máx.');
    });
  });
  it('groups the sample-advisory trade count without changing fractional estimates', async () => {
    const payload = capturedApiDto();
    payload.oos_sample_advisory = { status: 'likely_inconclusive', expected_oos_trades: 15.5, trades_needed: 1173 };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, '', `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector('.sample-advisory')).not.toBeNull());
      expect(document.querySelector('.sample-advisory summary').textContent).toContain('15,5 / 1.173');
    });
  });
  it("renders the recorded positive-inconclusive outcome and reason", async () => {
    const payload = capturedApiDto();
    payload.verdict = "positive_inconclusive";
    payload.oos_outcome = { positive_inconclusive: true, reason_es: "Motivo exacto del OOS" };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector(".detail-head .badge")?.textContent).toBe("Positivo no concluyente"));
      expect(document.querySelector(".detail-head .badge").classList.contains("verdict-positive_inconclusive")).toBe(true);
      expect(document.querySelector(".verdict-reason").textContent).toContain("Motivo exacto del OOS");
      expect(document.querySelector("#detail > .notice:not(.quality-warning)")).toBeNull();
      const badge = document.querySelector(".detail-head .badge");
      const caption = document.querySelector(".verdict-caption");
      expect(caption.textContent).toBe("Evaluación para demo · no es recomendación de inversión");
      expect(document.querySelector('.detail-head').textContent.match(/recomendación de inversión/g)).toHaveLength(1);
      expect(badge.getAttribute("aria-describedby")).toBe("verdict-description");
      expect(document.getElementById("verdict-description").textContent).toBe("Veredicto de la evaluación completa para demo · lectura de evidencia registrada.");
    });
  });

  it("summarizes every journey stage without inventing an OOS failure", async () => {
    const payload = capturedApiDto();
    payload.verdict = "rejected";
    payload.journey = [
      { key: "optimization", kind: "optimization", label: "Optimización", available: true, passes: [{ passed: true }, { passed: false }] },
      { key: "sensitivity", kind: "robustness", label: "Sensibilidad", available: true, passed: false },
      { key: "classic_walk_forward", kind: "robustness", label: "Walk-forward clásico", available: true, passed: null },
      { key: "monte_carlo", kind: "robustness", label: "Monte Carlo", available: true, passed: "PASS" },
      { key: "true_walk_forward", kind: "attempts", label: "Walk-forward verdadero", available: false, passed: null, absence_context: "stopped_after_oos_rejection" },
      { key: "final_oos_m4", kind: "run", label: "OOS final", evidence: { available: false } },
    ];
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelectorAll('.recorded-stages [role="tab"]')).toHaveLength(13));
      const items = [...document.querySelectorAll('.recorded-stages [role="tab"]')].slice(4, 10);
      expect(items.map((item) => item.querySelector("strong").textContent)).toEqual(["Optimización", "Sensibilidad", "Walk-forward clásico", "Monte Carlo", "Walk-forward con reoptimización", "OOS final"]);
      // A non-boolean stored value is not evidence of a pass; an absent stage is never a failure.
      expect(items.map((item) => item.querySelector("small").textContent)).toEqual(["Pasada 1: Criterio superado · Pasada 2: Criterio no superado", "Criterio no superado", "No evaluado", "No evaluado", "No alcanzada", "Sin registro disponible"]);
      expect(items.map((item) => item.dataset.stageKey)).toEqual(payload.journey.map((row) => row.key));
      expect(items.map((item) => item.classList.contains("stage-absent"))).toEqual([false, false, false, false, true, true]);
    });
  });

  it("renders the stage rail with one visible panel and OOS selected by default", async () => {
    const payload = capturedApiDto();
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector(".detail-head .badge")).not.toBeNull());
      const rail = document.querySelector('nav[aria-label="Etapas registradas"]');
      const tabs = [...rail.querySelectorAll('[role="tab"]')];
      expect(tabs).toHaveLength(payload.journey.length + 6);
      expect(tabs.find((tab) => tab.getAttribute("aria-selected") === "true")?.textContent).toContain("OOS final");
      expect(document.querySelectorAll(':is([id^="stage-panel-"], #stage-result)[role="tabpanel"]:not([hidden])')).toHaveLength(1);
      expect(document.querySelector(".section-nav")).toBeNull();
    });
  });

  it("announces the current stage position and brings the selected narrow-screen tab into view", async () => {
    const payload = capturedApiDto();
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.matchMedia = vi.fn(() => ({ matches: true }));
      window.HTMLElement.prototype.scrollIntoView = vi.fn();
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector('.stage-rail [role="tab"]')).not.toBeNull());
      const tabs = [...document.querySelectorAll('.stage-rail [role="tab"]')];
      tabs.at(-1).click();
      expect(document.querySelector('.stage-position').textContent).toBe(`Etapa ${tabs.length} de ${tabs.length} · ${tabs.at(-1).querySelector('strong').textContent}`);
      expect(document.querySelector('.stage-rail').contains(document.querySelector('.stage-position'))).toBe(false);
      expect(tabs.at(-1).scrollIntoView).toHaveBeenCalledWith({ inline: 'center', block: 'nearest' });
    });
  });

  it("switches rail panels with keyboard, empty stages, hashes and phase controls without rendering hidden charts", async () => {
    const payload = capturedApiDto();
    const absent = payload.journey.find((row) => row.kind !== "run" && !row.available && !row.attempts?.length);
    expect(absent).toBeTruthy();
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector(".detail-head .badge")).not.toBeNull());
      const tabs = [...document.querySelectorAll('.stage-rail [role="tab"]')];
      const selected = () => tabs.find((tab) => tab.getAttribute("aria-selected") === "true");
      expect(tabs.length).toBe(payload.journey.length + 6);
      selected().dispatchEvent(new window.KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true }));
      expect(document.activeElement).toBe(selected());
      expect(document.querySelectorAll(':is([id^="stage-panel-"], #stage-result)[role="tabpanel"]:not([hidden])')).toHaveLength(1);
      expect(shellFake.charts.every((chart) => chart.removed || chart.container.closest('#stage-panel-equity') || !chart.container.closest('[hidden]'))).toBe(true);
      selected().dispatchEvent(new window.KeyboardEvent("keydown", { key: "End", bubbles: true }));
      expect(selected().dataset.stageKey).toBe("evidencia");
      selected().dispatchEvent(new window.KeyboardEvent("keydown", { key: "Home", bubbles: true }));
      expect(selected()).toBe(tabs[0]);
      selected().dispatchEvent(new window.KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
      expect(selected()).toBe(tabs[1]);
      selected().dispatchEvent(new window.KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true }));
      expect(selected()).toBe(tabs[0]);
      const absentTab = tabs.find((tab) => tab.dataset.stageKey === absent.key);
      absentTab.click();
      expect(document.getElementById(absentTab.getAttribute("aria-controls")).textContent).toMatch(/Sin registro disponible|No alcanzada/);
      expect(window.location.hash).toBe(`#etapa-${absent.key}`);
      for (const [hash, key] of [["#recorrido", "optimization"], ["#como-opera", "como-opera"], ["#evidencia", "evidencia"], ["#etapa-monte_carlo", "monte_carlo"]]) {
        window.location.hash = hash; window.dispatchEvent(new window.HashChangeEvent("hashchange"));
        expect(selected().dataset.stageKey).toBe(key);
        expect(document.querySelectorAll(':is([id^="stage-panel-"], #stage-result)[role="tabpanel"]:not([hidden])')).toHaveLength(1);
      }
      window.location.hash = "#ejecuciones";
      window.dispatchEvent(new window.HashChangeEvent("hashchange"));
      expect(selected().dataset.stageKey).toBe("exploratory_is_m1");
      window.location.hash = "#resultado";
      window.dispatchEvent(new window.HashChangeEvent("hashchange"));
      expect(selected().textContent).toContain("OOS final");
      document.querySelector('[data-view="is"]').click();
      expect(selected().textContent).toContain("IS revalidado");
      document.querySelector('[data-view="combined"]').click();
      expect(selected().textContent).toContain("IS revalidado");
      expect(shellFake.charts.every((chart) => chart.removed || chart.container.closest('#stage-panel-equity') || !chart.container.closest('[hidden]'))).toBe(true);
    });
  });

  it.each(["currency", "clock", "capital", "comparable"])("uses the retained historical IS consistently in combined view: %s", async (difference) => {
    const payload = capturedApiDto();
    const historical = payload.historical_reported_is;
    payload.selected_is = payload.selected_model4_is = { available: false };
    historical.currency = { status: "available", value: "USD" };
    historical.clock = { status: "available", value: "utc" };
    if (historical.snapshot?.context) historical.snapshot.context.observed_clock = historical.clock;
    historical.capital.initial = 1000;
    payload.final_oos = mockAuthenticatedRegisteredRun();
    payload.final_oos.receipt_context.currency.value = difference === "currency" ? "EUR" : "USD";
    payload.final_oos.clock = { status: "available", value: difference === "clock" ? "broker" : "utc" };
    payload.final_oos.capital.initial = difference === "capital" ? 2000 : 1000;
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#detail h1")).not.toBeNull());
      document.querySelector('[data-view="combined"]').click();
      const view = document.querySelector("#runview");
      expect(view.querySelector(".comparison-card").textContent).toContain("IS histórico documentado");
      expect(view.querySelector(".comparison-card").textContent).not.toContain("Sin ejecución vinculada disponible");
      expect(view.querySelector(".chart-panel h2").textContent).toBe("Balance IS y OOS");
      expect(view.querySelectorAll(".combined-run-chart-host")).toHaveLength(difference === "comparable" ? 0 : 2);
      expect(view.querySelectorAll(".combined-chart-host .chart-frame")).toHaveLength(difference === "comparable" ? 1 : 2);
    });
  });

  it.each(["oos", "is"])("keeps the absent %s rail row aligned with retained historical results", async (phase) => {
    const payload = capturedApiDto();
    const key = phase === "oos" ? "final_oos_m4" : "selected_model4_is";
    const row = payload.journey.find((item) => item.key === key);
    row.evidence = { available: false };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector(`[data-stage-key='${key}']`)).not.toBeNull());
      const tab = document.querySelector(`[data-stage-key='${key}']`);
      tab.click();
      expect(tab.querySelector('small').textContent).toBe('Sin registro disponible');
      expect(tab.getAttribute('aria-selected')).toBe('true');
      expect(document.querySelector(`[data-view='${phase}']`).getAttribute('aria-pressed')).toBe('true');
      expect(document.querySelector('#runview').hidden).toBe(false);
      expect(document.querySelector(`#runview [data-historical-kind='historical_reported_${phase}']`)).not.toBeNull();
      expect(document.querySelector('.stage-empty').hidden).toBe(true);
      expect(window.location.hash).toBe(`#etapa-${key}`);
    });
  });

  it.each(["oos", "is"])("does not offer an absent %s phase without a result", async (phase) => {
    const payload = capturedApiDto();
    const key = phase === 'oos' ? 'final_oos_m4' : 'selected_model4_is';
    payload.journey.find((row) => row.key === key).evidence = { available: false };
    if (phase === 'oos') payload.final_oos = { available: false };
    else { payload.selected_is = { available: false }; payload.selected_model4_is = { available: false }; }
    payload[`historical_reported_${phase}`] = { available: false };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, '', `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector(`[data-stage-key='${key}']`)).not.toBeNull());
      document.querySelector(`[data-stage-key='${key}']`).click();
      expect(document.querySelector('#runview').hidden).toBe(true);
      expect(document.querySelector('#stage-result .stage-empty').textContent).toContain('Sin registro disponible');
      expect(document.querySelector(`[data-view='${phase}']`).disabled).toBe(true);
    });
  });

  it("shows a persisted true walk-forward verdict in the strip without breaking the detail view", async () => {
    for (const [passed, label] of [[true, "Criterio superado"], [false, "Criterio no superado"]]) {
      const payload = capturedApiDto();
      // Backend shape: kind "attempts" with a stored boolean and no attempts array.
      payload.journey = [
        { key: "true_walk_forward", label: "Walk-forward verdadero", kind: "attempts", available: true, passed },
        { key: "professional_attempts", kind: "attempts", label: "Verificación de ejecución", attempts: [] },
      ];
      await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
        window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
        window.dispatchEvent(new window.PopStateEvent("popstate"));
        await vi.waitFor(() => expect(document.querySelector(".detail-head .badge")).not.toBeNull());
        const items = [...document.querySelectorAll('.recorded-stages [role="tab"]')].slice(4, 6);
        expect(items.map((item) => item.querySelector("small").textContent)).toEqual([label, "Sin registro disponible"]);
        expect(items[0].dataset.stageKey).toBe("true_walk_forward");
      });
    }
  });

  it("never reads a passed execution attempt as a passed OOS stage in the strip", async () => {
    const payload = capturedApiDto();
    payload.verdict = "rejected";
    payload.journey = [
      { key: "final_oos_m4", kind: "run", label: "OOS final", evidence: { available: true } },
      { key: "professional_attempts", kind: "attempts", label: "Verificación de ejecución", attempts: [{ stage: "final-oos", verdict: "PASS" }, { stage: "winner-revalidation", verdict: "PASS" }] },
    ];
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelectorAll('.recorded-stages [role="tab"]')).toHaveLength(9));
      const items = [...document.querySelectorAll('.recorded-stages [role="tab"]')].slice(4, 6);
      expect(items.map((item) => item.querySelector("small").textContent)).toEqual(["Ejecución registrada", "2 ejecuciones registradas"]);
      expect(items.map((item) => item.dataset.stageKey)).toEqual(["final_oos_m4", "professional_attempts"]);
      expect(document.querySelector(".recorded-stages").textContent).not.toMatch(/superad/i);
    });
  });

  it("renders the pre-OOS sample advisory when the payload carries it", async () => {
    const payload = capturedApiDto();
    payload.oos_sample_advisory = {
      status: "likely_inconclusive", expected_oos_trades: 95.1, trades_needed: 391,
      caveat: "Estimate from the optimized in-sample window.",
    };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector(".sample-advisory")).not.toBeNull());
      const advisory = document.querySelector(".detail-meta .sample-advisory");
      expect(advisory.tagName).toBe("DETAILS");
      expect(advisory.querySelector("summary").textContent).toContain("Muestra OOS · Probablemente no concluyente · 95,1 / 391 operaciones");
      expect(advisory.querySelector(".sample-advisory-popover").textContent).toContain("Aviso previo de muestra OOS");
      expect(advisory.querySelector(".sample-advisory-explanation").textContent).toBe("Estimate from the optimized in-sample window.");
    });
  });

  it("renders no sample advisory when the payload has none", async () => {
    const payload = capturedApiDto();
    delete payload.oos_sample_advisory;
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector(".detail-head")).not.toBeNull());
      expect(document.querySelector(".sample-advisory")).toBeNull();
    });
  });

  it('formats each recorded IS and OOS money value with grouped two-decimal precision', async () => {
    const payload = capturedApiDto();
    payload.selected_is = mockRecordedRun('selected_is', 22, 1596.43, 'authenticated');
    payload.selected_model4_is = payload.selected_is;
    payload.final_oos = mockRecordedRun('final_oos', 33, 42.4);
    payload.historical_reported_is = { available: false };
    payload.historical_reported_oos = { available: false };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, '', `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent('popstate'));
      await vi.waitFor(() => expect(document.querySelector("[data-view='is']")).not.toBeNull());
      expect(document.querySelector("#runview [data-summary-field='net_profit'] dd span").textContent).toBe('42,40');
      document.querySelector("[data-view='is']").click();
      expect(document.querySelector("#runview [data-summary-field='net_profit'] dd span").textContent).toBe('1.596,43');
    });
  });

  it.each(["approved", "rejected"])("renders all own recorded roles without upgrading provenance for %s", async (verdict) => {
    const payload = capturedApiDto();
    Object.assign(payload, { verdict, exploratory_is: mockRecordedRun("initial_is", 11, 0),
      selected_is: mockRecordedRun("selected_is", 22, 123, "authenticated"),
      final_oos: mockRecordedRun("final_oos", 33, 999),
      historical_reported_is: { available: false }, historical_reported_oos: { available: false } });
    payload.selected_model4_is = payload.selected_is;
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("[data-view='is']")).not.toBeNull());
      expect(document.querySelector("#runview [data-summary-field='net_profit'] dd span").textContent).toBe("999,00");
      document.querySelector("[data-view='is']").click();
      expect(document.querySelector("#runview [data-summary-field='net_profit'] dd span").textContent).toBe("123,00");
      expect(document.querySelector("#runview .scalar-detail-notice").textContent).toContain("Resultados registrados de esta ejecución");
      expect(document.querySelector("#runview .archive-detail-notice")).toBeNull();
      expect(document.querySelector('[data-phase="exploratory-is"] [data-summary-field="net_profit"] dd span').textContent).toBe("0,00");
      expect(payload.exploratory_is.authentication.status).toBe("recorded_only");
      expect(payload.final_oos.authentication.status).toBe("recorded_only");
    });
  });
  it("refuses recorded detail for a foreign role/id, missing run or invalid present snapshot", async () => {
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(capturedApiDto())))), async () => {
      const { ownRunScalarDetail } = await import("./page.js");
      for (const mutate of [r => { r.recorded_detail.role = "final_oos"; }, r => { r.recorded_detail.backtest_id = 99; },
        r => { r.available = false; }, r => { r.snapshot = { available: true, identity: { role: "final_oos" } }; },
        r => { r.snapshot.unavailable_reason = "persisted_snapshot_payload_is_malformed"; }]) {
        const run = mockRecordedRun("selected_is", 22, 123); mutate(run);
        expect(ownRunScalarDetail("selected-is", run)).toBeNull();
      }
      expect(ownRunScalarDetail("selected-is", mockRecordedRun("selected_is", 22, 0))).not.toBeNull();
    });
  });
  it.each(["approved", "rejected"])("renders own archive scalars in existing groups for %s", async (verdict) => {
    const payload = capturedApiDto(), run = mockAuthenticatedArchiveRun();
    Object.assign(payload, { verdict, selected_is: run, selected_model4_is: run,
      historical_reported_is: { available: false }, historical_reported_oos: { available: false } });
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("[data-view='is']")).not.toBeNull());
      document.querySelector("[data-view='is']").click();
      expect(document.querySelector("#runview [data-summary-field='net_profit']").textContent).toContain(formatDisplayNumber(1000, "money"));
      expect([...document.querySelectorAll("#runview [data-summary-group]")].map((el) => el.dataset.summaryGroup)).toEqual(["rentabilidad", "riesgo", "operaciones"]);
      expect(document.querySelector("#runview [data-summary-table-field='native_total_trades']").textContent).toContain("Operaciones según MT5");
      const notice = document.querySelector("#runview .archive-detail-notice");
      expect(notice.textContent).toContain("Resultados del archivo nativo verificado");
      expect(notice.querySelector("details").open).toBe(false);
      expect(notice.querySelector("details").textContent).toContain("no_authenticated_attempt_binding_for_this_role");
      expect(document.querySelector("#runview [data-summary-field='opened_operation_count']").textContent).toContain("No documentado");
    });
  });
  it.each(["approved", "rejected"])("renders all evidenced archive fields without duplicate native counts for %s", async (verdict) => {
    const payload = capturedApiDto(), run = mockAuthenticatedArchiveRun();
    const values = { gross_profit: 60, gross_loss: -10, final_balance: 10042, average_win: 30, average_loss: -10,
      max_drawdown: 250, max_drawdown_percent: 0.25, max_stagnation_days: 12, trade_count: 4, deal_count: 8 };
    const paired = { average_net_win: 28, average_net_loss: -7, largest_win: 38, largest_loss: -12,
      max_win_streak: 1, max_loss_streak: 2, net_win_rate_percent: 50, average_hold_days: 3, median_hold_days: 3 };
    const metric = (field, value) => ({ field, identifier: field, value, status: "available", unit: "count",
      source: "rtb_derived", basis: "reported_deal_rows", population: "closing_deal_rows", count_basis: "closing_deal_rows" });
    run.archive_detail.summary.values.push(...Object.entries(values).map(([field, value]) => metric(field, value)),
      metric("native_total_deals", 8));
    run.archive_detail.groups = [{ key: "extremes", metrics: [
      ...Object.entries(paired).map(([field, value]) => metric(`extremes.${field}`, value)),
      metric("paired_win_count", 2),
    ] }];
    Object.assign(payload, { verdict, selected_is: run, selected_model4_is: run, historical_reported_is: { available: false } });
    const expected = { ...values, ...Object.fromEntries(Object.entries(paired).map(([key, value]) => [`extremes.${key}`, value])), paired_win_count: 2 };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("[data-view='is']")).not.toBeNull());
      const oos = document.querySelector("#runview").innerHTML;
      document.querySelector("[data-view='is']").click();
      const groups = [...document.querySelectorAll("#runview [data-summary-group]")];
      expect(groups.map((group) => group.querySelectorAll("tbody tr").length)).toEqual([9, 5, 6]);
      for (const [field, value] of Object.entries(expected)) {
        const row = document.querySelector(`#runview [data-summary-table-field='${field}']`);
        expect(row, field).not.toBeNull();
        expect(row.querySelector("strong").textContent, field).toContain(formatSpanishNumber(value));
      }
      expect(document.querySelector("#runview [data-summary-table-field='native_total_trades']")).toBeNull();
      expect(document.querySelector("#runview .archive-detail-notice").textContent).toContain("no_authenticated_attempt_binding_for_this_role");
      document.querySelector("[data-view='oos']").click();
      expect(document.querySelector("#runview").innerHTML).toBe(oos);
    });
  });
  it("refuses archive fallback for a different role, hash, attempt or unauthenticated run", async () => {
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(capturedApiDto())))), async () => {
    const { ownRunScalarDetail } = await import("./page.js");
    for (const mutate of [r => { r.archive_detail.role = "final_oos"; }, r => { r.archive_detail.report_sha256 = "c".repeat(64); },
      r => { r.archive_detail.attempt_id = "c".repeat(64); }, r => { r.authentication.status = "recorded_only"; },
      r => { r.snapshot = { available: true, identity: { role: "final_oos" } }; }]) {
      const run = mockAuthenticatedArchiveRun(); mutate(run);
      expect(ownRunScalarDetail("selected-is", run)).toBeNull();
    }
    expect(ownRunScalarDetail("selected-is", mockAuthenticatedArchiveRun())).not.toBeNull();
    expect(ownRunScalarDetail("exploratory-is", mockAuthenticatedArchiveRun())).toBeNull();
    });
  });
  it("renders the actual captured IS and OOS reports through their own DOM cards", async () => {
    const payload = capturedApiDto();
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } }))), async (document, window) => {
      window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=20260805-xauusd-h4-macd-rsi-c001");
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#detail h1")).not.toBeNull());
      expect(document.querySelector("[data-view='oos']").textContent).toContain("OOS final");
      expect(document.querySelector("#runview").textContent).toContain("3.038,87");
      expect(document.querySelector("#runview").textContent).toContain("Divisa no documentada");
      expect(document.querySelector("#runview .historical-run-card")).not.toBeNull();
      expect(document.querySelector("[data-field='deal_count']").textContent).toContain("150");
      expect(document.querySelector("[data-metric='significance.crosses_breakeven']").textContent).toContain("No");
      expect(document.querySelector("[data-metric='significance.measurable']").textContent).toContain("Sí");
      expect(document.querySelectorAll("[data-historical-kind='historical_reported_oos']")).not.toHaveLength(0);
      const oosHistorical = document.querySelector("[data-historical-kind='historical_reported_oos']");
      expect(oosHistorical.querySelectorAll(".historical-breakdown-table").length).toBeGreaterThanOrEqual(5);
      expect(oosHistorical.querySelector(".historical-breakdown-table th[data-breakdown-field='n']")).not.toBeNull();
      expect(oosHistorical.querySelector(".historical-breakdown-table th[data-breakdown-field='net']")).not.toBeNull();
      expect(oosHistorical.querySelector(".historical-breakdown-table").textContent).not.toContain("[object Object]");
      const historicalNotice = document.querySelector(".historical-oos-notice");
      expect(historicalNotice).not.toBeNull();
      expect(historicalNotice.querySelector("a").getAttribute("href")).toBe("#historical-oos-panel");
      expect(document.querySelector("#historical-oos-panel").getAttribute("tabindex")).toBe("-1");
      expect(document.querySelectorAll("#historical-oos-panel .summary-card").length).toBeGreaterThan(0);
      const historicalOperations = document.querySelector("#historical-oos-panel [data-summary-field='opened_operation_count']");
      expect(historicalOperations.querySelector("dt").textContent).toBe("Aperturas con evidencia de ciclo");
      expect(historicalOperations.dataset.summaryField).toBe("opened_operation_count");
      expect(historicalOperations.querySelector("dd span").textContent).toBe("No documentado");
      expect(historicalOperations.querySelector("dd small").textContent).toBe("No documentado: falta evidencia de aperturas de esta ejecución.");
      expect(document.querySelector("#historical-oos-panel [data-summary-table-field='trade_count']").textContent).toContain("75");
      expect(document.querySelector("#historical-oos-panel [data-summary-field='return_to_max_drawdown']").textContent).toContain("4,25 ×");
      expect([...document.querySelectorAll("#historical-oos-panel .summary-table-group")].map((group) => group.querySelector("h3").textContent)).toEqual(["Rentabilidad", "Riesgo", "Operaciones y duración"]);
      const historicalDd = document.querySelector("#historical-oos-panel [data-summary-group='riesgo'] [data-summary-table-field='max_drawdown_percent']");
      expect(historicalDd.textContent).toContain("DD monetario máximo");
      expect(historicalDd.textContent).toContain("6,64 %");
      expect(payload.historical_reported_oos.documented_metrics.summary.values.find((item) => item.field === "max_drawdown_percent").basis).toBe("balance_maximal_money_event");
      expect(document.querySelector("#historical-oos-panel [data-summary-table-field='extremes.average_hold_days']").textContent).toContain("4,05");
      expect(document.querySelector("#historical-oos-panel [data-summary-table-field='extremes.max_loss_streak']").textContent).toContain("8");
      expect(document.querySelector("#historical-oos-panel [data-summary-table-field='significance.win_count']").textContent).toContain("33");
      const focusTarget = document.querySelector("#historical-oos-panel");
      focusTarget.scrollIntoView = vi.fn();
      historicalNotice.querySelector("a").click();
      expect(document.activeElement).toBe(focusTarget);
      expect(focusTarget.scrollIntoView).toHaveBeenCalledWith({ behavior: "smooth", block: "start" });
      document.querySelector("[data-view='is']").click();
      expect(document.querySelector("#runview").textContent).toContain("3.046,61");
      expect(document.querySelector("#runview [data-summary-field='opened_operation_count'] dt").textContent).toBe("Aperturas con evidencia de ciclo");
      expect(document.querySelector("#runview [data-summary-field='opened_operation_count'] dd span").textContent).toBe("No documentado");
      expect(document.querySelector("#runview [data-summary-field='opened_operation_count'] dd small").textContent).toBe("No documentado: falta evidencia de aperturas de esta ejecución.");
      expect(payload.historical_reported_is.balance.samples).toHaveLength(166);
      expect(document.querySelector("#runview .historical-run-card")).toBeNull();
      expect(document.querySelector("#runview .registered-curve-disclosure")).toBeNull();
      expect(document.querySelector("#runview .run-chart-host").closest("details")).toBeNull();
      expect(document.querySelectorAll("#runview .run-chart-host .chart-frame")).toHaveLength(1);
      expect(document.querySelectorAll("#runview .chart-frame")).toHaveLength(1);
      expect(document.querySelector("#runview").textContent).toContain("reloj original conservado");
      expect(document.querySelector("[data-field='deal_count']").textContent).toContain("330");
      expect(document.querySelector("[data-metric='significance.crosses_breakeven']").textContent).toContain("Sí");
      expect(document.querySelector("[data-metric='significance.measurable']").textContent).toContain("Sí");
      expect(document.querySelector("[data-metric='extremes.payoff_ratio'] .snapshot-unit").textContent).toBe("Ratio");
      expect(document.querySelector("[data-metric='significance.trade_count'] .snapshot-metric-meta").textContent).toContain("tramos emparejados");
      expect(document.querySelectorAll("[data-historical-kind='historical_reported_is']")).not.toHaveLength(0);
      const statusLabels = { available: "Disponible", unavailable: "No disponible", inconclusive: "Inconcluso", not_applicable: "No aplica" };
      for (const role of ["historical_reported_is", "historical_reported_oos"]) {
        document.querySelector(`[data-view='${role === "historical_reported_is" ? "is" : "oos"}']`).click();
        const panel = document.querySelector(`.historical-metrics[data-historical-kind='${role}']`);
        expect(panel).not.toBeNull();
        const historicalCard = panel.closest(".historical-run-card");
        const summaryOwner = historicalCard || panel.closest(".result-view");
        const historicalSummary = summaryOwner.querySelector(".primary-summary");
        const historicalChart = summaryOwner.querySelector(".chart-layout, .chart-panel");
        const historicalTables = summaryOwner.querySelector(".summary-tables");
        expect(historicalSummary.compareDocumentPosition(historicalChart) & document.defaultView.Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(historicalChart.compareDocumentPosition(historicalTables) & document.defaultView.Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        const technicalCatalog = panel.querySelector(".technical-catalog");
        expect(technicalCatalog).not.toBeNull();
        expect(technicalCatalog.open).toBe(false);
        technicalCatalog.open = true;
        const documented = payload[role].documented_metrics;
        const summaryFields = [...documented.summary.values, ...documented.summary.timestamps];
        const timestampFields = new Set(documented.summary.timestamps.map((item) => item.field));
        const metrics = documented.groups.flatMap((group) => group.metrics);
        expect(summaryFields.length + metrics.length).toBe(role === "historical_reported_is" ? 109 : 100);
        const displayValue = (item) => item.status !== "available" ? "—" : typeof item.value === "boolean" ? (item.value ? "Sí" : "No") : typeof item.value === "number" ? formatEvidenceNumber(item.value) : item.value == null ? "—" : item.value;
        for (const item of summaryFields) {
          const row = [...panel.querySelectorAll(".snapshot-summary-row")].find((candidate) => candidate.dataset.field === item.field);
          expect(row, `${role} summary field ${item.field}`).not.toBeUndefined();
          expect(row.textContent).toContain(displayValue(item));
          if (!timestampFields.has(item.field) && item.status === "available" && item.basis) expect(row.textContent).toContain(item.basis);
          if (timestampFields.has(item.field) && item.status === "available") expect(row.textContent).toContain(item.value);
          if (item.status !== "available") expect(row.textContent).not.toContain(item.reason);
        }
        for (const metric of metrics) {
          const node = [...panel.querySelectorAll("[data-metric]")].find((candidate) => candidate.dataset.metric === metric.identifier);
          expect(node, `${role} metric ${metric.identifier}`).not.toBeUndefined();
          if (metric.status !== "available") expect(node.textContent).toContain(statusLabels[metric.status]);
          expect(node.textContent).toContain(displayValue(metric));
          if (metric.status === "available" && metric.sample_size != null && metric.sample_basis) expect(node.textContent).toContain(metric.sample_basis);
          if (metric.status !== "available") expect(node.textContent).toContain(metric.reason);
        }
        const costs = documented.groups.find((group) => group.key === "costs");
        if (costs && costs.metrics.length === 0) expect(panel.querySelector("[data-group='costs'], [data-group='costs'] + .snapshot-group-empty").textContent).toContain("No disponible");
        technicalCatalog.open = false;
      }
      document.querySelector("[data-view='oos']").click();
      const roundtripNotice = document.querySelector(".historical-oos-notice [data-focus-target='historical-oos-panel']");
      expect(roundtripNotice).not.toBeNull();
      roundtripNotice.focus();
      const roundtripTarget = document.querySelector("#historical-oos-panel");
      roundtripTarget.scrollIntoView = vi.fn();
      roundtripNotice.click();
      expect(document.activeElement).toBe(roundtripTarget);
      expect(roundtripTarget.scrollIntoView).toHaveBeenCalledWith({ behavior: "smooth", block: "start" });
      expect(document.querySelectorAll(".run-chart-host .chart-frame")).toHaveLength(0);
      expect(document.querySelectorAll("#historical-oos-panel .historical-run-chart-host .chart-frame")).toHaveLength(1);
      expect(document.querySelectorAll("#runview .chart-frame")).toHaveLength(1);
      document.querySelector("[data-view='is']").click();
      expect(document.querySelector("#runview .registered-curve-disclosure")).toBeNull();
      expect(document.querySelectorAll("#runview .run-chart-host .chart-frame")).toHaveLength(1);
      expect(payload.historical_reported_oos.balance.samples).toHaveLength(76);
    });
  });
  it("retains recorded precision, integers and unavailable values in expanded evidence", async () => {
    const payload = structuredClone(capturedApiDto());
    const items = payload.historical_reported_is.documented_metrics.summary.values;
    Object.assign(items[0], { value: 1.234567, status: "available" });
    Object.assign(items[1], { value: 2, status: "available" });
    Object.assign(items[2], { value: null, status: "unavailable" });
    for (const item of items.slice(0, 3)) Object.assign(payload.selected_is.documented_metrics.summary.values.find((entry) => entry.field === item.field), { value: item.value, status: item.status });
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#detail h1")).not.toBeNull());
      document.querySelector("[data-view='is']").click();
      const catalog = document.querySelector(".historical-metrics[data-historical-kind='historical_reported_is'] .technical-catalog");
      catalog.open = true;
      const value = (item) => catalog.querySelector(`[data-field='${item.field}'] .snapshot-summary-value`).textContent;
      expect(value(items[0])).toContain("1,234567");
      expect(value(items[1])).toMatch(/^2(?:\s|$)/);
      expect(value(items[2])).toMatch(/^—/);
    });
  });

  it("reads archived summary scalars without a snapshot but does not admit an invalid snapshot through fallback", async () => {
    const payload = structuredClone(capturedApiDto());
    expect(payload.selected_is.snapshot).toBeFalsy();
    expect(payload.selected_is.documented_metrics.summary.available).toBe(true);
    const legacyNet = payload.selected_is.documented_metrics.summary.values.find((item) => item.field === "net_profit").value;
    const fetchDetail = () => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } })));
    await withShell(fetchDetail, async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#detail h1")).not.toBeNull());
      document.querySelector("[data-view='is']").click();
      expect(document.querySelector("#runview [data-summary-field='net_profit']").textContent).toContain(formatDisplayNumber(legacyNet, "money"));
      expect(document.querySelector("#runview").textContent).toContain("identidad de bytes, no autenticación de ejecución");
    });
    payload.selected_is.snapshot = { available: true, identity: { role: "final_oos", schema_version: 99 }, summary: payload.selected_is.documented_metrics.summary };
    await withShell(fetchDetail, async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#detail h1")).not.toBeNull());
      document.querySelector("[data-view='is']").click();
      expect(document.querySelector("#runview [data-summary-field='net_profit']")).toBeNull();
    });
  });

  it("labels a missing-opening run's first retained balance as derived, not a documented deposit", async () => {
    const payload = structuredClone(capturedApiDto());
    payload.final_oos.capital = { available: true, initial: 120, at_utc: "2024-01-02T00:00:00Z", derived: true };
    payload.final_oos.balance = { available: true, samples: [{ time_utc: "2024-01-02T00:00:00Z", balance: 120, drawdown: 0 }] };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } }))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#detail h1")).not.toBeNull());
      document.querySelector("[data-view='oos']").click();
      const context = document.querySelector("#runview");
      expect(context.querySelector(".chart-legend").textContent).toContain("Primer balance conservado (derivado): 120");
      expect(context.textContent).not.toContain("Capital inicial: 120");
      expect(context.textContent).not.toContain("Capital inicial persistido: 120");
      // The archived report starts at its first retained curve sample, not at a
      // verified opening deposit; its technical summary must not upgrade that fact.
      document.querySelector("[data-view='is']").click();
      expect(document.querySelector("#runview .historical-metrics").textContent).toContain("no autentica el depósito inicial");
      expect(document.querySelector("#runview .historical-metrics").textContent).not.toContain("es el depósito inicial");
      document.querySelector("[data-view='oos']").click();
      document.querySelector("[data-view='combined']").click();
      expect(document.querySelector("#runview .comparison-card:last-child").textContent).toContain("Primer balance conservado");
    });
  });

  it("does not call the captured historical first retained balance timestamp a deposit", async () => {
    const payload = capturedApiDto();
    for (const kind of ["historical_reported_is", "historical_reported_oos"]) {
      expect(payload[kind].capital.source).toBe("first_recorded_curve_sample");
      expect(payload[kind].documented_metrics.summary.timestamps.find((item) => item.field === "balance_series_starts_at")?.status).toBe("available");
    }
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } }))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#detail h1")).not.toBeNull());
      for (const [view, kind] of [["is", "historical_reported_is"], ["oos", "historical_reported_oos"]]) {
        document.querySelector(`[data-view='${view}']`).click();
        const row = document.querySelector(`.historical-metrics[data-historical-kind='${kind}'] [data-field='balance_series_starts_at']`);
        expect(row).not.toBeNull();
        expect(row.querySelector("dt").textContent).toBe("Inicio de la serie de balance (primera muestra conservada)");
        expect(row.textContent).not.toContain("depósito inicial");
      }
    });
  });

  it("does not infer openings from archived partial closing rows", async () => {
    const payload = structuredClone(capturedApiDto());
    const historical = payload.historical_reported_oos;
    const closingRows = historical.documented_metrics.summary.values.find((item) => item.field === "trade_count");
    closingRows.value = 2; // Two partial exits can close one opening lifecycle.
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } }))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#historical-oos-panel .primary-summary")).not.toBeNull());
      const card = document.querySelector("#historical-oos-panel [data-summary-field='opened_operation_count']");
      expect(card.querySelector("dt").textContent).toBe("Aperturas con evidencia de ciclo");
      expect(card.querySelector("dd span").textContent).toBe("No documentado");
      expect(document.querySelector("#historical-oos-panel [data-summary-field='completed_trade_count']")).toBeNull();
      expect(document.querySelector("#historical-oos-panel .phase-trades")).toBeNull();
    });
  });

  it("keeps the captured archived count and a simulated authenticated run apart", async () => {
    /* PROVENANCE FIRST, and from the TRACKED fixture: the archived XAUUSD report keeps its OWN
     * closing-deal count of 75 and its registered run is `recorded_only`. Neither is overridden
     * anywhere in this label, and the count is asserted AGAIN after the render to prove this test
     * never rewrote it. Nothing machine-local is read: the label this replaces resolved a capture
     * that lives on one workstation only, so a clean checkout could not run it at all.
     *
     * The authenticated branch of the disclosure is exercised with the TEST-ONLY SYNTHETIC run
     * from `mockAuthenticatedRegisteredRun()`, whose `authenticated` status is a UI BRANCH
     * SIMULATION and not native or historical evidence -- which is exactly why the captured run's
     * own `recorded_only` status is asserted here beside it. */
    const payload = structuredClone(capturedApiDto());
    const archivedCount = payload.historical_reported_oos.documented_metrics.summary.values
      .find((item) => item.field === "trade_count");
    expect(archivedCount).toMatchObject({ value: 75, status: "available", population: "closing_deal_rows", count_basis: "closing_deal_rows" });
    expect(payload.final_oos.authentication.status).toBe("recorded_only");
    const mockRun = mockAuthenticatedRegisteredRun();
    expect(mockRun.authentication.status).toBe("authenticated");
    // The mock is NOT the captured run: every identity it carries is its own, and it inherits
    // nothing from the captured payload.
    expect(mockRun.attempt.attempt_id).toMatch(/^mock-/);
    expect(mockRun.profile.profile_id).toMatch(/^mock-/);
    expect(mockRun.receipt_context.receipt_reference.value).toMatch(/^mock-/);
    expect(mockRun.candidate_id).toBeUndefined();
    expect(mockRun.symbol).not.toBe(payload.final_oos.symbol);
    payload.final_oos = mockRun;
    await withShell(() => vi.fn((url) => String(url).includes("/sources/")
      ? Promise.resolve(new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } }))
      : Promise.resolve(new Response(JSON.stringify(EMPTY_CATALOGUE), { headers: { "Content-Type": "application/json" } }))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#detail h1")).not.toBeNull());
      const card = document.querySelector("#historical-oos-panel [data-summary-field='opened_operation_count']");
      expect(card.querySelector("dt").textContent).toBe("Aperturas con evidencia de ciclo");
      expect(card.querySelector("dd span").textContent).toBe("No documentado");
      expect(card.querySelector("dd small").textContent).toBe("No documentado: falta evidencia de aperturas de esta ejecución.");
      const historicalPanel = document.querySelector("#historical-oos-panel");
      const primarySummary = historicalPanel.querySelector(".primary-summary");
      const primaryCurve = historicalPanel.querySelector(".historical-run-chart-host");
      const supportingGroups = historicalPanel.querySelector(".summary-tables");
      const follows = document.defaultView.Node.DOCUMENT_POSITION_FOLLOWING;
      expect(primarySummary.querySelectorAll(".summary-card")).toHaveLength(9);
      expect(primarySummary.compareDocumentPosition(primaryCurve) & follows).toBeTruthy();
      expect(primaryCurve.compareDocumentPosition(supportingGroups) & follows).toBeTruthy();
      expect([...supportingGroups.children].map((group) => group.dataset.summaryGroup)).toEqual(["rentabilidad", "riesgo", "operaciones"]);
      expect(document.querySelectorAll("#runview .chart-frame")).toHaveLength(1);
      expect(document.querySelector("#historical-oos-panel .historical-run-chart-host .chart-frame")).not.toBeNull();
      const disclosure = document.querySelector("#runview .registered-curve-disclosure");
      expect(disclosure).not.toBeNull();
      expect(disclosure.open).toBe(false);
      expect(disclosure.querySelector("summary").textContent).toContain("ejecución autenticada separada");
      expect(disclosure.querySelector(".run-chart-host .chart-frame")).toBeNull();
      disclosure.open = true;
      disclosure.dispatchEvent(new Event("toggle"));
      expect(disclosure.querySelector(".run-chart-host .chart-frame")).not.toBeNull();
      expect(document.querySelectorAll("#runview .chart-frame")).toHaveLength(2);
      // The captured fixture is STILL the tracked one after this render: its count was never
      // rewritten, the archived panel showed that captured 75, and the authenticated label
      // belongs to the separate mock -- which the page states in its own visible terms, since
      // the simulated run's currency is the mock token and never a real one.
      expect(payload.historical_reported_oos.documented_metrics.summary.values.find((item) => item.field === "trade_count").value).toBe(75);
      expect(document.querySelector("#historical-oos-panel [data-summary-field='opened_operation_count'] dd span").textContent).toBe("No documentado");
      const registeredContext = document.querySelector("#resultado > .selected-context");
      expect(registeredContext.textContent).toContain("MOCKCUR");
      expect(registeredContext.textContent).not.toContain("XAUUSD");
      document.querySelector("[data-view='is']").click();
      expect(document.querySelector("#runview .registered-curve-disclosure")).toBeNull();
      expect(document.querySelectorAll("#runview .chart-frame")).toHaveLength(1);
      // ...and the payload's registered run is the MOCK, never the captured run relabelled.
      expect(payload.final_oos.authentication.status).toBe("authenticated");
      expect(payload.final_oos.receipt_context.receipt_reference.value).toMatch(/^mock-/);
    });
  });
  it("keeps a contrasting native final-OOS curve separate from the captured DTO", async () => {
    const payload = capturedApiDto();
    payload.final_oos = {
      ...payload.final_oos,
      label: "OOS final M4",
      model: "M4",
      metrics: { ...payload.final_oos.metrics, total_net_profit: 1000, total_trades: 2, final_balance: 2000 },
      capital: { initial: 1000 },
      balance: { available: true, samples: [
        { time_utc: "2025-01-01T00:00:00Z", balance: 1000, drawdown: 0 },
        { time_utc: "2025-06-30T00:00:00Z", balance: 2000, drawdown: 0 },
      ] },
    };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } }))), async (document, window) => {
      window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=20260805-xauusd-h4-macd-rsi-c001");
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#detail h1")).not.toBeNull());
      const registeredCurve = document.querySelector("#runview .registered-curve-disclosure");
      expect(registeredCurve).not.toBeNull();
      expect(registeredCurve.open).toBe(false);
      expect(registeredCurve.querySelector("summary").textContent).toContain("sin autenticación");
      expect(registeredCurve.querySelector(".run-chart-host .chart-frame")).toBeNull();
      registeredCurve.open = true;
      registeredCurve.dispatchEvent(new Event("toggle"));
      expect(registeredCurve.querySelectorAll(".run-chart-host .chart-frame")).toHaveLength(1);
      expect(document.querySelector("#historical-oos-panel .historical-run-chart-host .chart-frame")).not.toBeNull();
      expect(document.querySelector("#runview .selected-context").textContent).toContain("Divisa no documentada");
      expect(document.querySelector("#runview .chart-panel").textContent).not.toContain("3.038,87");
      expect(document.querySelector("#runview").textContent).toContain("3.038,87");
      expect(document.querySelectorAll("[data-historical-kind='historical_reported_oos']")).not.toHaveLength(0);
    });
  });
  it("renders the captured historical IS contract once under its own curve", () => {
    const payload = capturedApiDto();
    return withShell(() => vi.fn((url) => String(url).includes("/sources/") ? Promise.resolve(new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } })) : Promise.resolve(new Response(JSON.stringify(EMPTY_CATALOGUE), { headers: { "Content-Type": "application/json" } }))), async (document, window) => {
      window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=20260805-xauusd-h4-macd-rsi-c001");
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#detail h1")).not.toBeNull());
      document.querySelector("[data-view='is']").click();
      const view = document.querySelector("#runview");
      expect(view.querySelectorAll(".historical-metrics")).toHaveLength(1);
      expect(view.querySelectorAll("[data-field]")).toHaveLength(19);
      expect(view.querySelector("[data-field='profit_factor'] .snapshot-unit").textContent).toBe("Ratio");
      expect(view.querySelector("[data-field='trade_count'] .snapshot-unit").textContent).toBe("Recuento");
      expect(view.querySelector("[data-field='max_stagnation_days'] .snapshot-unit").textContent).toBe("Días");
      expect(view.textContent).toContain("No");
      expect(view.querySelector(".run-chart-host")).not.toBeNull();
      expect(view.querySelector(".historical-run-card")).toBeNull();
      expect(view.querySelector(".registered-curve-disclosure")).toBeNull();
      expect(view.querySelector(".run-chart-host").closest("details")).toBeNull();
      expect(view.querySelectorAll(".run-chart-host .chart-frame")).toHaveLength(1);
      expect(view.querySelectorAll(".chart-frame")).toHaveLength(1);
      expect(view.querySelector(".historical-metrics").compareDocumentPosition(view.querySelector(".run-chart-host")) & document.defaultView.Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
    });
  });
  it("uses source-qualified direct routes while reserving section hashes for navigation", () => {
    const route = routeFromUrl("/reports/final-results.html?symbol=EURUSD&source=pilot&candidate=candidate-1#recorrido");
    const query = catalogueQuery({ get: (key) => ({ search: "ema", symbol: "EURUSD", timeframe: "H1", verdict: "" })[key] }, route.query);
    expect(route).toMatchObject({ sourceId: "pilot", candidateId: "candidate-1", detailId: null, hash: "#recorrido" });
    expect(requestPath("/api/reports/final-results.html", query)).toBe("/api/final-results-report?symbol=EURUSD&search=ema&timeframe=H1");
    expect(requestPath("/api/reports/final-results.html", new URLSearchParams(), "candidate-1", "pilot")).toBe("/api/final-results-report/sources/pilot/candidate-1");
    expect(routeFromUrl("/reports/final-results.html#legacy-candidate").detailId).toBe("legacy-candidate");
    expect(routeFromUrl("/reports/final-results.html#etapa-sensitivity").detailId).toBe("etapa-sensitivity");
    expect(routeFromUrl("/reports/final-results.html?candidate=candidate-1#etapa-sensitivity").detailId).toBeNull();
    expect(routeFromUrl("/reports/final-results.html#resultado").detailId).toBeNull();
    expect(facets([{ symbol: "EURUSD", timeframe: "H1" }])).toEqual({ symbols: ["EURUSD"], timeframes: ["H1"] });
    expect(mergePage([{ result_key: "operational:a" }], [{ result_key: "pilot:a" }, { result_key: "operational:a" }])).toEqual([{ result_key: "operational:a" }, { result_key: "pilot:a" }]);
  });

  /* The page must announce its own waits: the live region is the only thing that
   * tells a reader a slow request is in flight, and every branch has to settle it
   * again. These drive the real page module against the real shell. */


describe("evidenced position-opening headlines", () => {
  it("keeps the opening qualifiers and all honesty-string counts unchanged", () => {
    const source = ["page.js", "charts.mjs", "presentation.mjs", "comparability.mjs"]
      .map((name) => readFileSync(`${finalResultsDirectory}${name}`, "utf8")).join("\n");
    // Absent paraphrases and the runtime-composed capital legend stay absent from source.
    for (const [text, count] of [
      ["No documentado: falta evidencia de aperturas de esta ejecución.", 1],
      ["Una por apertura de posición; los cierres parciales no suman.", 1],
      ["Percentiles persistidos, no una distribución reconstruida.", 1],
      ["La comparación requiere ambas series persistidas; no se fabrica una curva combinada.", 1],
      ["Se conservan las métricas disponibles; no se fabrica una curva combinada.", 1],
      ["No hay muestras vinculadas; no se fabrica una curva combinada.", 1],
      ["Solo se muestra la serie disponible; no se reconstruye la fase ausente.", 1],
      ["Distribución no registrada", 1],
      ["Cada columna se resume por separado; una fila no es una simulación conjunta.", 1],
      ["Peor racha observada en las simulaciones registradas; no es un máximo garantizado.", 1],
      ["no equivale a pruebas fallidas", 0], ["no hay umbral ni veredicto", 0],
      ["no hay umbral, mejora, ventaja ni veredicto", 1],
      ["Inicio OOS", 2], ["línea fina continua: capital inicial", 0],
    ]) expect(source.split(text).length - 1, text).toBe(count);
  });

  it.each(["primary IS", "primary OOS", "phase cards", "combined view", "recorded summary"])(
    "replaces the old opening label in %s without changing its value or qualifier", async (surface) => {
      const payload = capturedApiDto();
      for (const [key, role, id] of [["exploratory_is", "initial_is", 1], ["selected_model4_is", "selected_is", 2], ["final_oos", "final_oos", 3]]) {
        const run = mockRecordedRun(role, id, 100);
        run.snapshot = roleFixture(role, 100);
        run.snapshot.identity.candidate_id = payload.candidate_id;
        run.opened_operations = { status: "available", value: 10, role, candidate_id: payload.candidate_id,
          run_identity: run.snapshot.identity.run_identity, count_basis: "opening_position_lifecycles" };
        payload[key] = run;
      }
      payload.selected_is = payload.selected_model4_is;
      payload.recorded_summary ||= { metrics: { total_trades: 75 } };
      await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
        window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
        window.dispatchEvent(new window.PopStateEvent("popstate"));
        await vi.waitFor(() => expect(document.querySelector("#runview .primary-summary")).not.toBeNull());
        if (surface === "primary IS") document.querySelector("[data-view='is']").click();
        if (surface === "combined view") document.querySelector("[data-view='combined']").click();
        const selector = surface === "phase cards" ? ".phase-trades"
          : surface === "combined view" ? ".comparison-card .comparison-metrics"
          : surface === "recorded summary" ? ".recorded-summary"
          : "#runview .result-view > .primary-summary [data-summary-field='opened_operation_count']";
        const nodes = [...document.querySelectorAll(selector)];
        expect(nodes.length).toBeGreaterThan(0);
        for (const node of nodes) {
          expect(node.textContent).toContain("Aperturas con evidencia de ciclo");
          if (surface.startsWith("primary")) {
            expect(node.querySelector("dd span").textContent).toBe("10");
            expect(node.querySelector("dd small").textContent).toBe("Una por apertura de posición; los cierres parciales no suman.");
          }
        }
        expect(document.querySelector("#detail").textContent).not.toContain("Operaciones abiertas");
      });
    });

  it("removes the old opening label from every page template", () => {
    const source = readFileSync(`${finalResultsDirectory}page.js`, "utf8");
    expect(source).not.toContain("Operaciones abiertas");
    // Six uses of the current label: the five page templates plus the catalogue table column.
    expect(source.split("Aperturas con evidencia de ciclo")).toHaveLength(7);
  });
  describe("documented-operation tiles", () => {
    const label = "Operaciones documentadas";
    const qualifier = "operaciones según MT5 · informe documentado";
    const reason = "No documentado: el informe no declara un conteo de operaciones.";
    const field = "[data-summary-field='documented_operation_count']";
    const open = (payload, check) => withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#runview .primary-summary")).not.toBeNull());
      await check(document);
    });
    const checkTile = (host, value, source, deals = null) => {
      const tile = host.querySelector(field);
      expect(tile, "documented-operation tile must exist beside the opening count").not.toBeNull();
      expect(tile.querySelector("dt").textContent).toBe(label);
      expect(tile.querySelector("dd > span").textContent).toBe(value === null ? "No documentado" : formatSpanishNumber(value));
      expect(tile.querySelector(".documented-count-qualifier").textContent).toBe(value === null ? reason : qualifier);
      const provenance = tile.closest(".primary-summary")?.querySelector("[data-summary-provenance-field='documented_operation_count'] .summary-source") || tile.querySelector(".summary-source");
      expect(provenance?.textContent ?? null).toBe(source === null ? null : `Fuente: ${source}`);
      expect(tile.querySelector(".documented-deals")?.textContent ?? null).toBe(deals === null ? null : `${deals} deals`);
      return tile;
    };
    const synthetic = (value) => {
      // UI-only admitted snapshots, not mission003/native execution evidence.
      const payload = capturedApiDto();
      for (const [key, role, id] of [["exploratory_is", "initial_is", 1], ["selected_model4_is", "selected_is", 2], ["final_oos", "final_oos", 3]]) {
        const run = mockRecordedRun(role, id, 100);
        run.snapshot = roleFixture(role, 100);
        run.snapshot.identity.candidate_id = payload.candidate_id;
        run.metrics.total_trades = value;
        run.opened_operations = { status: "available", value: 10, role, candidate_id: payload.candidate_id,
          run_identity: run.snapshot.identity.run_identity, count_basis: "opening_position_lifecycles" };
        payload[key] = run;
      }
      payload.selected_is = payload.selected_model4_is;
      return payload;
    };
    it.each(["historical", "archive", "recorded"])("labels the %s run metrics without changing its native-count table row", async (kind) => {
      const payload = capturedApiDto();
      const run = kind === "historical" ? payload.historical_reported_is
        : kind === "archive" ? mockAuthenticatedArchiveRun() : mockRecordedRun("selected_is", 22, 1000);
      if (kind === "historical") {
        // UI-only native-row spelling; the captured metrics count is not changed.
        const item = run.documented_metrics.summary.values.find((item) => item.field === "trade_count");
        Object.assign(item, { field: "native_total_trades", basis: "native_report_summary", population: "not_applicable" });
      }
      payload.selected_is = payload.selected_model4_is = run;
      payload.historical_reported_is = { available: false };
      await open(payload, async (document) => {
        const { runMetricsProvenance } = await import("./page.js");
        document.querySelector("[data-view='is']").click();
        const host = document.querySelector("#runview");
        const row = host.querySelector("[data-summary-table-field='native_total_trades']");
        expect(row.innerHTML).toBe(`<th scope="row">Operaciones según MT5</th><td class="num"><strong>${formatSpanishNumber(run.metrics.total_trades)}</strong><small>resultado documentado</small></td>`);
        const expected = kind === "historical" ? "métricas históricas documentadas"
          : kind === "archive" ? "archivo nativo verificado" : "resultados registrados de esta ejecución";
        expect(runMetricsProvenance(run, "selected-is").label).toBe(expected);
        expect(host.querySelector("[data-summary-provenance-field='documented_operation_count'] .summary-source").textContent).toBe(`Fuente: ${runMetricsProvenance(run, "selected-is").label}`);
      });
    });
    it.each(["historical", "archive", "recorded"])("keeps the %s tile provenance aligned with its own results header", async (kind) => {
      const payload = capturedApiDto();
      const run = kind === "historical" ? payload.historical_reported_is
        : kind === "archive" ? mockAuthenticatedArchiveRun() : mockRecordedRun("selected_is", 22, 1000);
      payload.selected_is = payload.selected_model4_is = run;
      payload.historical_reported_is = { available: false };
      await open(payload, async (document) => {
        const { runMetricsProvenance } = await import("./page.js");
        document.querySelector("[data-view='is']").click();
        const host = document.querySelector("#runview");
        const heading = host.querySelector(kind === "historical" ? ".historical-metrics h3" : ".scalar-detail-notice h3");
        expect(heading).not.toBeNull();
        const headerSource = heading.textContent === "IS histórico documentado" ? "métricas históricas documentadas"
          : heading.textContent === "Resultados del archivo nativo verificado" ? "archivo nativo verificado"
            : heading.textContent === "Resultados registrados de esta ejecución" ? "resultados registrados de esta ejecución" : null;
        expect(heading.textContent).toBe(kind === "historical" ? "IS histórico documentado"
          : kind === "archive" ? "Resultados del archivo nativo verificado" : "Resultados registrados de esta ejecución");
        expect(runMetricsProvenance(run, "selected-is").label).toBe(headerSource);
        expect(host.querySelector("[data-summary-provenance-field='documented_operation_count'] .summary-source").textContent).toBe(`Fuente: ${headerSource}`);
      });
    });
    it("omits provenance and the archive header for an authenticated archive with the wrong role", async () => {
      const payload = capturedApiDto(), run = mockAuthenticatedArchiveRun();
      run.archive_detail.role = "final_oos";
      payload.selected_is = payload.selected_model4_is = run;
      payload.historical_reported_is = { available: false };
      const before = JSON.stringify(payload);
      await open(payload, async (document) => {
        const { runMetricsProvenance } = await import("./page.js");
        expect(runMetricsProvenance(run, "selected-is").source).toBeNull();
        checkTile(document.querySelector("[data-phase='selected-is']"), 2, null);
        document.querySelector("[data-view='is']").click();
        expect(document.querySelector("#runview .archive-detail-notice")).toBeNull();
        expect(document.querySelector("#runview").textContent).not.toContain("Resultados del archivo nativo verificado");
        expect(JSON.stringify(payload)).toBe(before);
      });
    });
    it.each(["is", "oos"])("keeps the captured historical %s count beside undocumented openings", async (view) => {
      const payload = capturedApiDto();
      await open(payload, (document) => {
        document.querySelector(`[data-view='${view}']`).click();
        const host = document.querySelector(view === "is" ? "#runview .result-view" : "#historical-oos-panel");
        const tile = checkTile(host.querySelector(".primary-summary"), view === "is" ? 165 : 75, "métricas históricas documentadas", view === "is" ? 330 : 150);
        expect(tile.previousElementSibling.dataset.summaryField).toBe("opened_operation_count");
        expect(tile.previousElementSibling.querySelector("dd > span").textContent).toBe("No documentado");
        expect(tile.previousElementSibling.querySelector("dd small").textContent).toBe("No documentado: falta evidencia de aperturas de esta ejecución.");
      });
    });
    it("keeps each captured historical run's counts and source in phases and combined cards", async () => {
      const payload = capturedApiDto();
      payload.final_oos = payload.historical_reported_oos;
      await open(payload, (document) => {
        checkTile(document.querySelector("[data-phase='selected-is']"), 165, "métricas históricas documentadas", 330);
        checkTile(document.querySelector("[data-phase='final-oos']"), 75, "métricas históricas documentadas", 150);
        document.querySelector("[data-view='combined']").click();
        const cards = [...document.querySelectorAll(".comparison-card")];
        expect(cards).toHaveLength(2);
        for (const [index, value, deals] of [[0, 165, 330], [1, 75, 150]]) {
          const tile = checkTile(cards[index], value, "métricas históricas documentadas", deals);
          expect(tile.previousElementSibling.querySelector("dt").textContent).toBe("Aperturas con evidencia de ciclo");
          expect(tile.previousElementSibling.querySelector("dd").textContent).toBe("No documentado");
        }
      });
    });
    it("does not substitute the historical summary's 75 trades for absent run.metrics.total_trades", async () => {
      const payload = capturedApiDto();
      delete payload.historical_reported_oos.metrics.total_trades;
      await open(payload, (document) => {
        checkTile(document.querySelector("#historical-oos-panel .primary-summary"), null, "métricas históricas documentadas");
      });
    });
    it.each([undefined, null, -1, 1.5, "12", true, 2 ** 53])("refuses invalid/absent total_trades %s without falling back or altering openings", async (value) => {
      const payload = synthetic(value);
      for (const run of [payload.exploratory_is, payload.selected_is, payload.final_oos]) {
        run.significance = { trade_count: 99 };
        run.by_side = { long: { trade_count: 40 }, short: { trade_count: 59 } };
      }
      await open(payload, (document) => {
        for (const view of ["oos", "is", "combined"]) {
          document.querySelector(`[data-view='${view}']`).click();
          const hosts = document.querySelectorAll(view === "combined" ? ".comparison-card" : "#runview .result-view > .primary-summary");
          for (const host of hosts) checkTile(host, null, null);
          for (const host of document.querySelectorAll(".phase-card")) {
            checkTile(host, null, null);
            expect(host.querySelector(".phase-trades strong").textContent).toBe("10");
          }
        }
      });
    });
    it.each([
      // Counts use grouped es-ES formatting.
      [1500, "available", "1.500"], [15000, "available", "15.000"], [0, "available", "0"],
      ["<script>alert(1)</script>", "available", null],
      [1500, "unavailable", null], [-1, "available", null],
      [1.5, "available", null], [2 ** 53, "available", null], [true, "available", null],
    ])("gates and formats the admitted documented deal-count item %s (%s)", async (value, status, printed) => {
      const payload = capturedApiDto();
      const run = payload.historical_reported_oos;
      Object.assign(run.documented_metrics.summary.values.find((item) => item.field === "deal_count"), { value, status });
      // A legacy direct property never overrides the typed zero.
      if (value === 0) run.documented_metrics.summary.deal_count = 999;
      payload.final_oos = run;
      await open(payload, (document) => {
        for (const view of ["oos", "combined"]) {
          document.querySelector(`[data-view='${view}']`).click();
          const host = document.querySelector(view === "oos" ? "#runview .primary-summary" : ".comparison-card:last-child");
          checkTile(host, 75, "métricas históricas documentadas", printed);
          checkTile(document.querySelector("[data-phase='final-oos'] .phase-documented-count"), 75, "métricas históricas documentadas", printed);
          expect(host.querySelector("script")).toBeNull();
        }
      });
    });
    it.each(["absent container", "unavailable container", "unavailable summary", "direct property only"])(
      "omits deals when documented evidence has %s", async (condition) => {
        const payload = capturedApiDto(), run = structuredClone(payload.historical_reported_oos);
        if (condition === "absent container") delete run.documented_metrics;
        if (condition === "unavailable container") run.documented_metrics.available = false;
        if (condition === "unavailable summary") run.documented_metrics.summary.available = false;
        if (condition === "direct property only") {
          run.documented_metrics.summary.values = run.documented_metrics.summary.values.filter((item) => item.field !== "deal_count");
          run.documented_metrics.summary.deal_count = 150;
        }
        payload.exploratory_is = run;
        await open(payload, (document) => {
          checkTile(document.querySelector("[data-phase='exploratory-is'] .phase-documented-count"), 75, "métricas históricas documentadas");
        });
      });
    it.each([false, true])("keeps snapshot counts without borrowing an unadmitted documented deal count (container=%s)", async (hasContainer) => {
      const payload = synthetic(0);
      if (hasContainer) for (const run of [payload.exploratory_is, payload.selected_is, payload.final_oos]) {
        run.documented_metrics = { available: true, summary: { available: true,
          values: [{ field: "deal_count", status: "available", value: 1500 }], timestamps: [] }, groups: [] };
      }
      await open(payload, (document) => {
        for (const view of ["oos", "is", "combined"]) {
          document.querySelector(`[data-view='${view}']`).click();
          const hosts = document.querySelectorAll(view === "combined" ? ".comparison-card" : "#runview .result-view > .primary-summary");
          for (const host of [...hosts, ...document.querySelectorAll(".phase-card")]) {
            checkTile(host, 0, null);
          }
        }
      });
    });
  });

  const count = (value, role, candidate_id) => ({ status: "available", value, role, candidate_id,
    run_identity: "synthetic-opening-run", count_basis: "opening_position_lifecycles" });

  it('formats catalogue money with only its documented currency in cards and table', async () => {
    const catalogue = { ...EMPTY_CATALOGUE, total: 2, counters: { total: 2, approved: 0, rejected: 2 }, items: [
      { candidate_id: 'currency', strategy_id: 'Currency', symbol: 'XAUUSD', timeframe: 'H4', verdict: 'rejected', currency: { status: 'available', value: 'USD' }, metrics: { total_net_profit: 1234.5, max_drawdown: 0 } },
      { candidate_id: 'unknown', strategy_id: 'Unknown', symbol: 'XAUUSD', timeframe: 'H4', verdict: 'rejected', metrics: { total_net_profit: 0, max_drawdown: 179.9 } },
    ] };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(catalogue)))), async (document) => {
      await vi.waitFor(() => expect(document.querySelectorAll('.card')).toHaveLength(2));
      for (const host of [document.querySelector('#cards'), (document.querySelector('[data-catalogue-view="table"]').click(), document.querySelector('#catalogue-table'))]) {
        expect(host.textContent).toContain('1.234,50 USD');
        expect(host.textContent).toContain('179,90');
        expect(host.textContent).toContain('0,00');
        const badge = host.querySelector('.currency-unavailable');
        expect(badge.textContent).toBe('n/d');
        expect(badge.getAttribute('aria-label')).toBe('Divisa no documentada en la evidencia');
      }
    });
  });

  it.each([3, null])("shows catalogue openings %s without relabelling 75 MT5 trades", async (value) => {
    const catalogue = { ...EMPTY_CATALOGUE, total: 1, counters: { total: 1, approved: 0, rejected: 1 },
      items: [{ candidate_id: "synthetic", strategy_id: "Synthetic opening test", symbol: "XAUUSD", timeframe: "H4",
        verdict: "rejected", metrics: { total_trades: 75 },
        opened_operations: value === null ? undefined : count(value, "final_oos", "synthetic") }] };
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(catalogue)))), async (document) => {
      await vi.waitFor(() => expect(document.querySelector(".card-stats")).not.toBeNull());
      const row = [...document.querySelectorAll(".card-stats > div")].find((el) => el.querySelector("dt").textContent === "Aperturas con evidencia de ciclo");
      expect(row).not.toBeUndefined();
      expect(row.querySelector("dd").textContent).toBe(value === null ? "No documentado" : "3");
    });
  });

  it.each(["captured", "native"])("never skips a heading level in the %s detail, in any phase view", async (kind) => {
    const payload = structuredClone(capturedApiDto());
    if (kind === "native") {
      for (const [key, role, id] of [["exploratory_is", "initial_is", 1], ["selected_model4_is", "selected_is", 2], ["final_oos", "final_oos", 3]]) {
        const run = mockRecordedRun(role, id, 100);
        run.snapshot = roleFixture(role, 100);
        run.snapshot.identity.candidate_id = payload.candidate_id;
        payload[key] = run;
      }
      payload.selected_is = payload.selected_model4_is;
    }
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } }))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#runview .primary-summary")).not.toBeNull());
      const skips = [];
      for (const view of ["oos", "is", "combined"]) {
        document.querySelector(`[data-view='${view}']`).click();
        await vi.waitFor(() => expect(document.querySelector(`[data-view='${view}']`).getAttribute("aria-pressed")).toBe("true"));
        let previous = 0;
        for (const heading of document.querySelectorAll("#detail h1, #detail h2, #detail h3, #detail h4, #detail h5, #detail h6")) {
          const level = Number(heading.tagName[1]);
          if (level > previous + 1) skips.push(`${view}: h${level} "${heading.textContent.trim().slice(0, 40)}" after h${previous}`);
          previous = level;
        }
      }
      expect(skips).toEqual([]);
    });
  });

  it("disposes live charts when #runview or #detail is replaced, without waiting for a theme change", async () => {
    const payload = capturedApiDto();
    const stub = () => vi.fn((url) => String(url).includes("missing")
      ? Promise.reject(new Error("offline"))
      : Promise.resolve(new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } })));
    await withShell(stub, async (document, window) => {
      const go = (candidate) => {
        window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${candidate}`);
        window.dispatchEvent(new window.PopStateEvent("popstate"));
      };
      const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
      // A chart is "released" when remove() ran AND a theme flip no longer reaches it.
      const expectReleased = async (charts) => {
        expect(charts.length).toBeGreaterThan(0);
        expect(charts.map((chart) => chart.removed)).toEqual(charts.map(() => true));
        const calls = charts.map((chart) => chart.optionCalls.length);
        applyFakeTokens(document, document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light");
        await tick();
        expect(charts.map((chart) => chart.optionCalls.length)).toEqual(calls);
      };
      go(payload.candidate_id);
      await vi.waitFor(() => expect(document.querySelector("#runview .primary-summary")).not.toBeNull());
      document.querySelector("[data-view='combined']").click();
      await vi.waitFor(() => expect(document.querySelector("[data-view='combined']").getAttribute("aria-pressed")).toBe("true"));
      const inRunview = shellFake.charts.filter((chart) => chart.container.closest("#runview"));
      expect(inRunview.length).toBeGreaterThan(0);
      expect(inRunview.some((chart) => chart.removed)).toBe(false);
      document.querySelector("[data-view='oos']").click();
      await vi.waitFor(() => expect(document.querySelector("[data-view='oos']").getAttribute("aria-pressed")).toBe("true"));
      await expectReleased(inRunview);

      const beforeRender = shellFake.charts.filter((chart) => !chart.removed && chart.container.closest("#detail"));
      expect(beforeRender.length).toBeGreaterThan(0);
      const totalBefore = shellFake.charts.length;
      go(`${payload.candidate_id}-second`);
      await vi.waitFor(() => expect(shellFake.charts.length).toBeGreaterThan(totalBefore));
      await expectReleased(beforeRender);

      const beforeError = shellFake.charts.filter((chart) => !chart.removed && chart.container.closest("#detail"));
      expect(beforeError.length).toBeGreaterThan(0);
      go("missing");
      await vi.waitFor(() => expect(document.querySelector("#detail h1").textContent).toBe("Resultado final no disponible"));
      await expectReleased(beforeError);
    });
  });

  it("nests the primary-summary heading under its container's heading in #resultado, the phase card and the historical card", async () => {
    const payload = structuredClone(capturedApiDto());
    for (const [key, role, id] of [["exploratory_is", "initial_is", 1], ["selected_model4_is", "selected_is", 2], ["final_oos", "final_oos", 3]]) {
      const run = mockRecordedRun(role, id, 100);
      run.snapshot = roleFixture(role, 100);
      run.snapshot.identity.candidate_id = payload.candidate_id;
      payload[key] = run;
    }
    payload.selected_is = payload.selected_model4_is;
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } }))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#runview .primary-summary")).not.toBeNull());
      const level = (node) => Number(node.tagName[1]);
      const seen = new Set();
      const problems = [];
      for (const view of ["is", "oos"]) {
        document.querySelector(`[data-view='${view}']`).click();
        await vi.waitFor(() => expect(document.querySelector(`[data-view='${view}']`).getAttribute("aria-pressed")).toBe("true"));
        const headings = [...document.querySelectorAll("#detail h1, #detail h2, #detail h3, #detail h4, #detail h5, #detail h6")];
        for (const summary of document.querySelectorAll("#detail .primary-summary")) {
          const own = summary.querySelector(".snapshot-head [id], .snapshot-head h2, .snapshot-head h3, .snapshot-head h4");
          const context = summary.closest(".historical-run-card") ? "historical" : summary.closest(".phase-card") ? "phase" : "resultado";
          seen.add(context);
          const parent = headings.slice(0, headings.indexOf(own)).reverse().find((heading) => !summary.contains(heading));
          const expected = context === "resultado" ? 2 : level(parent) + 1;
          if (level(own) !== expected) problems.push(`${view}/${context}: h${level(own)} after h${level(parent)}, expected h${expected}`);
        }
      }
      expect([...seen].sort()).toEqual(["historical", "phase", "resultado"]);
      expect(problems).toEqual([]);
    });
  });

  describe("T8 detail layout", () => {
    const openDetail = (run) => withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(capturedApiDto()), { headers: { "Content-Type": "application/json" } }))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${capturedApiDto().candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#runview .primary-summary")).not.toBeNull());
      return run(document, window);
    });

    it("renders the phase selector as a segmented control whose buttons keep data-view and a single pressed state", () => openDetail(async (document) => {
      const control = document.querySelector("#detail .selector");
      expect(control.classList.contains("segmented")).toBe(true);
      expect(control.getAttribute("role")).toBe("group");
      expect(control.getAttribute("aria-label")).toBe("Seleccionar fase");
      const buttons = [...control.querySelectorAll("button")];
      expect(buttons.map((button) => button.dataset.view)).toEqual(["oos", "is", "combined"]);
      expect(buttons.every((button) => button.type === "button")).toBe(true);
      const pressed = () => buttons.map((button) => button.getAttribute("aria-pressed"));
      expect(pressed()).toEqual(["true", "false", "false"]);
      buttons[2].click();
      expect(pressed()).toEqual(["false", "false", "true"]);
      buttons[1].click();
      expect(pressed()).toEqual(["false", "true", "false"]);
    }));

    it("replaces section navigation with labelled panels and retains section headings", () => openDetail(async (document) => {
      expect(document.querySelector("#detail .section-nav")).toBeNull();
      for (const tab of document.querySelectorAll('#detail [role="tab"]')) expect(document.getElementById(tab.getAttribute("aria-controls"))).not.toBeNull();
      const sections = [...document.querySelectorAll("#detail section.section")];
      expect(sections.length).toBeGreaterThan(0);
      for (const section of sections) {
        expect(section.querySelector(":scope > .section-heading h2"), section.id).not.toBeNull();
        expect(section.querySelectorAll(":scope > .section-heading h1, :scope > .section-heading h3")).toHaveLength(0);
      }
      expect(document.querySelectorAll("#detail h1")).toHaveLength(1);
      expect(document.querySelectorAll("#detail .section-nav h2, #detail .selector h2, #detail .selector h3")).toHaveLength(0);
    }));
  });

  it("keeps each role's documented count beside its own openings in summaries, phases and comparison", async () => {
    const payload = structuredClone(capturedApiDto());
    // UI-only mission003-shaped openings, not captured native execution evidence.
    // Deliberately distinct report counts catch substitution from lifecycles or sibling roles.
    const roles = [["exploratory_is", "exploratory-is", "initial_is", 109, 113, 1],
      ["selected_model4_is", "selected-is", "selected_is", 127, 131, 2],
      ["final_oos", "final-oos", "final_oos", 10, 12, 3]];
    for (const [key, , role, value, documented, id] of roles) {
      const run = mockRecordedRun(role, id, 100);
      run.metrics.total_trades = documented;
      run.snapshot = roleFixture(role, 100);
      run.snapshot.identity.candidate_id = payload.candidate_id;
      run.opened_operations = { ...count(value, role, payload.candidate_id), run_identity: run.snapshot.identity.run_identity };
      run.snapshot.groups.find((group) => group.key === "trades").metrics.find((metric) => metric.identifier === "completed_trade_count").value = value;
      payload[key] = run;
    }
    payload.selected_is = payload.selected_model4_is;
    payload.historical_reported_oos.opened_operations = count(3, "final_oos", payload.candidate_id);
    await withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload)))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#runview .primary-summary")).not.toBeNull());
      const assertCounts = (host, run, openingSelector) => {
        const opening = host.querySelector(openingSelector);
        const tile = host.querySelector("[data-summary-field='documented_operation_count']");
        expect(opening).not.toBeNull();
        expect(tile).not.toBeNull();
        expect(opening.textContent).toBe(formatSpanishNumber(run.opened_operations.value));
        expect(tile.querySelector("dt").textContent).toBe("Operaciones documentadas");
        expect(tile.querySelector("dd > span").textContent).toBe(formatSpanishNumber(run.metrics.total_trades));
        expect(tile.querySelector("dd > span").textContent).not.toBe(opening.textContent);
        expect(tile.querySelector(".documented-count-qualifier").textContent).toBe("operaciones según MT5 · informe documentado");
        expect(tile.querySelector(".summary-source")).toBeNull();
        expect(tile.querySelector(".documented-deals")).toBeNull();
      };
      const primaryOpening = "[data-summary-field='opened_operation_count'] dd > span";
      assertCounts(document.querySelector("#runview .result-view > .primary-summary"), payload.final_oos, primaryOpening);
      expect(document.querySelector("#historical-oos-panel [data-summary-field='opened_operation_count'] dd span").textContent).toBe("3");
      for (const [key, phase, , value] of roles) {
        const host = document.querySelector(`[data-phase='${phase}']`);
        expect(host.querySelector(".phase-trades").textContent).toBe(`Aperturas con evidencia de ciclo: ${value}`);
        assertCounts(host, payload[key], ".phase-trades strong");
        if (phase === "exploratory-is") assertCounts(host.querySelector(".primary-summary"), payload[key], primaryOpening);
      }
      document.querySelector("[data-view='is']").click();
      assertCounts(document.querySelector("#runview .result-view > .primary-summary"), payload.selected_is, primaryOpening);
      document.querySelector("[data-view='combined']").click();
      const cards = [...document.querySelectorAll(".comparison-card")];
      expect(cards).toHaveLength(2);
      for (const [index, run] of [payload.selected_is, payload.final_oos].entries()) {
        assertCounts(cards[index], run, ".comparison-metrics > div:nth-child(3) dd");
      }
      expect(payload.historical_reported_oos.documented_metrics.summary.values.find((item) => item.field === "trade_count").value).toBe(75);
    });
  });
});

  const EMPTY_CATALOGUE = { items: [], total: 0, groups: [], counters: { total: 0, approved: 0, rejected: 0 }, source_coverage: [] };
  // A detail payload built on the REAL source contract `sourceLabel()` reads
  // (presentation.mjs:21-26): the object carries the id `page.js:953-954` passes to it,
  // so the label it renders is the genuine one -- "Base operativa" for operational and
  // "Piloto 77" for the pilot that declares campaign 77.
  const OPERATIONAL_SOURCE = { id: "operational" };
  const PILOT_SOURCE = { id: "pilot-7", campaign_id: "camp-77" };
  const routeDetailPayload = (source) => ({ identity: { symbol: "EURUSD", timeframe: "H1", strategy_id: "20260101-eurusd-h1-episode-001" }, source, verdict: "rejected", recorded_reason: null, campaign_spec: null, recorded_summary: null, journey: [], limitations: [], final_oos: null, selected_is: null, exploratory_is: null });

  async function withShell(fetchStub, run, { stage = "final_oos_m4" } = {}) {
    const html = readFileSync(`${process.cwd()}/report/final-results/index.html`, "utf8");
    const dom = new JSDOM(html, { pretendToBeVisual: true, url: "https://example.invalid/reports/final-results.html" });
    const previous = { document: globalThis.document, window: globalThis.window };
    globalThis.document = dom.window.document;
    globalThis.window = dom.window;
    // The real module reads BARE `location`/`history` (page.js showRoute, api, and its
    // popstate listener on the bare `window`), so the test must bind those too: an
    // unbound `location` makes the module drive the ambient environment's URL while the
    // assertions read this DOM. `vi.stubGlobal` is used because the environment may not
    // allow assigning these accessors directly.
    vi.stubGlobal("location", dom.window.location);
    vi.stubGlobal("history", dom.window.history);
    vi.stubGlobal("fetch", fetchStub());
    try {
      vi.resetModules();
      mockVendor();
      applyFakeTokens(dom.window.document, "dark");
      await import("./page.js");
      const pushState = dom.window.history.pushState.bind(dom.window.history);
      dom.window.history.pushState = (state, unused, url) => {
        const target = new URL(url, dom.window.location.href);
        if (stage && target.searchParams.has("candidate") && !target.hash) target.hash = `etapa-${stage}`;
        return pushState(state, unused, target.href);
      };
      return await run(dom.window.document, dom.window);
    } finally {
      // The page module is a one-shot IIFE bound to whichever globals were live when it
      // was imported: drop it again so a LATER test re-imports it against its own DOM
      // instead of inheriting this test's dead window and detached nodes.
      vi.resetModules();
      vi.doUnmock("./vendor-lightweight-charts.mjs");
      globalThis.document = previous.document;
      globalThis.window = previous.window;
      vi.unstubAllGlobals();
      // The DOM this helper owns goes with it: `pretendToBeVisual` keeps a frame loop
      // and the module's listeners alive, and neither belongs to the next test.
      dom.window.close();
    }
  }

  it("renders evidenced GBP and non-UTC broker clock across catalogue and native detail", () => withShell(
    () => {
      const run = { available: true, label: "OOS final", metrics: { total_net_profit: 100, max_drawdown: 90, max_drawdown_percent: 9, total_trades: 2, final_balance: 1100 }, capital: { initial: 1000 },
        balance: { available: true, samples: [{ time_utc: "2024-01-01T10:00:00", balance: 1000, drawdown: 0 }, { time_utc: "2024-01-02T10:00:00", balance: 1100, drawdown: -90 }] }, snapshot: roleFixture("final_oos", 100) };
      run.opened_operations = { status: "available", value: 1, role: "final_oos",
        candidate_id: run.snapshot.identity.candidate_id, run_identity: run.snapshot.identity.run_identity,
        count_basis: "opening_position_lifecycles" };
      run.snapshot.context = { ...run.snapshot.context, currency: { status: "available", value: "GBP" }, observed_clock: { status: "available", value: "broker_server_naive_unknown_offset" } };
      run.snapshot.groups[1].metrics.find((item) => item.identifier === "completed_trade_count").value = 1; // One completed lifecycle despite two closing rows.
      run.snapshot.summary = withSummaryField(run.snapshot.summary, "max_drawdown_percent", { value: 9, basis: "balance_maximal_money_event" });
      run.snapshot.groups[0].metrics.push({ ...run.snapshot.groups[0].metrics[0], identifier: "balance_drawdown_relative_percent", unit: "percent", currency: null, value: 14, basis: "balance_relative_peak_event" });
      const detail = { ...routeDetailPayload(OPERATIONAL_SOURCE), final_oos: run, recorded_summary: { metrics: { ...run.metrics } }, identity: { symbol: "GBPJPY", timeframe: "H1", strategy_id: "s1" } };
      const item = { result_key: "operational:s1", candidate_id: "s1", strategy_id: "s1", symbol: "GBPJPY", timeframe: "H1", source: OPERATIONAL_SOURCE, metrics: run.metrics, mini_series: run.balance };
      return vi.fn(() => Promise.resolve(new Response(JSON.stringify(location.search.includes("candidate=") ? detail : { ...EMPTY_CATALOGUE, total: 1, items: [item] }), { headers: { "Content-Type": "application/json" } })));
    },
    async (document, window) => {
      await vi.waitFor(() => expect(document.querySelector(".card")).not.toBeNull());
      expect(document.querySelector(".card-stats .metric").textContent).not.toMatch(/USD|GBP/);
      const mini = document.querySelector(".mini-chart");
      mini.dispatchEvent(new window.KeyboardEvent("keydown", { key: "End", bubbles: true }));
      expect(document.querySelector(".mini-chart-host output").textContent).toContain("divisa no documentada");
      expect(document.querySelector(".mini-chart-host output").textContent).toContain("reloj no documentado");
      expect(document.querySelector(".mini-chart-host output").textContent).not.toMatch(/\bUTC\b|USD/);
      window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=s1");
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector(".phase-card")).not.toBeNull());
      const phase = document.querySelector('.phase-card[data-phase="final-oos"]');
      expect(phase.querySelector(".phase-trades").textContent).toContain("Aperturas con evidencia de ciclo: 1");
      expect(phase.querySelector(".phase-trades").textContent).not.toContain("2");
      expect(document.querySelector('#runview [data-summary-field="max_drawdown_percent"] dt').textContent).toContain("DD monetario máximo");
      expect(document.querySelector('#runview [data-summary-field="max_drawdown_percent"] dd').textContent).toContain("9,00 %");
      expect(document.querySelector('#runview [data-summary-table-field="balance_drawdown_relative_percent"]').textContent).toContain("14,00 %");
      const chart = document.querySelector("#runview .chart-frame");
      chart.dispatchEvent(new window.KeyboardEvent("keydown", { key: "End", bubbles: true }));
      const output = document.querySelector("#runview output").textContent;
      expect(output).toContain("GBP");
      expect(output).toContain("reloj del servidor del bróker; desfase desconocido");
      expect(output).not.toMatch(/\bUTC\b|USD/);
    },
  ));

  it("does not infer a native clock or account currency from time_utc keys", () => withShell(
    () => {
      const run = { available: true, label: "OOS final", metrics: { total_net_profit: 25, total_trades: 2 }, capital: { initial: 100 },
        balance: { available: true, samples: [{ time_utc: "2024-01-01T23:00:00", balance: 100, drawdown: 0 }, { time_utc: "2024-01-02T01:00:00", balance: 125, drawdown: -2 }] }, snapshot: roleFixture("final_oos", 25) };
      run.opened_operations = { status: "available", value: 65, role: "final_oos",
        candidate_id: run.snapshot.identity.candidate_id, run_identity: run.snapshot.identity.run_identity,
        count_basis: "opening_position_lifecycles" };
      run.snapshot.context = { ...run.snapshot.context, currency: { status: "unavailable", value: null }, observed_clock: { status: "unavailable", value: null } };
      run.snapshot.summary.values.filter((item) => item.unit === "account_currency").forEach((item) => { item.currency = null; });
      run.snapshot.groups.flatMap((group) => group.metrics).filter((item) => item.unit === "account_currency").forEach((item) => { item.currency = null; });
      return vi.fn(() => Promise.resolve(new Response(JSON.stringify({ ...routeDetailPayload(OPERATIONAL_SOURCE), final_oos: run }), { headers: { "Content-Type": "application/json" } })));
    },
    async (document, window) => {
      window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=unknown-clock");
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#runview .chart-frame")).not.toBeNull());
      const chart = document.querySelector("#runview .chart-frame");
      chart.dispatchEvent(new window.KeyboardEvent("keydown", { key: "End", bubbles: true }));
      const output = document.querySelector("#runview output").textContent;
      expect(output).toContain("divisa no documentada");
      expect(output).toContain("reloj no documentado");
      expect(output).not.toMatch(/\bUTC\b|USD/);
      expect(document.querySelector("#runview .chart-attribution").textContent).not.toContain("fechas UTC");
      expect(document.querySelector("#runview").textContent).not.toContain("USD");
      expect(document.querySelector('.phase-card[data-phase="final-oos"] .phase-trades').textContent).toContain("Aperturas con evidencia de ciclo: 65");
    },
  ));

  // These use the actual detail renderer and only the currency/clock facts exposed
  // by retained run context. Journey rows have no such fact in the producer DTO.
  const correctionRun = (role, currency, clock, timestamp) => {
    const run = { available: true, label: role, metrics: { total_net_profit: 10, total_trades: 2 }, capital: { initial: 1000 },
      balance: { available: true, samples: [
        { time_utc: timestamp, balance: 1000, drawdown: 0 },
        { time_utc: clock === "UTC" ? "2024-01-02T00:30:00Z" : "2024-01-02T00:30:00", balance: 1100, drawdown: -5 },
      ] }, snapshot: roleFixture(role, 10) };
    run.snapshot.context = { ...run.snapshot.context,
      currency: currency ? { status: "available", value: currency } : { status: "unavailable", value: null },
      observed_clock: clock ? { status: "available", value: clock } : { status: "unavailable", value: null } };
    return run;
  };
  const correctionDetail = (selected, final) => ({ ...routeDetailPayload(OPERATIONAL_SOURCE),
    identity: { strategy_id: "s1", symbol: "GBPJPY", timeframe: "H1" }, selected_is: selected, final_oos: final,
    journey: [
      { key: "sensitivity", kind: "robustness", available: true, baseline_net_profit: 10, grid_metrics_json: { available: true, value: [{ index: 0, net_profit: 10 }] } },
      { key: "monte_carlo", kind: "robustness", available: true, real_max_drawdown: 5, result_json: { available: true, value: { profit_p50: 10, dd_p95: 5 } } },
    ] });

  it("W1 correction: journey monetary rows cannot borrow final-OOS GBP", () => withShell(
    () => vi.fn(() => Promise.resolve(new Response(JSON.stringify(correctionDetail(
      correctionRun("selected_is", "EUR", "UTC", "2024-01-01T00:30:00Z"),
      correctionRun("final_oos", "GBP", "UTC", "2024-01-01T00:30:00Z"),
    )), { headers: { "Content-Type": "application/json" } }))),
    async (document, window) => {
      window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=s1");
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector(".journey")).not.toBeNull());
      const journey = document.querySelector(".journey");
      expect(journey.textContent).toContain("10");
      expect(journey.textContent).toContain("divisa no documentada");
      expect(journey.querySelector('.ladder-plot').getAttribute('aria-label')).toContain("divisa no documentada");
      expect(journey.textContent).not.toMatch(/\bGBP\b|\bEUR\b/);
      expect(document.querySelector("#runview .selected-context").textContent).toContain("GBP");
    },
  ));

  // Monte Carlo needs its own retained currency; a displayed run can only reveal a conflict.
  const monteCarloCurrencyDetail = (mcBacktestId, retained) => {
    const detail = correctionDetail(
      { ...correctionRun("selected_is", "EUR", "UTC", "2024-01-01T00:30:00Z"), backtest_id: 42 },
      { ...correctionRun("final_oos", "GBP", "UTC", "2024-01-01T00:30:00Z"), backtest_id: 77 });
    const value = { profit_p50: 10, dd_p95: 5, losing_streak_max: 6, expectancy_ci_mid: 1.5, risk_of_ruin: 0 };
    if (retained !== undefined) value.cost_stress = { instrument: { account_currency: retained } };
    detail.journey[1] = { ...detail.journey[1], backtest_id: mcBacktestId, result_json: { available: true, value } };
    return detail;
  };
  // T8: the result's own retained account currency (backend `_evidenced_currency`) names the
  // units when the baseline is not displayed; two disagreeing records stay unknown.
  it.each([
    [42, undefined, null], [99, undefined, null], [99, "USD", "USD"], [42, "EUR", "EUR"],
    [42, "USD", null], [99, "  ", null], [99, 7, null],
  ])("Monte Carlo summary currency for backtest %s with retained %s is %s", (mcBacktestId, retained, expected) => withShell(
    () => vi.fn(() => Promise.resolve(new Response(JSON.stringify(monteCarloCurrencyDetail(mcBacktestId, retained)), { headers: { "Content-Type": "application/json" } }))),
    async (document, window) => {
      window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=s1");
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector(".journey .mc-trade-summary")).not.toBeNull());
      const summary = document.querySelector(".journey .mc-trade-summary");
      const opening = document.querySelector('.journey .mc-opening');
      expect(opening.textContent).toContain(mcBacktestId === 42 ? 'Simulación sobre IS seleccionado (backtest n.º 42)' : 'Ejecución de referencia no identificada');
      expect(summary.textContent).toContain(`Esperanza matemática por operación · ${expected || "divisa no documentada"}`);
      expect(summary.textContent).not.toMatch(/\bGBP\b/);
      for (const other of ["EUR", "USD"].filter((code) => code !== expected)) expect(summary.textContent).not.toMatch(new RegExp(`\\b${other}\\b`));
      // The sensitivity stage stays unqualified: only Monte Carlo receives the matched currency.
      expect(document.querySelector(".journey .journey-entry .bars, .journey .evidence-bars")?.getAttribute("aria-label") || "").not.toMatch(/\bEUR\b/);
    },
  ));

  it.each([
    ["different currencies", "EUR", "UTC", "2024-01-01T00:30:00Z", "GBP", "UTC", "2024-01-01T00:30:00Z"],
    ["missing currency", null, "UTC", "2024-01-01T00:30:00Z", "GBP", "UTC", "2024-01-01T00:30:00Z"],
    ["different clocks", "GBP", "broker_server_naive_unknown_offset", "2024-01-01T00:30:00", "GBP", "UTC", "2024-01-01T00:30:00Z"],
    ["same unknown clock", "GBP", "broker_server_naive_unknown_offset", "2024-01-01T00:30:00", "GBP", "broker_server_naive_unknown_offset", "2024-01-01T00:30:00"],
  ])("W1 correction: %s require independent money and calendar panels", (_name, isCurrency, isClock, isTime, oosCurrency, oosClock, oosTime) => withShell(
    () => vi.fn(() => Promise.resolve(new Response(JSON.stringify(correctionDetail(
      correctionRun("selected_is", isCurrency, isClock, isTime), correctionRun("final_oos", oosCurrency, oosClock, oosTime),
    )), { headers: { "Content-Type": "application/json" } }))),
    async (document, window) => {
      window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=s1");
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("[data-view='combined']")).not.toBeNull());
      document.querySelector("[data-view='combined']").click();
      expect(document.querySelectorAll(".independent-chart")).toHaveLength(2);
      const panels = [...document.querySelectorAll(".combined-run-chart-host")];
      expect(panels).toHaveLength(2);
      expect(panels.map((panel) => panel.querySelectorAll(".chart-frame").length)).toEqual([1, 1]);
      for (const [index, panel] of panels.entries()) {
        panel.querySelector(".chart-frame").dispatchEvent(new window.KeyboardEvent("keydown", { key: "Home", bubbles: true }));
        const output = panel.querySelector("output").textContent;
        expect(output).toContain(index ? oosCurrency : isCurrency || "divisa no documentada");
        expect(output).toContain(index && oosClock === "UTC" || !index && isClock === "UTC" ? "UTC" : "reloj del servidor del bróker; desfase desconocido");
      }
    },
  ));

  it("uses balance sample clocks instead of a run UTC clock for separate charts", () => withShell(
    () => {
      const left = correctionRun("selected_is", "GBP", "UTC", "2024-01-01T23:00:00");
      const right = correctionRun("final_oos", "GBP", "UTC", "2024-01-02T23:00:00");
      for (const run of [left, right]) run.balance.clock = "broker_server_naive_unknown_offset";
      return vi.fn(() => Promise.resolve(new Response(JSON.stringify(correctionDetail(left, right)), { headers: { "Content-Type": "application/json" } })));
    },
    async (document, window) => {
      window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=s1");
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("[data-view='combined']")).not.toBeNull());
      document.querySelector("[data-view='combined']").click();
      const panels = [...document.querySelectorAll(".combined-run-chart-host")];
      expect(panels).toHaveLength(2);
      for (const panel of panels) {
        panel.querySelector(".chart-frame").dispatchEvent(new window.KeyboardEvent("keydown", { key: "Home", bubbles: true }));
        expect(panel.querySelector("output").textContent).toContain("reloj del servidor del bróker; desfase desconocido");
        expect(panel.querySelector("output").textContent).not.toContain(" UTC");
      }
    },
  ));

  it("W1 correction: matching evidenced GBP and UTC can share a combined chart", () => withShell(
    () => vi.fn(() => Promise.resolve(new Response(JSON.stringify(correctionDetail(
      correctionRun("selected_is", "GBP", "UTC", "2024-01-01T00:30:00Z"),
      correctionRun("final_oos", "GBP", "UTC", "2024-01-02T00:30:00Z"),
    )), { headers: { "Content-Type": "application/json" } }))),
    async (document, window) => {
      window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=s1");
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("[data-view='combined']")).not.toBeNull());
      document.querySelector("[data-view='combined']").click();
      expect(document.querySelectorAll(".independent-chart")).toHaveLength(0);
      expect(document.querySelectorAll(".combined-chart-host .chart-frame")).toHaveLength(1);
      const combinedChart = shellFake.charts.at(-1);
      expect(combinedChart.series.filter((series) => series.paneIndex === 0)).toHaveLength(2);
      expect(combinedChart.series.filter((series) => series.paneIndex === 1)).toHaveLength(2);
      expect(shellFake.markers.at(-1).list).toEqual([expect.objectContaining({ text: "Inicio OOS" })]);
      expect([...document.querySelectorAll("#resultado .chart-legend span")].slice(-2).map((node) => node.textContent)).toEqual(["Línea base de cada prueba", "Inicio OOS"]);
      expect(document.querySelector(".combined-chart-host .chart-pane-title").textContent).toContain("GBP");
      expect(document.querySelector(".combined-chart-host .chart-frame").getAttribute("aria-label")).toContain("UTC");
    },
  ));

  it("announces the catalogue wait on a visible live region and settles it on an empty result", () => {
    let release = () => {};
    return withShell(
      () => {
        const pending = new Promise((resolve) => { release = resolve; });
        return vi.fn(() => pending.then(() => new Response(JSON.stringify(EMPTY_CATALOGUE), { headers: { "Content-Type": "application/json" } })));
      },
      async (document) => {
        const status = document.querySelector("#status");
        const cards = document.querySelector("#cards");
        await vi.waitFor(() => expect(status.textContent).toBe("Cargando el catálogo de resultados…"));
        // The live region may not sit inside a hidden ancestor, or the announcement
        // is written somewhere nobody can see it.
        expect(status.closest("[hidden]")).toBeNull();
        expect(cards.getAttribute("aria-busy")).toBe("true");
        release();
        await vi.waitFor(() => expect(cards.hasAttribute("aria-busy")).toBe(false));
        expect(status.textContent).toBe("Sin coincidencias con estos filtros");
        expect(cards.querySelector(".catalogue-columns")).toBeNull();
        expect(cards.textContent).toContain("No hay estrategias para estos filtros.");
      },
    );
  });

  it("settles the catalogue wait on a failure without erasing the error text", () => withShell(
    () => vi.fn(() => Promise.reject(new Error("offline"))),
    async (document) => {
      const status = document.querySelector("#status");
      const cards = document.querySelector("#cards");
      await vi.waitFor(() => expect(status.textContent).toBe("No fue posible cargar el catálogo; la evidencia permanece sin mostrar."));
      expect(cards.hasAttribute("aria-busy")).toBe(false);
    },
  ));

  /* Catalogue and loading ergonomics (S5): retry, append-only "Cargar más", the
   * empty-state reset and the card's accessible name. */
  const pagedItem = (id, symbol, title) => ({ candidate_id: id, result_key: `operational:${id}`, source: { id: "operational", label: "Operacional" },
    strategy_id: title, display_name: title, symbol, timeframe: "H1", verdict: "approved", completed_at_utc: "2025-06-30T00:00:00Z",
    metrics: { total_net_profit: 10 }, mini_series: { available: false } });
  const jsonResponse = (payload) => new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } });
  const pagedCatalogue = (items, total) => ({ ...EMPTY_CATALOGUE, items, total, groups: [{ symbol: "EURUSD", timeframe: "H1" }, { symbol: "XAUUSD", timeframe: "H1" }], counters: { total, approved: total, rejected: 0 } });

  it("keeps the catalogue count beside the view control and identity in a disclosure", () => {
    const item = { ...pagedItem("row-one", "EURUSD", "One"), metrics: { total_trades: 3 } };
    return withShell(() => vi.fn(() => Promise.resolve(jsonResponse(pagedCatalogue([item], 1)))), async (document) => {
      await vi.waitFor(() => expect(document.querySelectorAll('.card')).toHaveLength(1));
      expect(document.querySelector('.catalogue-toolbar [data-catalogue-count]').textContent).toBe('1 evaluaciones coincidentes');
      expect(document.querySelector('#status').textContent).toBe('1 evaluaciones coincidentes');
      document.querySelector('[data-catalogue-view="table"]').click();
      const disclosure = document.querySelector('.catalogue-table .row-identity');
      expect(disclosure.open).toBe(false);
      expect(disclosure.textContent).toContain('Candidato: row-one');
      expect(disclosure.textContent).toContain('Fuente: Base operativa');
      disclosure.open = true;
      expect(disclosure.open).toBe(true);
      expect(document.querySelector('.catalogue-table caption').textContent).toContain('operaciones según MT5 · informe documentado');
      expect(document.querySelector('[data-label="Aperturas con evidencia de ciclo"]').textContent).toContain('No documentado');
    });
  });

  it("switches to a persisted sortable table without changing catalogue evidence or URL", () => {
    const items = [
      { ...pagedItem("one", "XAUUSD", "Zulu"), verdict: "rejected", metrics: { total_net_profit: -5, total_trades: 3 } },
      { ...pagedItem("two", "EURUSD", "Alpha"), verdict: "approved", metrics: { total_net_profit: 10, total_trades: 4 } },
      { ...pagedItem("three", "EURUSD", "Beta"), verdict: "positive_inconclusive", metrics: { total_net_profit: 10 } },
      { ...pagedItem("four", "GBPUSD", "Gamma"), verdict: null, metrics: {} },
    ];
    return withShell(() => vi.fn(() => Promise.resolve(jsonResponse(pagedCatalogue(items, 4)))), async (document, window) => {
      await vi.waitFor(() => expect(document.querySelectorAll('.card')).toHaveLength(4));
      const cards = [...document.querySelectorAll('.card')];
      const hrefs = cards.map(c => c.querySelector('.card-link').getAttribute('href'));
      const verdicts = cards.map(c => c.querySelector('.badge').textContent);
      const url = window.location.href;
      document.querySelector('[data-catalogue-view="table"]').click();
      expect(window.location.href).toBe(url);
      expect(window.localStorage.getItem('rtb-final-results-view')).toBe('table');
      expect(document.querySelector('[data-catalogue-view="table"]').getAttribute('aria-pressed')).toBe('true');
      const rows = () => [...document.querySelectorAll('.catalogue-table tbody tr')];
      expect(rows().map(r => r.querySelector('a').getAttribute('href'))).toEqual(hrefs);
      expect(rows().map(r => r.querySelector('.badge').textContent)).toEqual(verdicts);
      expect(rows()[3].textContent).toContain('No disponible');
      const sort = key => document.querySelector(`[data-catalogue-sort="${key}"]`).click();
      const names = () => rows().map(r => r.querySelector('a').textContent);
      sort('net'); expect(names()).toEqual(['Alpha', 'Beta', 'Zulu', 'Gamma']);
      sort('net'); expect(names()).toEqual(['Zulu', 'Alpha', 'Beta', 'Gamma']);
      sort('verdict'); expect(names()).toEqual(['Alpha', 'Beta', 'Zulu', 'Gamma']);
      sort('verdict'); expect(names()).toEqual(['Zulu', 'Beta', 'Alpha', 'Gamma']);
      sort('asset'); expect(names()).toEqual(['Alpha', 'Beta', 'Gamma', 'Zulu']);
      // Headers reuse the cards' exact metric labels; the opening count is shown but not sortable.
      const headers = [...document.querySelectorAll('.catalogue-table thead th')].map(th => th.textContent.trim());
      for (const label of ['Beneficio / DD', 'DD monetario (%)', 'Aperturas con evidencia de ciclo', 'Operaciones documentadas']) expect(headers).toContain(label);
      expect(headers).not.toContain('DD máx. %');
      expect([...document.querySelectorAll('.catalogue-table thead th')].find(th => th.textContent.trim() === 'Aperturas con evidencia de ciclo').querySelector('button')).toBeNull();
      document.querySelector('[data-catalogue-view="cards"]').click();
      expect(window.localStorage.getItem('rtb-final-results-view')).toBe('cards');
      // A storage failure does not undo the chosen view; it only stops remembering it.
      window.localStorage.setItem = () => { throw new Error('storage disabled'); };
      document.querySelector('[data-catalogue-view="table"]').click();
      expect(document.querySelector('[data-catalogue-view="table"]').getAttribute('aria-pressed')).toBe('true');
      expect(document.querySelector('#catalogue-table').hidden).toBe(false);
    });
  });

  it.each([[1, 1, 'Orden aplicado a la 1 evaluación cargada de 1'], [2, 60, 'Orden aplicado a las 2 evaluaciones cargadas de 60; carga más para incluir el resto']])('shows active sort coverage and restores API order (%s of %s)', (count, total, note) => {
    const items = [pagedItem('one', 'EURUSD', 'Zulu'), pagedItem('two', 'EURUSD', 'Alpha')].slice(0, count);
    return withShell(() => vi.fn(() => Promise.resolve(jsonResponse(pagedCatalogue(items, total)))), async (document) => {
      await vi.waitFor(() => expect(document.querySelectorAll('.card')).toHaveLength(count));
      document.querySelector('[data-catalogue-view="table"]').click();
      expect(document.querySelector('.catalogue-sort-note')).toBeNull();
      document.querySelector('[data-catalogue-sort="strategy"]').click();
      expect(document.querySelector('.catalogue-sort-note').textContent).toContain(note);
      document.querySelector('[data-catalogue-reset]').click();
      expect(document.querySelector('.catalogue-sort-note')).toBeNull();
      expect([...document.querySelectorAll('.catalogue-table tbody th a')].map(a => a.textContent)).toEqual(items.map(i => i.display_name));
      expect(document.activeElement).toBe(document.querySelector('[data-catalogue-sort="strategy"]'));
    });
  });

  it('preserves card count qualifiers and candidate identities in the semantic table', () => {
    const items = [{ ...pagedItem('one', 'EURUSD', 'Same'), metrics: { total_trades: 3 } }, pagedItem('two', 'EURUSD', 'Same')];
    return withShell(() => vi.fn(() => Promise.resolve(jsonResponse(pagedCatalogue(items, 2)))), async (document) => {
      await vi.waitFor(() => expect(document.querySelectorAll('.card')).toHaveLength(2));
      const qualifiers = [...document.querySelectorAll('.card .documented-count-qualifier')].map(el => el.textContent);
      document.querySelector('[data-catalogue-view="table"]').click();
      const table = document.querySelector('.catalogue-table');
      expect(table.getAttribute('role')).toBe('table');
      expect([...table.querySelectorAll('thead, tbody')].map(el => el.getAttribute('role'))).toEqual(['rowgroup', 'rowgroup']);
      expect([...table.querySelectorAll('tr')].every(el => el.getAttribute('role') === 'row')).toBe(true);
      expect([...table.querySelectorAll('thead th')].every(el => el.getAttribute('role') === 'columnheader')).toBe(true);
      const rows = [...table.querySelectorAll('tbody tr')];
      rows.forEach((row, i) => {
        expect(row.querySelector('th').getAttribute('role')).toBe('rowheader');
        expect(row.querySelector('th').textContent).toContain(items[i].candidate_id);
        expect([...row.querySelectorAll('td')].every(el => el.getAttribute('role') === 'cell')).toBe(true);
        // The standard qualifier is stated once in the caption; any other qualifier stays on its row.
        const cell = row.querySelector('[data-label="Operaciones documentadas"]').textContent;
        if (qualifiers[i] === 'operaciones según MT5 · informe documentado') {
          expect(document.querySelector('.catalogue-table caption').textContent).toContain(qualifiers[i]);
          expect(cell).not.toContain(qualifiers[i]);
        } else expect(cell).toContain(qualifiers[i]);
      });
      const nonsortable = [...table.querySelectorAll('thead th')].filter(el => !el.querySelector('button'));
      expect(nonsortable.every(el => el.querySelector('.catalogue-mobile-sr-only'))).toBe(true);
    });
  });

  it("sorts nonnumeric net values last in either direction and displays their absence", () => {
    const items = [{ ...pagedItem("bad", "EURUSD", "Bad"), metrics: { total_net_profit: "100" } }, pagedItem("good", "EURUSD", "Good")];
    return withShell(() => vi.fn(() => Promise.resolve(jsonResponse(pagedCatalogue(items, 2)))), async (document) => {
      await vi.waitFor(() => expect(document.querySelectorAll(".card")).toHaveLength(2));
      const absence = document.querySelector(".card .metric").textContent;
      document.querySelector('[data-catalogue-view="table"]').click();
      for (let i = 0; i < 2; i++) {
        document.querySelector('[data-catalogue-sort="net"]').click();
        const rows = [...document.querySelectorAll('.catalogue-table tbody tr')];
        expect(rows.map(row => row.querySelector('a').textContent)).toEqual(["Good", "Bad"]);
        expect(rows[1].querySelector('[data-label="Beneficio neto OOS"]').textContent).toBe(absence);
      }
    });
  });

  it("focuses the newly appended table row", () => withShell(
    () => vi.fn(url => Promise.resolve(jsonResponse(new URL(String(url), "https://example.invalid").searchParams.get("offset") === "0" ? pagedCatalogue([pagedItem("one", "EURUSD", "One")], 2) : pagedCatalogue([pagedItem("two", "EURUSD", "Two")], 2)))),
    async (document) => {
      await vi.waitFor(() => expect(document.querySelectorAll('.card')).toHaveLength(1));
      document.querySelector('[data-catalogue-view="table"]').click();
      document.querySelector('#more').click();
      await vi.waitFor(() => expect(document.querySelectorAll('.catalogue-table tbody tr')).toHaveLength(2));
      expect(document.activeElement).toBe(document.querySelectorAll('.catalogue-table tbody tr')[1].querySelector('a'));
    },
  ));

  it("renders cards when the cached shell lacks the table", () => withShell(
    () => { document.querySelector('#catalogue-table').remove(); return vi.fn(() => Promise.resolve(jsonResponse(pagedCatalogue([pagedItem('one', 'EURUSD', 'One')], 1)))); },
    async (document) => {
      await vi.waitFor(() => expect(document.querySelectorAll('.card')).toHaveLength(1));
      expect(document.querySelector('#status').textContent).not.toContain('No fue posible cargar');
      expect(document.querySelector('#cards').hidden).toBe(false);
    },
  ));

  it("distinguishes all four catalogue verdicts by class and text", () => {
    const cases = [["approved", "Aprobada para demo"], ["rejected", "Rechazada para demo"], ["positive_inconclusive", "Positivo no concluyente"], [null, "Veredicto no documentado"]];
    const items = cases.map(([verdict], index) => ({ ...pagedItem(`v${index}`, "EURUSD", `Strategy ${index}`), verdict }));
    return withShell(() => vi.fn(() => Promise.resolve(jsonResponse(pagedCatalogue(items, items.length)))), async (document) => {
      await vi.waitFor(() => expect(document.querySelectorAll(".card .badge")).toHaveLength(4));
      const badges = [...document.querySelectorAll(".card .badge")];
      cases.forEach(([verdict, text], index) => {
        expect(badges[index].textContent).toBe(text);
        expect(badges[index].classList.contains(`verdict-${verdict || "undocumented"}`)).toBe(true);
      });
    });
  });

  it("offers Reintentar after a catalogue failure and re-issues the same request", () => {
    const urls = [];
    return withShell(
      () => vi.fn((url) => {
        urls.push(String(url));
        return urls.length === 1 ? Promise.reject(new Error("offline")) : Promise.resolve(jsonResponse(pagedCatalogue([pagedItem("c1", "EURUSD", "Estrategia uno")], 1)));
      }),
      async (document) => {
        await vi.waitFor(() => expect(document.querySelector("#status").textContent).toBe("No fue posible cargar el catálogo; la evidencia permanece sin mostrar."));
        const retry = document.querySelector("#retry");
        expect(retry.textContent).toBe("Reintentar");
        expect(retry.hidden).toBe(false);
        retry.click();
        await vi.waitFor(() => expect(document.querySelector("#cards .card")).not.toBeNull());
        expect(urls).toHaveLength(2);
        expect(urls[1]).toBe(urls[0]);
        expect(document.querySelector("#retry")?.hidden ?? true).toBe(true);
      },
    );
  });

  it("offers Reintentar after a detail failure and re-requests the same detail", () => {
    const urls = [];
    return withShell(
      () => vi.fn((url) => {
        urls.push(String(url));
        return Promise.resolve(jsonResponse(EMPTY_CATALOGUE));
      }),
      async (document, window) => {
        await vi.waitFor(() => expect(urls).toHaveLength(1));
        let detailCalls = 0;
        globalThis.fetch.mockImplementation((url) => {
          urls.push(String(url));
          detailCalls += 1;
          return Promise.resolve(new Response("{}", { status: 500 }));
        });
        window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=cand-9");
        window.dispatchEvent(new window.PopStateEvent("popstate"));
        await vi.waitFor(() => expect(document.querySelector("#status").textContent).toBe("No fue posible cargar este informe; la evaluación solicitada no está disponible."));
        const retry = document.querySelector("#retry");
        expect(retry.textContent).toBe("Reintentar");
        retry.click();
        await vi.waitFor(() => expect(detailCalls).toBe(2));
        expect(urls[urls.length - 1]).toBe(urls[urls.length - 2]);
        // The second failure settles on the same surface and offers the retry again.
        await vi.waitFor(() => expect(document.querySelector("#retry").hidden).toBe(false));
      },
    );
  });

  it("appends 'Cargar más' results without rebuilding the cards already on screen", () => withShell(
    () => vi.fn((url) => {
      const offset = new URL(String(url), "https://example.invalid").searchParams.get("offset");
      return Promise.resolve(jsonResponse(offset === "0"
        ? pagedCatalogue([pagedItem("c1", "EURUSD", "Estrategia uno"), pagedItem("c2", "XAUUSD", "Estrategia dos")], 3)
        : pagedCatalogue([pagedItem("c3", "EURUSD", "Estrategia tres")], 3)));
    }),
    async (document) => {
      await vi.waitFor(() => expect(document.querySelectorAll("#cards .card")).toHaveLength(2));
      const firstCard = document.querySelector("#cards .card");
      const firstChart = firstCard.querySelector(".mini-chart-host");
      firstChart.dataset.probe = "kept";
      const eurSection = document.querySelector("#cards .group");
      document.querySelector("#more").click();
      await vi.waitFor(() => expect(document.querySelectorAll("#cards .card")).toHaveLength(3));
      expect(document.querySelector("#cards .card")).toBe(firstCard);
      expect(firstCard.querySelector(".mini-chart-host")).toBe(firstChart);
      expect(firstChart.dataset.probe).toBe("kept");
      expect(document.querySelector("#cards .group")).toBe(eurSection);
      // The new EURUSD card merges into the existing EURUSD section, not a duplicate one.
      expect(document.querySelectorAll("#cards .group")).toHaveLength(2);
      expect(eurSection.querySelectorAll(".card")).toHaveLength(2);
      expect(eurSection.querySelector(".group-heading").textContent).toContain("2 mostradas");
      const newCard = eurSection.querySelectorAll(".card")[1];
      expect(document.activeElement).toBe(newCard.querySelector("h3 a"));
      expect(document.querySelector("#more").hidden).toBe(true);
    },
  ));

  it("still re-renders the whole catalogue on a new filter query", () => withShell(
    () => vi.fn(() => Promise.resolve(jsonResponse(pagedCatalogue([pagedItem("c1", "EURUSD", "Estrategia uno")], 1)))),
    async (document, window) => {
      await vi.waitFor(() => expect(document.querySelector("#cards .card")).not.toBeNull());
      const firstCard = document.querySelector("#cards .card");
      document.querySelector("#filters").dispatchEvent(new window.Event("submit", { cancelable: true }));
      await vi.waitFor(() => expect(document.querySelector("#cards .card")).not.toBe(firstCard));
      expect(document.querySelectorAll("#cards .card")).toHaveLength(1);
    },
  ));

  it("offers Limpiar filtros in the empty state and reloads like the reset button", () => {
    const urls = [];
    return withShell(
      () => vi.fn((url) => { urls.push(String(url)); return Promise.resolve(jsonResponse(EMPTY_CATALOGUE)); }),
      async (document, window) => {
        window.history.pushState(null, "", "/reports/final-results.html?search=ema");
        window.dispatchEvent(new window.PopStateEvent("popstate"));
        await vi.waitFor(() => expect(document.querySelector("#cards .catalogue-empty")).not.toBeNull());
        expect(urls[urls.length - 1]).toContain("search=ema");
        const button = [...document.querySelectorAll("#cards button")].find((node) => node.textContent === "Limpiar filtros");
        expect(button).not.toBeUndefined();
        expect(button.type).toBe("button");
        document.querySelector("#filters").elements.search.value = "ema";
        button.click();
        await vi.waitFor(() => expect(urls[urls.length - 1]).not.toContain("search="));
        expect(document.querySelector("#filters").elements.search.value).toBe("");
        expect(window.location.search).toBe("");
      },
    );
  });

  it("names each catalogue card by its visible title through aria-labelledby", () => withShell(
    () => vi.fn(() => Promise.resolve(jsonResponse(pagedCatalogue([pagedItem("c1", "EURUSD", "Estrategia uno"), pagedItem("c2", "EURUSD", "Estrategia dos")], 2)))),
    async (document) => {
      await vi.waitFor(() => expect(document.querySelectorAll("#cards .card")).toHaveLength(2));
      const ids = new Set();
      document.querySelectorAll("#cards .card").forEach((card) => {
        expect(card.hasAttribute("aria-label")).toBe(false);
        const heading = document.getElementById(card.getAttribute("aria-labelledby"));
        expect(heading).toBe(card.querySelector("h3"));
        expect(heading.textContent).toMatch(/Estrategia/);
        ids.add(heading.id);
      });
      expect(ids.size).toBe(2);
    },
  ));

  describe("T7 catalogue cards, toolbar, tiles and coverage callout", () => {
    const opening = (value) => ({ status: "available", value, role: "final_oos", candidate_id: "c1", run_identity: "synthetic-run", count_basis: "opening_position_lifecycles" });
    const richItem = () => ({ ...pagedItem("c1", "EURUSD", "Estrategia uno"), metrics: { total_net_profit: 10, return_to_max_drawdown: 2.5, max_drawdown_percent: 3.2, max_drawdown: 40, total_trades: 12 }, opened_operations: opening(7) });
    const serve = (items, extra = {}) => () => vi.fn(() => Promise.resolve(jsonResponse({ ...pagedCatalogue(items, items.length), ...extra })));

    it("gives each card the stored verdict badge, asset eyebrow, opening and documented KPIs, mini chart, source and date", () => withShell(serve([richItem()]), async (document) => {
      await vi.waitFor(() => expect(document.querySelector("#cards .card")).not.toBeNull());
      const card = document.querySelector("#cards .card");
      expect(card.querySelector(".card-eyebrow").textContent).toBe("EURUSD · H1");
      expect(card.querySelector(".card-verdict .badge.approved").textContent).toBe("Aprobada para demo");
      expect([...card.querySelectorAll(".card-stats > div dt")].map((node) => node.textContent)).toEqual([
        "Beneficio neto · OOS final", "Beneficio / DD monetario máx.", "DD del evento de DD monetario máximo", "Aperturas con evidencia de ciclo", "Operaciones documentadas"]);
      const values = [...card.querySelectorAll(".card-stats > div dd")].map((node) => node.textContent);
      expect(values[0]).toBe('10,00 n/d');
      expect(values[1]).toBe(`${formatSpanishNumber(2.5)} ×`);
      expect(values[2]).toContain(`${formatSpanishNumber(3.2)} %`);
      expect(values[3]).toBe("7");
      expect(card.querySelector("[data-summary-field='documented_operation_count'] dd > span").textContent).toBe("12");
      expect(card.querySelector(".card-stats .metric").textContent).toBe("10,00 n/d");
      expect(card.querySelector(".card-middle .mini-chart-host")).not.toBeNull();
      expect(card.querySelector(".card-source").textContent).toBe("Fuente: Base operativa");
      expect(card.querySelector(".card-sub").textContent).toBe("Evaluada 30 jun 2025");
      expect(card.querySelector(".card-bottom .card-link").textContent).toContain("Ver informe");
      expect(card.outerHTML).not.toMatch(/\sstyle=/);
    }));

    it.each([7, 0, undefined, null, -1, 2.5, "7", true, 2 ** 53])("renders only catalogue metrics.total_trades as the documented count (%s)", (value) => withShell(
      serve([{ ...richItem(),
        // Same metrics shape asserted by the real catalogue API test at
        // backend/tests/test_api_final_results_report.py:274-292; not a new backend field.
        metrics: { total_net_profit: -25, return_to_max_drawdown: null, max_drawdown: 0,
          max_drawdown_percent: null, profit_factor: null, total_trades: value },
        significance: { trade_count: 99 }, by_side: { long: { trade_count: 40 }, short: { trade_count: 59 } },
      }]), async (document) => {
        await vi.waitFor(() => expect(document.querySelector("#cards .card")).not.toBeNull());
        const card = document.querySelector("#cards .card"), tile = card.querySelector("[data-summary-field='documented_operation_count']");
        expect(tile, "catalogue must expose the documented trade count separately").not.toBeNull();
        expect(tile.querySelector(".summary-source")).toBeNull();
        expect(tile.querySelector("dt").textContent).toBe("Operaciones documentadas");
        const available = Number.isSafeInteger(value) && value >= 0;
        expect(tile.querySelector("dd > span").textContent).toBe(available ? formatSpanishNumber(value) : "No documentado");
        expect(tile.querySelector("dd small").textContent).toBe(available ? "operaciones según MT5 · informe documentado" : "No documentado: el informe no declara un conteo de operaciones.");
        expect(tile.previousElementSibling.querySelector("dt").textContent).toBe("Aperturas con evidencia de ciclo");
        expect(tile.previousElementSibling.querySelector("dd").textContent).toBe("7");
        expect(card.querySelector(".card-source").textContent).toBe("Fuente: Base operativa");
      },
    ));

    it("escapes the display name when rendering a catalogue card with documented operations", () => withShell(
      serve([{ ...richItem(), display_name: "<script>window.pwned=1</script>" }]), async (document, window) => {
        await vi.waitFor(() => expect(document.querySelector("#cards .card")).not.toBeNull());
        const card = document.querySelector("#cards .card");
        expect(card.querySelector("[data-summary-field='documented_operation_count'] dd > span").textContent).toBe("12");
        expect(card.querySelector("h3 a").textContent).toBe("<script>window.pwned=1</script>");
        expect(card.querySelector("script")).toBeNull();
        expect(window.pwned).toBeUndefined();
        expect(card.outerHTML).not.toMatch(/\sstyle=/);
      },
    ));

    it("keeps the catalogue's missing values on their existing wording", () => withShell(serve([{ ...pagedItem("c2", "EURUSD", "Sin datos"), metrics: {} }]), async (document) => {
      await vi.waitFor(() => expect(document.querySelector("#cards .card")).not.toBeNull());
      const values = [...document.querySelectorAll("#cards .card-stats > div dd")].map((node) => node.textContent);
      expect(values[0]).toBe("No disponible");
      expect(values[1]).toBe("No disponible");
      expect(values[3]).toBe("No documentado");
    }));

    it("shows a verdict only when the card data carries one", () => withShell(serve([{ ...pagedItem("c3", "EURUSD", "Sin veredicto"), verdict: undefined }, { ...pagedItem("c4", "EURUSD", "Rechazada"), verdict: "rejected" }]), async (document) => {
      await vi.waitFor(() => expect(document.querySelectorAll("#cards .card")).toHaveLength(2));
      const badges = [...document.querySelectorAll("#cards .card-verdict .badge")];
      expect(badges.map((node) => node.textContent)).toEqual(["Veredicto no documentado", "Rechazada para demo"]);
      expect(badges[0].classList.contains("approved") || badges[0].classList.contains("rejected")).toBe(false);
    }));

    it("renders hostile display names, assets and sources as text in the card", () => withShell(
      serve([{ ...pagedItem("c5", "<img src=x onerror=alert(1)>", "<script>window.pwned=1</script>"), source: { id: "custom", label: "<b>origen</b>" } }]),
      async (document, window) => {
        await vi.waitFor(() => expect(document.querySelector("#cards .card")).not.toBeNull());
        const card = document.querySelector("#cards .card");
        expect(card.querySelector("script, img, b")).toBeNull();
        expect(card.querySelector("h3 a").textContent).toBe("<script>window.pwned=1</script>");
        expect(card.querySelector(".card-eyebrow").textContent).toContain("<img src=x onerror=alert(1)>");
        expect(card.querySelector(".card-source").textContent).toBe("Fuente: <b>origen</b>");
        expect(window.pwned).toBeUndefined();
      },
    ));

    it("renders the counters as KPI tiles and unavailable sources as callouts", () => withShell(
      serve([richItem()], { counters: { total: 3, approved: 2, rejected: 1 }, source_coverage: [
        { source_id: "operational", label: "Operacional", available: true, count: 3, schema: 64, cause: null },
        { source_id: "pilot-9", label: "Piloto 9", available: false, count: 0, schema: null, cause: "missing" }] }),
      async (document) => {
        await vi.waitFor(() => expect(document.querySelector("#cards .card")).not.toBeNull());
        const tiles = [...document.querySelectorAll("#counters .kpi-tile")];
        expect(tiles.map((tile) => [tile.querySelector("b").textContent, tile.querySelector("span").textContent])).toEqual([
          ["3", "evaluaciones"], ["2", "aprobadas para demo"], ["1", "rechazadas para demo"]]);
        const warning = document.querySelector("#coverage .coverage-item.unavailable");
        expect(warning.classList.contains("callout")).toBe(true);
        expect(warning.getAttribute("role")).toBe("note");
        expect(warning.textContent).toContain("No disponible · missing");
        expect(document.querySelector("#coverage .coverage-item.available").classList.contains("callout")).toBe(false);
        expect(document.querySelector("#coverage-note").textContent).toContain("Cobertura parcial");
      },
    ));

    it("labels the toolbar reset like the empty-state action in the served markup and keeps it a reset button", () => {
      const html = readFileSync(`${process.cwd()}/report/final-results/index.html`, "utf8");
      const button = new JSDOM(html).window.document.querySelector('#filters button[type="reset"]');
      expect(button.textContent).toBe("Limpiar filtros");
    });

    it("adds the same card structure to cards appended by Cargar más", () => withShell(
      () => vi.fn((url) => Promise.resolve(jsonResponse(new URL(String(url), "https://example.invalid").searchParams.get("offset") === "0"
        ? pagedCatalogue([richItem()], 2) : pagedCatalogue([{ ...richItem(), candidate_id: "c9", result_key: "operational:c9", display_name: "Nueva" }], 2)))),
      async (document) => {
        await vi.waitFor(() => expect(document.querySelectorAll("#cards .card")).toHaveLength(1));
        document.querySelector("#more").click();
        await vi.waitFor(() => expect(document.querySelectorAll("#cards .card")).toHaveLength(2));
        const added = document.querySelectorAll("#cards .card")[1];
        expect(added.querySelector(".card-eyebrow").textContent).toBe("EURUSD · H1");
        expect(added.querySelectorAll(".card-stats > div")).toHaveLength(5);
        expect(added.querySelector("[data-summary-field='documented_operation_count'] dd > span").textContent).toBe("12");
        expect(added.querySelector(".card-source")).not.toBeNull();
      },
    ));
  });

  describe("F4 verdict badge: detail and catalogue share one rule", () => {
    const detailFor = (verdict) => ({ identity: { symbol: "EURUSD", timeframe: "H1", strategy_id: "20260101-eurusd-h1-episode-001" }, source: OPERATIONAL_SOURCE, ...(verdict === undefined ? {} : { verdict }), recorded_reason: null, campaign_spec: null, recorded_summary: null, journey: [], limitations: [], final_oos: null, selected_is: null, exploratory_is: null });
    const catalogueBadge = (verdict) => withShell(
      () => vi.fn(() => Promise.resolve(jsonResponse(pagedCatalogue([{ ...pagedItem("c1", "EURUSD", "Una"), verdict }], 1)))),
      async (document) => {
        await vi.waitFor(() => expect(document.querySelector("#cards .card-verdict .badge")).not.toBeNull());
        const node = document.querySelector("#cards .card-verdict .badge");
        return { text: node.textContent, className: node.className };
      },
    );
    const detailBadge = (verdict) => withShell(
      () => vi.fn((url) => Promise.resolve(jsonResponse(String(url).includes("/sources/") ? detailFor(verdict) : EMPTY_CATALOGUE))),
      async (document, window) => {
        window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=cand-1");
        window.dispatchEvent(new window.PopStateEvent("popstate"));
        await vi.waitFor(() => expect(document.querySelector("#detail .detail-head .badge")).not.toBeNull());
        const node = document.querySelector("#detail .detail-head .badge");
        return { text: node.textContent, className: node.className };
      },
    );

    it.each([
      ["approved", "Aprobada para demo", "badge approved verdict-approved"],
      ["rejected", "Rechazada para demo", "badge rejected verdict-rejected"],
      [undefined, "Veredicto no documentado", "badge verdict-undocumented"],
      [null, "Veredicto no documentado", "badge verdict-undocumented"],
      ["pending", "Veredicto no documentado", "badge verdict-undocumented"],
    ])("S42: verdict %s reads the same in the detail header and the catalogue card", async (verdict, text, className) => {
      const detail = await detailBadge(verdict);
      expect(detail).toEqual({ text, className });
      expect(await catalogueBadge(verdict)).toEqual(detail);
    });
  });

  describe("F5 recorded summary verdict row follows the badge rule", () => {
    const recordedVerdictRow = (recordedVerdict, hasKey = true) => withShell(
      () => vi.fn((url) => Promise.resolve(jsonResponse(String(url).includes("/sources/")
        ? { identity: { symbol: "EURUSD", timeframe: "H1", strategy_id: "20260101-eurusd-h1-episode-001" }, source: OPERATIONAL_SOURCE, verdict: "rejected", recorded_reason: null, campaign_spec: null, recorded_summary: { ...(hasKey ? { verdict: recordedVerdict } : {}), metrics: {} }, journey: [], limitations: [], final_oos: null, selected_is: null, exploratory_is: null }
        : EMPTY_CATALOGUE))),
      async (document, window) => {
        window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=cand-1");
        window.dispatchEvent(new window.PopStateEvent("popstate"));
        await vi.waitFor(() => expect(document.querySelector("#detail .recorded-summary")).not.toBeNull());
        const row = [...document.querySelectorAll("#detail .recorded-summary dl > div")].find((node) => node.querySelector("dt").textContent === "Veredicto");
        return row.querySelector("dd").textContent;
      },
    );

    it.each([
      ["approved", true, "Aprobada para demo"],
      ["rejected", true, "Rechazada para demo"],
      [undefined, false, "Veredicto no documentado"],
      [null, true, "Veredicto no documentado"],
      ["pending", true, "Veredicto no documentado"],
    ])("S49: recorded verdict %s (key present: %s) reads the badge text", async (verdict, hasKey, text) => {
      expect(await recordedVerdictRow(verdict, hasKey)).toBe(text);
    });
  });

  it("keeps a detail-to-detail wait visible and hands the surface to the newest route", () => {
    const detailPayload = (source) => ({ identity: { symbol: "EURUSD", timeframe: "H1", strategy_id: "20260101-eurusd-h1-episode-001" }, source, verdict: "rejected", recorded_reason: null, campaign_spec: null, recorded_summary: null, journey: [], limitations: [], final_oos: null, selected_is: null, exploratory_is: null });
    const releases = [];
    let detailCalls = 0;
    return withShell(
      () => vi.fn((url) => {
        if (!String(url).includes("/sources/")) {
          return Promise.resolve(new Response(JSON.stringify(EMPTY_CATALOGUE), { headers: { "Content-Type": "application/json" } }));
        }
        detailCalls += 1;
        if (detailCalls === 1) {
          return Promise.resolve(new Response(JSON.stringify(detailPayload(OPERATIONAL_SOURCE)), { headers: { "Content-Type": "application/json" } }));
        }
        return new Promise((resolve) => { releases.push((outcome) => resolve(outcome === "ok" ? new Response(JSON.stringify(detailPayload(PILOT_SOURCE)), { status: 200, headers: { "Content-Type": "application/json" } }) : new Response("{}", { status: 500, headers: { "Content-Type": "application/json" } }))); });
      }),
      async (document, window) => {
        const status = document.querySelector("#status");
        const navigate = (candidateId) => {
          window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${candidateId}`);
          window.dispatchEvent(new window.PopStateEvent("popstate"));
        };
        navigate("cand-1");
        await vi.waitFor(() => expect(document.querySelector("#detail h1")).not.toBeNull());
        expect(document.querySelector("#catalogue").hidden).toBe(true);
        // A second detail navigation: the wait must live on a node the detail view
        // does not hide, which is what the catalogue-owned status region was not.
        navigate("cand-2");
        await vi.waitFor(() => expect(status.textContent).toBe("Cargando el informe de estrategia…"));
        expect(status.closest("[hidden]")).toBeNull();
        expect(document.querySelector("#detail").getAttribute("aria-busy")).toBe("true");
        navigate("cand-3");
        await vi.waitFor(() => expect(releases).toHaveLength(2));
        // The earlier detail request settles late: it must neither render nor clear
        // the newer route's wait.
        releases[0]("ok");
        await new Promise((resolve) => setTimeout(resolve, 0));
        expect(status.textContent).toBe("Cargando el informe de estrategia…");
        expect(document.querySelector("#detail").getAttribute("aria-busy")).toBe("true");
        expect(document.querySelector("#detail").textContent).not.toContain("pilot");
        // The newest request fails: the failure is announced where it can be seen.
        releases[1]("fail");
        await vi.waitFor(() => expect(status.textContent).toBe("No fue posible cargar este informe; la evaluación solicitada no está disponible."));
        expect(status.closest("[hidden]")).toBeNull();
        expect(document.querySelector("#detail").hasAttribute("aria-busy")).toBe(false);
        expect(document.querySelector("#detail").textContent).toContain("La evaluación solicitada no está disponible.");
      },
    );
  });

  it("ignores an older catalogue failure while a newer filter request is pending", () => {
    const releases = [];
    return withShell(
      () => vi.fn(() => new Promise((resolve) => {
        releases.push((outcome) => resolve(outcome === "ok"
          ? new Response(JSON.stringify(EMPTY_CATALOGUE), { status: 200, headers: { "Content-Type": "application/json" } })
          : new Response("{}", { status: 500, headers: { "Content-Type": "application/json" } })));
      })),
      async (document, window) => {
        const status = document.querySelector("#status");
        const cards = document.querySelector("#cards");
        await vi.waitFor(() => expect(status.textContent).toBe("Cargando el catálogo de resultados…"));
        window.history.pushState(null, "", "/reports/final-results.html?search=ema");
        window.dispatchEvent(new window.PopStateEvent("popstate"));
        await vi.waitFor(() => expect(releases).toHaveLength(2));
        // The older request fails first: the newer wait must survive it untouched.
        releases[0]("fail");
        await new Promise((resolve) => setTimeout(resolve, 0));
        expect(status.textContent).toBe("Cargando el catálogo de resultados…");
        expect(cards.getAttribute("aria-busy")).toBe("true");
        // The newer request succeeds: its outcome is the one that settles the view.
        releases[1]("ok");
        await vi.waitFor(() => expect(status.textContent).toBe("Sin coincidencias con estos filtros"));
        expect(cards.hasAttribute("aria-busy")).toBe(false);
      },
    );
  });

  /* Requested-route ownership: the catalogue section stays on screen while a detail
   * route is fetched, so an abandoned catalogue request must not be able to announce
   * over the detail's wait, mark anything busy or render. Both stale outcomes are
   * exercised through independently controlled deferred requests. */
  it.each([["ok"], ["fail"]])("ignores an abandoned catalogue settle while the detail route is pending (%s)", (outcome) => {
    const releases = [];
    return withShell(
      () => vi.fn((url) => {
        if (String(url).includes("/sources/")) {
          return new Promise((resolve) => releases.push(() => resolve(new Response(JSON.stringify(routeDetailPayload(PILOT_SOURCE)), { status: 200, headers: { "Content-Type": "application/json" } }))));
        }
        return new Promise((resolve) => releases.push(() => resolve(outcome === "ok"
          ? new Response(JSON.stringify(EMPTY_CATALOGUE), { status: 200, headers: { "Content-Type": "application/json" } })
          : new Response("{}", { status: 500, headers: { "Content-Type": "application/json" } }))));
      }),
      async (document, window) => {
        const status = document.querySelector("#status");
        const detail = document.querySelector("#detail");
        await vi.waitFor(() => expect(status.textContent).toBe("Cargando el catálogo de resultados…"));
        window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=cand-2");
        window.dispatchEvent(new window.PopStateEvent("popstate"));
        await vi.waitFor(() => expect(status.textContent).toBe("Cargando el informe de estrategia…"));
        // The catalogue's DOM is still visible, which is exactly what made visibility
        // the wrong ownership test.
        expect(document.querySelector("#catalogue").hidden).toBe(false);
        releases[0]();
        await new Promise((resolve) => setTimeout(resolve, 0));
        expect(window.location.search).toContain("candidate=cand-2");
        expect(status.textContent).toBe("Cargando el informe de estrategia…");
        expect(detail.getAttribute("aria-busy")).toBe("true");
        expect(document.querySelector("#counters").textContent).toBe("");
        // The requested route's own outcome is the one that lands.
        releases[1]();
        await vi.waitFor(() => expect(document.querySelector("#detail h1")).not.toBeNull());
        expect(detail.hasAttribute("aria-busy")).toBe(false);
        expect(status.textContent).toBe("");
        expect(detail.textContent).toContain("Piloto 77");
      },
    );
  });

  /* Going back to a cached detail abandons the request that was in flight, before
   * the early return can skip the invalidation: the cached content is retained and
   * the abandoned request settles into nothing. */
  it.each([["ok"], ["fail"]])("retains the cached detail when an abandoned request settles later (%s)", (outcome) => {
    const releases = [];
    let detailCalls = 0;
    return withShell(
      () => vi.fn((url) => {
        if (!String(url).includes("/sources/")) {
          return Promise.resolve(new Response(JSON.stringify(EMPTY_CATALOGUE), { status: 200, headers: { "Content-Type": "application/json" } }));
        }
        detailCalls += 1;
        if (detailCalls === 1) {
          return Promise.resolve(new Response(JSON.stringify(routeDetailPayload(OPERATIONAL_SOURCE)), { status: 200, headers: { "Content-Type": "application/json" } }));
        }
        return new Promise((resolve) => releases.push(() => resolve(outcome === "ok"
          ? new Response(JSON.stringify(routeDetailPayload(PILOT_SOURCE)), { status: 200, headers: { "Content-Type": "application/json" } })
          : new Response("{}", { status: 500, headers: { "Content-Type": "application/json" } }))));
      }),
      async (document, window) => {
        const status = document.querySelector("#status");
        const detail = document.querySelector("#detail");
        const navigate = (candidateId) => {
          window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${candidateId}`);
          window.dispatchEvent(new window.PopStateEvent("popstate"));
        };
        navigate("cand-1");
        await vi.waitFor(() => expect(detail.textContent).toContain("Base operativa"));
        navigate("cand-2");
        await vi.waitFor(() => expect(status.textContent).toBe("Cargando el informe de estrategia…"));
        expect(detail.getAttribute("aria-busy")).toBe("true");
        // Back to the cached detail: the abandoned wait is cleared and the content
        // the route asks for is kept.
        navigate("cand-1");
        await vi.waitFor(() => expect(detail.hasAttribute("aria-busy")).toBe(false));
        expect(status.textContent).toBe("");
        expect(detail.textContent).toContain("Base operativa");
        releases[0]();
        await new Promise((resolve) => setTimeout(resolve, 0));
        expect(window.location.search).toContain("candidate=cand-1");
        expect(detail.textContent).toContain("Base operativa");
        expect(detail.textContent).not.toContain("Piloto 77");
        expect(detail.textContent).not.toContain("Resultado final no disponible");
        expect(detail.hasAttribute("aria-busy")).toBe(false);
        expect(status.textContent).toBe("");
      },
    );
  });

  it("keeps mini-chart tooltips hidden until keyboard inspection without replacing the parent link", () => withDom((document, window) => {
    const link = document.createElement("a");
    link.href = "#candidate";
    const host = document.getElementById("host");
    link.append(host);
    document.body.append(link);
    renderMiniChart(host, chartRun());
    const chart = host.querySelector("svg");
    expect(host.querySelector("output").hidden).toBe(true);
    expect(chart.getAttribute("tabindex")).toBe("0");
    chart.dispatchEvent(new window.KeyboardEvent("keydown", { key: "End", bubbles: true }));
    expect(host.querySelector("output").hidden).toBe(false);
    expect(host.querySelector("output").textContent).toContain("05/01/2024");
    expect(link.getAttribute("href")).toBe("#candidate");
  }));

  it("uses reported calendar components for historical labels independent of host timezone", () => withFakeDom((document, window, fake) => {
    const raw = "2026-08-03 23:58:59";
    expect(reportedCalendarDate(raw)).toBe("03/08/2026");
    expect(reportedCalendarInstant(raw)).toBe(Date.UTC(2026, 7, 3, 23, 58, 59));
    const host = document.getElementById("host");
    const run = { kind: "historical_reported_oos", label: "OOS histórico", balance: { available: true, samples: [{ time_utc: "2026-08-03 23:58:59", balance: 100, drawdown: 0 }, { time_utc: "2026-08-04 00:00:00", balance: 101, drawdown: 0 }] } };
    renderRunChart(host, run, { currencyLabel: "divisa no declarada", clockLabel: "reloj original; huso horario desconocido", dateFormatter: reportedCalendarDate, reportedCalendar: true });
    host.querySelector(".chart-frame").dispatchEvent(new window.KeyboardEvent("keydown", { key: "End", bubbles: true }));
    expect(host.querySelector("output").textContent).toContain("2026-08-04 00:00:00");
    expect(fake.charts[0].options.timeScale.tickMarkFormatter(2)).toBe("04/08/2026 00:00");
    expect(host.querySelector("output").textContent).not.toContain("UTC");
  }));

  it("keeps historical chart labels unknown instead of inventing USD or UTC", () => withFakeDom((document, window) => {
    const host = document.getElementById("host");
    renderRunChart(host, chartRun(), { currencyLabel: "divisa no declarada", clockLabel: "reloj original; huso horario desconocido" });
    host.querySelector(".chart-frame").dispatchEvent(new window.KeyboardEvent("keydown", { key: "End", bubbles: true }));
    expect(host.querySelector("output").textContent).toContain("divisa no declarada");
    expect(host.querySelector("output").textContent).toContain("huso horario desconocido");
    expect(host.querySelector("output").textContent).not.toContain(" USD");
  }));

  it("renders synchronized balance and drawdown inspection with keyboard and Escape", () => withFakeDom((document, window, fake) => {
    const host = document.getElementById("host");
    renderRunChart(host, chartRun());
    const frame = host.querySelector(".chart-frame");
    const [chart] = fake.charts;
    expect(host.querySelector("output").hidden).toBe(true);
    frame.dispatchEvent(new window.KeyboardEvent("keydown", { key: "End", bubbles: true }));
    expect(chart.crosshairCalls.at(-1)).toMatchObject({ price: 110, time: 3 });
    expect(host.querySelector("output").textContent).toMatch(/Drawdown monetario: -10 divisa no documentada/);
    frame.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect(host.querySelector("output").hidden).toBe(true);
    expect(frame.getAttribute("role")).toBe("img");
    expect(frame.getAttribute("tabindex")).toBe("0");
    expect(frame.getAttribute("aria-label")).toMatch(/balance realizado/);
    expect(chart.series.map((series) => series.paneIndex)).toEqual([0, 1]);
    expect(host.querySelector(".chart-pane-title").textContent).toContain("capital inicial");
    expect(host.querySelector(".drawdown-label").textContent).toContain("cero: línea fina continua");
    expect(chart.series[1].priceLines[0].options.price).toBe(0);
    expect(chart.paneList.map((pane) => pane.stretch)).toEqual([320, 150]);
  }));

  it("keeps the readout in step with the crosshair across both panes", () => withFakeDom((document, window, fake) => {
    const host = document.getElementById("host");
    renderRunChart(host, chartRun());
    const [chart] = fake.charts;
    chart.moveCrosshair(1);
    expect(host.querySelector("output").textContent).toContain("01/01/2024");
    chart.moveCrosshair(3);
    expect(host.querySelector("output").textContent).toContain("05/01/2024");
    expect(host.querySelectorAll("output")).toHaveLength(1);
  }));

  it("draws IS and OOS as separate series and annotates the OOS start", () => withFakeDom((document, window, fake) => {
    const host = document.getElementById("host");
    const oos = { label: "OOS final M4", balance: { available: true, samples: [{ time_utc: "2024-02-01T00:00:00Z", balance: 200, drawdown: 0 }] } };
    renderCombinedChart(host, chartRun("IS revalidado M4"), oos);
    const [chart] = fake.charts;
    expect(chart.series.filter((series) => series.paneIndex === 0)).toHaveLength(2);
    expect(fake.markers[0].list).toEqual([expect.objectContaining({ text: "Inicio OOS", time: 4 })]);
    expect(host.querySelector("output").hidden).toBe(true);
    host.querySelector(".chart-frame").dispatchEvent(new window.KeyboardEvent("keydown", { key: "Home", bubbles: true }));
    expect(host.querySelector("output").textContent).toMatch(/IS revalidado/);
  }));

  it("selects only observed samples on nonuniform timestamps and hides the readout in gaps", () => withFakeDom((document, window, fake) => {
    const host = document.getElementById("host");
    const irregular = { label: "IS seleccionado", balance: { available: true, samples: [
      { time_utc: "2024-01-01T00:00:00", balance: 100, drawdown: 0 },
      { time_utc: "2024-01-02T00:00:00", balance: 130, drawdown: 0 },
      { time_utc: "2024-01-11T00:00:00", balance: 110, drawdown: -20 },
    ] } };
    renderRunChart(host, irregular);
    const [chart] = fake.charts;
    chart.moveCrosshair(2);
    expect(host.querySelector("output").dataset.sampleTime).toBe("2024-01-02T00:00:00");
    expect(host.querySelector("output").textContent).toContain("130 divisa no documentada");
    chart.moveCrosshair(9);
    expect(host.querySelector("output").hidden).toBe(true);

    const final = { label: "OOS final", balance: { available: true, samples: [
      { time_utc: "2024-01-21T00:00:00", balance: 200, drawdown: 0 },
      { time_utc: "2024-01-31T00:00:00", balance: 220, drawdown: 0 },
    ] } };
    renderCombinedChart(host, irregular, final);
    fake.charts.at(-1).moveCrosshair(99);
    expect(host.querySelector("output").hidden).toBe(true);
  }));

  it("keeps a touch selection when the finger lifts, but clears intentional mouse leave and Escape", () => withFakeDom((document, window, fake) => {
    const host = document.getElementById("host");
    renderRunChart(host, chartRun());
    const [chart] = fake.charts;
    const frame = host.querySelector(".chart-frame");
    const pointerdown = (pointerType) => {
      const event = new window.MouseEvent("pointerdown", { bubbles: true });
      Object.defineProperty(event, "pointerType", { value: pointerType });
      frame.dispatchEvent(event);
    };
    pointerdown("touch");
    chart.moveCrosshair(2);
    expect(host.querySelector("output").dataset.sampleTime).toBe("2024-01-03T00:00:00Z");
    chart.moveCrosshair(undefined);
    expect(host.querySelector("output").hidden).toBe(false);
    frame.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect(host.querySelector("output").hidden).toBe(true);
    pointerdown("mouse");
    chart.moveCrosshair(2);
    expect(host.querySelector("output").hidden).toBe(false);
    chart.moveCrosshair(undefined);
    expect(host.querySelector("output").hidden).toBe(true);
  }));

  it("treats absent chart hosts and unavailable data as no-op unavailable states", () => withDom((document) => {
    const unavailableRun = { balance: { available: false, samples: [], unavailable_reason: "samples unavailable" } };
    expect(() => renderRunChart(null, unavailableRun)).not.toThrow();
    expect(() => renderCombinedChart(null, unavailableRun, unavailableRun)).not.toThrow();
    const host = document.getElementById("host");
    expect(renderRunChart(host, unavailableRun)).toBeNull();
    expect(host.querySelector("svg")).toBeNull();
    expect(host.textContent).toContain("No hay muestras de balance vinculadas");
  }));

  it("binds collision-safe catalogue chart hosts by result key instead of DOM order", () => withDom((document) => {
    const host = document.getElementById("host");
    host.innerHTML = ["operational:a", "pilot:a"].map((key) => `<div class="mini-chart-host" data-result-key="${key}"></div>`).join("");
    const item = (result_key, balance) => ({ result_key, candidate_id: "a", mini_series: { available: true, samples: [{ time_utc: "2024-01-01T00:00:00Z", balance, drawdown: 0 }] } });
    renderCatalogueCharts(host, [item("pilot:a", 202), item("operational:a", 101)]);
    expect([...host.querySelectorAll("output")].every((node) => node.hidden)).toBe(true);
    expect(host.querySelectorAll("svg")).toHaveLength(2);
  }));

  // T3: each KPI card names the unit of its value and the container the value was read from.
  // The label follows `admittedSummary()`: retained snapshot, documented metrics, or the
  // scalar archive (persisted scalars / native archive); openings come from `run.opened_operations`.
  describe("KPI cards: unit and source", () => {
    const SUMMARY_FIELDS = ["net_profit", "profit_factor", "max_drawdown_percent", "max_stagnation_days", "expected_payoff", "win_rate_percent", "return_to_max_drawdown"];
    const open = (payload, view, check) => withShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } }))), async (document, window) => {
      window.history.pushState(null, "", `/reports/final-results.html?source=operational&candidate=${payload.candidate_id}`);
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#detail .primary-summary")).not.toBeNull());
      if (view) document.querySelector(`[data-view='${view}']`).click();
      return check(document);
    });
    const source = (scope, field) => scope.querySelector(`[data-summary-field='${field}'] .summary-source`) || scope.querySelector(`[data-summary-provenance-field='${field}'] .summary-source`);
    const unit = (scope, field) => scope.querySelector(`[data-summary-field='${field}'] .summary-unit`) || scope.querySelector(`[data-summary-provenance-field='${field}'] .summary-unit`);
    const nativePayload = () => {
      const payload = structuredClone(capturedApiDto());
      for (const [key, role, id] of [["exploratory_is", "initial_is", 1], ["selected_model4_is", "selected_is", 2], ["final_oos", "final_oos", 3]]) {
        const run = mockRecordedRun(role, id, 100);
        run.snapshot = roleFixture(role, 100);
        run.snapshot.identity.candidate_id = payload.candidate_id;
        run.opened_operations = { status: "available", value: 7, role, candidate_id: payload.candidate_id, run_identity: run.snapshot.identity.run_identity, count_basis: "opening_position_lifecycles" };
        payload[key] = run;
      }
      payload.selected_is = payload.selected_model4_is;
      return payload;
    };

    it("keeps per-card provenance in one shared disclosure and population qualifiers visible", () => open(nativePayload(), null, (document) => {
      const scope = document.querySelector("#runview .result-view > .primary-summary");
      const disclosure = scope.querySelector("details.summary-provenance");
      expect(disclosure?.querySelector("summary").textContent).toBe("Procedencia de las cifras");
      expect(disclosure.textContent).toContain("Fuente: detalle ampliado retenido");
      expect(scope.querySelector("[data-summary-field='net_profit'] dd small").textContent).toBeTruthy();
      expect(scope.querySelector("[data-summary-field='net_profit'] .summary-source")).toBeNull();
    }));

    it("puts every KPI unit and source in its labelled disclosure, keeping openings population visible", () => {
      const payload = nativePayload();
      return open(payload, null, (document) => {
        const scope = document.querySelector("#runview .result-view > .primary-summary");
        const disclosure = scope.querySelector(".summary-provenance");
        const expected = {
          net_profit: ["Unidad: USD", "Fuente: detalle ampliado retenido"],
          profit_factor: ["Unidad: ×", "Fuente: detalle ampliado retenido"],
          opened_operation_count: ["Unidad: operaciones", "Fuente: aperturas registradas de la ejecución"],
          max_stagnation_days: ["Unidad: días", "Fuente: detalle ampliado retenido"],
        };
        for (const [field, texts] of Object.entries(expected)) {
          const entry = disclosure.querySelector(`[data-summary-provenance-field='${field}']`);
          expect(entry.textContent).toContain(scope.querySelector(`[data-summary-field='${field}'] dt`).textContent);
          for (const text of texts) expect(entry.textContent).toContain(text);
        }
        expect(scope.querySelectorAll(".summary-cards .summary-unit, .summary-cards .summary-source")).toHaveLength(0);
        expect(scope.querySelector("[data-summary-field='opened_operation_count']").textContent).toContain("Una por apertura de posición; los cierres parciales no suman.");
      });
    });

    it("shares repeated table explanations but keeps a differing row explanation", async () => {
      for (const different of [false, true]) {
        const payload = nativePayload();
        const snapshot = payload.final_oos.snapshot;
        snapshot.groups = [];
        snapshot.summary.values = ["max_drawdown", "max_drawdown_percent", "max_stagnation_days"].map((field, index) => ({ field, value: index + 1, status: "available", basis: different && index === 2 ? "signed_economics" : "balance_series", population: "not_applicable", unit: "days" }));
        await open(payload, null, (document) => {
          const group = document.querySelector("#runview .result-view > .summary-tables [data-summary-group='riesgo']");
          expect(group.querySelector(".summary-group-qualifier").textContent).toBe("curva de balance realizado");
          const rows = [...group.querySelectorAll("tbody tr")];
          expect(rows).toHaveLength(3);
          expect(rows[0].querySelector("td small")).toBeNull();
          expect(rows[1].querySelector("td small")).toBeNull();
          if (different) expect(rows[2].querySelector("td small").textContent).toBe("importe con signo del informe");
          else expect(rows[2].querySelector("td small")).toBeNull();
        });
      }
    });

    it("labels a retained snapshot summary and a published opening count with their own sources", () => open(nativePayload(), null, (document) => {
      const scope = document.querySelector("#runview .result-view > .primary-summary");
      for (const field of SUMMARY_FIELDS.filter((name) => scope.querySelector(`[data-summary-field='${name}']`))) {
        expect(source(scope, field).dataset.source, field).toBe("snapshot");
        expect(source(scope, field).textContent, field).toBe("Fuente: detalle ampliado retenido");
      }
      expect(source(scope, "opened_operation_count").dataset.source).toBe("openings");
      expect(source(scope, "opened_operation_count").textContent).toBe("Fuente: aperturas registradas de la ejecución");
      expect(scope.querySelectorAll(".summary-source").length).toBeGreaterThanOrEqual(2);
    }));

    it("labels persisted scalars, the native archive and documented metrics separately", async () => {
      const recorded = nativePayload();
      for (const key of ["exploratory_is", "selected_model4_is", "final_oos"]) { delete recorded[key].snapshot; recorded[key].snapshot = { available: false, identity: null, unavailable_reason: "no_retained_extension_for_the_declared_association" }; }
      await open(recorded, null, (document) => {
        const scope = document.querySelector("#runview .result-view > .primary-summary");
        expect(source(scope, "net_profit").dataset.source).toBe("scalars");
        expect(source(scope, "net_profit").textContent).toBe("Fuente: resultados registrados de esta ejecución");
      });
      const archive = capturedApiDto(), run = mockAuthenticatedArchiveRun();
      Object.assign(archive, { selected_is: run, selected_model4_is: run, historical_reported_is: { available: false } });
      await open(archive, "is", (document) => {
        const scope = document.querySelector("#runview .result-view > .primary-summary");
        expect(scope.querySelector("[data-summary-provenance-field='documented_operation_count']").textContent).toContain("Fuente: archivo nativo verificado");
        expect(scope.querySelector("[data-summary-field='documented_operation_count'] .summary-source")).toBeNull();
        expect(source(scope, "net_profit").dataset.source).toBe("archive");
        expect(source(scope, "net_profit").textContent).toBe("Fuente: archivo nativo verificado");
        expect(source(scope, "profit_factor").dataset.source).toBe("archive");
        // No published opening count: the value is the undocumented state and names no source.
        expect(source(scope, "opened_operation_count")).toBeNull();
      });
      await open(capturedApiDto(), null, (document) => {
        const scope = document.querySelector("#historical-oos-panel .primary-summary");
        for (const field of SUMMARY_FIELDS.filter((name) => scope.querySelector(`[data-summary-field='${name}']`))) {
          expect(source(scope, field).dataset.source, field).toBe("documented");
          expect(source(scope, field).textContent, field).toBe("Fuente: métricas históricas documentadas");
        }
        expect(source(scope, "opened_operation_count")).toBeNull();
        expect(scope.querySelectorAll(".summary-card")).toHaveLength(9);
      });
    });

    it("names the unit of each available value and none for an unavailable one", async () => {
      const archive = capturedApiDto(), run = mockAuthenticatedArchiveRun();
      Object.assign(archive, { selected_is: run, selected_model4_is: run, historical_reported_is: { available: false } });
      await open(archive, "is", (document) => {
        const scope = document.querySelector("#runview .result-view > .primary-summary");
        expect(unit(scope, "net_profit").textContent).toBe("Unidad: divisa no documentada");
        expect(unit(scope, "profit_factor").textContent).toBe("Unidad: ×");
        // Stagnation is stored without a value: nothing to measure, so no unit either.
        expect(scope.querySelector("[data-summary-field='max_stagnation_days'] dd span").textContent).toBe("—");
        expect(unit(scope, "max_stagnation_days")).toBeNull();
        expect(unit(scope, "opened_operation_count")).toBeNull();
      });
      await open(capturedApiDto(), null, (document) => {
        const scope = document.querySelector("#historical-oos-panel .primary-summary");
        expect(unit(scope, "max_drawdown_percent").textContent).toBe("Unidad: %");
        expect(unit(scope, "win_rate_percent").textContent).toBe("Unidad: %");
        expect(unit(scope, "max_stagnation_days").textContent).toBe("Unidad: días");
        expect(unit(scope, "return_to_max_drawdown").textContent).toBe("Unidad: ×");
      });
      await open(nativePayload(), null, (document) => {
        expect(unit(document, "opened_operation_count").textContent).toBe("Unidad: operaciones");
      });
    });

    it("keeps the label and the unit outside the first span and first small the older pins read", () => open(nativePayload(), null, (document) => {
      const card = document.querySelector("#runview [data-summary-field='net_profit']");
      expect(card.querySelector("dd > span").classList.length).toBe(0);
      expect(card.querySelector("dd > small").classList.contains("summary-source")).toBe(false);
      expect(card.querySelector("dd > small").classList.contains("summary-unit")).toBe(false);
      expect(card.querySelector("dt").textContent).toBe("Beneficio neto");
    }));

    it("renders a hostile currency as text in the unit label", async () => {
      const hostile = "<script>alert(1)</script>";
      const archive = capturedApiDto(), run = mockAuthenticatedArchiveRun();
      run.archive_detail.summary.values.find((item) => item.field === "net_profit").currency = hostile;
      Object.assign(archive, { selected_is: run, selected_model4_is: run, historical_reported_is: { available: false } });
      await open(archive, "is", (document) => {
        expect(document.querySelector("#runview script")).toBeNull();
        expect(unit(document.querySelector("#runview"), "net_profit").textContent).toBe(`Unidad: ${hostile}`);
      });
    });
  });
});

describe("final-results visual DOM contracts", () => {
  it("renders the catalogue hierarchy and dossier evidence in Spanish", async () => {
    document.body.innerHTML = `<header><div class="wrap brand"><b>RTB</b></div></header><main class="wrap"><section id="catalogue"><p class="kicker"></p><h1>Resultados finales</h1><div id="counters"></div><section><p id="coverage-note"></p><div id="coverage"></div></section><form id="filters"><label>Buscar <input name="search"></label><label>Activo <select name="symbol"></select></label><label>Temporalidad <select name="timeframe"></select></label><label>Veredicto <select name="verdict"><option value=""></option></select></label><button>Aplicar</button><button type="reset">Limpiar</button></form><p id="status"></p><div id="cards"></div><button id="more"></button></section><article id="detail" hidden></article></main>`;
    const run = {
      available: true, label: "OOS final M4", model: "M4", recorded_at_utc: "2025-06-30T00:00:00Z",
      metrics: { total_net_profit: 3240, return_to_max_drawdown: 3.6, max_drawdown_percent: 7.5, profit_factor: 1.7, max_drawdown: 900, total_trades: 96, final_balance: 13240 },
      capital: { initial: 10000 }, receipt_context: { available: true, requested_parameters: { InpAtrPeriod: 20, InpEntryPeriod: 20, InpExitPeriod: 20, InpSmaPeriod: 200, InpStopAtrMultiple: 2 }, effective_parameters: { InpAtrPeriod: 20, InpEntryPeriod: 20, InpExitPeriod: 20, InpSmaPeriod: 200, InpStopAtrMultiple: 2 }, requested_window: { from_utc: "2025-01-01T00:00:00Z", to_utc: "2025-06-30T00:00:00Z" }, effective_window: { from_utc: "2025-01-01T00:00:00Z", to_utc: "2025-06-30T00:00:00Z" } },
      balance: { available: true, samples }, attempt: { attempt_id: "attempt-1" }, curve_attempt_binding_available: true,
    };
    const detail = { candidate_id: "candidate-1", campaign_id: "campaign-1", verdict: "approved", identity: { strategy_id: "Estrategia declarada", symbol: "EURUSD", timeframe: "H1" }, recorded_reason: "Motivo persistido de la evaluación.", recorded_summary: { recorded_at_utc: "2025-07-01T00:00:00Z" }, final_oos: { ...run, snapshot: roleFixture("final_oos", 4333.5) }, selected_model4_is: { ...run, label: "IS revalidado M4", metrics: { ...run.metrics, total_trades: 190 }, snapshot: roleFixture("selected_is", 4222.5) }, exploratory_is: { ...run, label: "IS exploratorio M1", metrics: { ...run.metrics, total_trades: 189 }, snapshot: roleFixture("initial_is", 4111.5) }, design: { design_id: "design-1", status: "VERIFIED", source: "Persisted logic", source_provenance: "persisted_strategy_design" }, campaign_window: { train_start_utc: "2022-01-01T00:00:00Z", train_end_utc: "2024-12-31T00:00:00Z", oos_start_utc: "2025-01-01T00:00:00Z", oos_end_utc: "2025-06-30T00:00:00Z" }, journey: [{ key: "optimization", label: "Optimización", kind: "optimization", available: true, passes: [{ pass_number: 1, base_params_json: { available: true, value: { fast: 10 } }, grid_points_json: { available: true, value: [{ fast: 8 }, { fast: 10 }, { fast: 12 }, { fast: 14 }, { fast: 16 }, { fast: 18 }, { fast: 20 }] }, grid_metrics_json: { available: true, value: [{ net: 100 }] }, scores_json: { available: true, value: [0.7] }, objective_name: "net", best_index: 0, best_params_json: { available: true, value: { fast: 10 } }, best_score: 0.7, evaluation_window: { from_utc: "2024-01-01T00:00:00Z", to_utc: "2024-06-30T00:00:00Z" }, passed: true, recorded_at_utc: "2025-06-20T00:00:00Z" }] }, { key: "sensitivity", label: "Sensibilidad", available: true, base_params_json: { available: true, value: { fast: 10 } }, grid_points_json: { available: true, value: [{ fast: 8 }] }, grid_metrics_json: { available: true, value: [{ net: 80 }] }, robust_point_fraction: 0.8, baseline_net_profit: 100, evaluation_window: { from_utc: "2024-01-01T00:00:00Z", to_utc: "2024-06-30T00:00:00Z" }, passed: true, recorded_at_utc: "2025-06-20T00:00:00Z" }, { key: "classic_walk_forward", label: "Walk-forward clásico", available: true, fold_windows_json: { available: true, value: [{ train: "2024", test: "2025" }] }, fold_metrics_json: { available: true, value: [{ net: 75 }] }, profitable_fold_fraction: 0.75, max_fold_profit_share: 0.4, provenance_authentication: { status: "recorded_only" }, passed: true, recorded_at_utc: "2025-06-20T00:00:00Z" }, { key: "monte_carlo", label: "Monte Carlo", available: true, result_json: { available: true, value: { distributions: { drawdown: [1, 2] }, criteria: { p90: 2 } } }, real_max_drawdown: 20, passed: true, recorded_at_utc: "2025-06-20T00:00:00Z" }, { key: "professional_attempts", label: "Intentos autenticados", available: true, attempts: [{ attempt_id: "attempt-1", stage: "winner-revalidation", ordinal: 1, shortlist_position: 1, retry_ordinal: 1, dispatched_at_utc: "2025-06-19T00:00:00Z", committed_at_utc: "2025-06-20T00:00:00Z", verdict: "PASS", state: "COMMITTED", receipt_authentication: { status: "authenticated" } }] }], limitations: ["Balance samples are realized balance, not floating equity.", "report files are not database-bound evidence in this projection"] };
    detail.journey.push({ key: "exploratory_is_m1", kind: "run", label: "IS exploratorio M1", evidence: { available: true } }, { key: "selected_model4_is", kind: "run", label: "IS revalidado", evidence: { available: true } }, { key: "final_oos_m4", kind: "run", label: "OOS final", evidence: { available: true } });
    for (const run of [detail.exploratory_is, detail.selected_model4_is, detail.final_oos]) {
      run.opened_operations = { status: "available", value: 65, count_basis: "opening_position_lifecycles",
        role: run.snapshot.identity.role, candidate_id: run.snapshot.identity.candidate_id,
        run_identity: run.snapshot.identity.run_identity };
    }
    const pilotDetail = { ...detail, source: { id: "pilot", label: "Piloto" }, identity: { ...detail.identity, strategy_id: "Estrategia piloto" } };
    const rejectedCatalogueItem = {
      candidate_id: "20260804-xauusd-h4-macd-rsi-c001", strategy_id: "MACD RSI", symbol: "XAUUSD", timeframe: "H4", verdict: "rejected", completed_at_utc: "2026-08-04T00:00:00Z",
      metrics: { total_net_profit: -45.57, return_to_max_drawdown: -1, max_drawdown: 45.57, max_drawdown_percent: 0.46, profit_factor: 0, total_trades: 1 },
      mini_series: { available: false, samples: [], unavailable_reason: "persisted balance samples are unavailable" },
    };
    const catalogue = { total: 2, counters: { total: 2, approved: 1, rejected: 1 }, source_coverage: [{ source_id: "operational", label: "Operacional", available: true, count: 2, schema: 64, cause: null }, { source_id: "pilot", label: "Piloto", available: false, count: 0, schema: null, cause: "missing" }], groups: [{ symbol: "EURUSD", timeframe: "H1" }, { symbol: "XAUUSD", timeframe: "H4" }], items: [{ candidate_id: "candidate-1", result_key: "operational:candidate-1", source: { id: "operational", label: "Operacional" }, strategy_id: "Estrategia declarada", display_name: "Estrategia declarada", strategy_summary: "Cruce declarado", design_id: "design-1", symbol: "EURUSD", timeframe: "H1", verdict: "approved", completed_at_utc: "2025-06-30T00:00:00Z", metrics: run.metrics, mini_series: run.balance }, { ...rejectedCatalogueItem, result_key: "operational:20260804-xauusd-h4-macd-rsi-c001", source: { id: "operational", label: "Operacional" } }] };
    // This mirrors the rejected visual-report payload: complete economic
    // evaluation, but no authenticated final run or persisted balance samples.
    const rejectedDetail = {
      candidate_id: "20260804-xauusd-h4-macd-rsi-c001", campaign_id: "campaign-rejected", verdict: "rejected", completion: "complete", evidence_integrity: "verified",
      identity: { strategy_id: "MACD RSI", symbol: "XAUUSD", timeframe: "H4" },
      recorded_summary: { verdict: "rejected", completion: "complete", evidence_integrity: "verified", recorded_at_utc: "2026-08-04T00:00:00Z", metrics: { total_net_profit: -25, return_to_max_drawdown: null, max_drawdown: 0, max_drawdown_percent: null, profit_factor: null, total_trades: 7 } },
      final_oos: { label: "OOS final M4", available: false, unavailable_reason: "bound backtest is unavailable", balance: { available: false, samples: [], unavailable_reason: "persisted balance samples are unavailable" }, attempt: null, receipt_context: { available: false, reason: "authenticated Model4 receipt binding is unavailable" } },
      selected_model4_is: { label: "IS revalidado M4", available: false, unavailable_reason: "bound backtest is unavailable", balance: { available: false, samples: [], unavailable_reason: "persisted balance samples are unavailable" }, attempt: null, receipt_context: { available: false, reason: "authenticated Model4 receipt binding is unavailable" } },
      design: { available: false, source_unavailable_reason: "candidate-bound strategy design is unavailable" }, campaign_window: null,
      journey: [{ key: "selected_model4_is", label: "IS revalidado M4", available: false, unavailable_reason: "bound backtest is unavailable" }],
      limitations: ["Missing evidence is unavailable and is not replaced with zero.", "Balance samples are realized balance, not floating equity."],
    };
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve(location.search.includes("candidate=20260804-xauusd-h4-macd-rsi-c001") ? rejectedDetail : location.search.includes("source=pilot") ? pilotDetail : location.search.includes("candidate=candidate-1") ? detail : catalogue) })));
    window.history.replaceState(null, "", "/reports/final-results.html?source=operational&candidate=20260804-xauusd-h4-macd-rsi-c001");
    mockVendor();
    await import("./page.js");
    await vi.waitFor(() => expect(document.querySelector("#detail h1").textContent).toBe("MACD RSI"));
    expect(document.querySelector("#catalogue").hidden).toBe(true);
    expect(document.querySelector("#runview .chart-frame")).toBeNull();
    const limits = document.querySelector("#evidencia .evidence-grid > .panel:last-child").textContent;
    expect(limits.match(/balance realizado, no equity flotante/gi) ?? []).toHaveLength(1);
    expect(limits).toContain("no permite afirmar independencia estadística");
    expect(limits).toContain("No se calculan métricas globales");
    const requestsBeforeAnchorNavigation = fetch.mock.calls.length;
    window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=20260804-xauusd-h4-macd-rsi-c001#recorrido");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await Promise.resolve();
    expect(fetch).toHaveBeenCalledTimes(requestsBeforeAnchorNavigation);
    expect(document.querySelector("#detail h1").textContent).toBe("MACD RSI");
    window.history.pushState(null, "", "/reports/final-results.html");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await vi.waitFor(() => expect(document.querySelector(".card-middle")).not.toBeNull());
    // The column header row is gone: every KPI now names itself with its own label.
    expect(document.querySelector("#cards .catalogue-columns")).toBeNull();
    expect([...document.querySelector("#cards .card-stats").children].map((cell) => cell.querySelector("dt").textContent)).toEqual(["Beneficio neto · OOS final", "Beneficio / DD monetario máx.", "DD del evento de DD monetario máximo", "Aperturas con evidencia de ciclo", "Operaciones documentadas"]);
    expect(document.querySelectorAll("#cards .card-identity")).toHaveLength(2);
    expect(document.querySelectorAll("#cards .card-verdict .badge")).toHaveLength(2);
    expect(document.querySelectorAll("#cards .card-middle .mini-chart-host")).toHaveLength(2);
    expect(document.querySelector("#coverage").textContent).toContain("Base operativa");
    expect(document.querySelector("#coverage-note").textContent).toContain("Cobertura parcial");
    const detailLink = document.querySelector(".card-link");
    const chartHost = document.querySelector(".card .mini-chart-host");
    expect(detailLink.getAttribute("href")).toContain("source=operational");
    expect(detailLink.getAttribute("href")).toContain("candidate=candidate-1");
    expect(detailLink.getAttribute("aria-label")).toContain("Estrategia declarada");
    expect(chartHost.closest("a")).toBeNull();
    expect(document.querySelector(".card-bottom").textContent).toContain("Ver informe");
    expect(document.querySelector(".card-sub").textContent).toContain("30 jun 2025");
    expect(document.querySelector(".group-heading .group-line")).not.toBeNull();
    expect(document.querySelector(".chart-tooltip").hidden).toBe(true);
    const rejectedCard = document.querySelector("[data-result-key='operational:20260804-xauusd-h4-macd-rsi-c001']").closest(".card");
    expect(rejectedCard.textContent).toContain("-45,57");
    expect(rejectedCard.textContent).toContain("45,57");
    expect(rejectedCard.textContent).toContain("0,46 %");
    expect(rejectedCard.querySelector(".card-bottom").textContent).toContain("OOS final");
    expect(rejectedCard.querySelector(".card-bottom").textContent).not.toContain("sin modelo autenticado");
    expect(rejectedCard.textContent).not.toContain("M4");
    expect(rejectedCard.querySelector("svg")).toBeNull();
    expect(rejectedCard.querySelector(".unavailable").textContent).toContain("No hay muestras de balance vinculadas");
    window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=candidate-1#recorrido");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await vi.waitFor(() => expect(document.querySelector("#detail h1").textContent).toBe("Estrategia declarada"));
    const requestsBeforeSourceChange = fetch.mock.calls.length;
    window.history.pushState(null, "", "/reports/final-results.html?source=pilot&candidate=candidate-1");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await vi.waitFor(() => expect(document.querySelector("#detail h1").textContent).toBe("Estrategia piloto"));
    expect(fetch).toHaveBeenCalledTimes(requestsBeforeSourceChange + 2);
    window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=candidate-1#recorrido");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await vi.waitFor(() => expect(document.querySelector("#detail h1").textContent).toBe("Estrategia declarada"));
    expect(fetch).toHaveBeenCalledTimes(requestsBeforeSourceChange + 3);
    document.querySelector('[data-stage-key="final_oos_m4"]')?.click();
    const parameterDisclosure = [...document.querySelectorAll("#runview details")].find((node) => node.querySelector("summary").textContent === "Parámetros completos de la ejecución");
    expect(parameterDisclosure.textContent).toContain("InpSmaPeriod");
    expect(parameterDisclosure.textContent).toContain("200");
    expect(parameterDisclosure.textContent).toContain("InpStopAtrMultiple");
    expect(parameterDisclosure.querySelectorAll("[data-parameter]")).toHaveLength(10);
    expect(document.querySelector(".recorded-summary").closest("details").open).toBe(false);
    expect(document.querySelector(".recorded-summary").closest("#evidencia")).not.toBeNull();
    expect(document.querySelector(".verdict-reason").textContent).toContain("Motivo registrado");
    expect(document.querySelector(".section-nav")).toBeNull();
    expect(document.querySelectorAll("#detail h1")).toHaveLength(1);
    expect(document.querySelectorAll(".phase-card .phase-mini-chart-host")).toHaveLength(1);
    expect(document.querySelectorAll(".phase-card [data-open-view]")).toHaveLength(2);
    const phaseCards = [...document.querySelectorAll(".phase-card")];
    expect(phaseCards.map((card) => card.querySelector(".phase-trades").textContent)).toEqual([
      "Aperturas con evidencia de ciclo: 65",
      "Aperturas con evidencia de ciclo: 65",
      "Aperturas con evidencia de ciclo: 65",
    ]);
    expect(phaseCards.map((card) => card.dataset.phase)).toEqual(["exploratory-is", "selected-is", "final-oos"]);
    const roleSentinel = { "exploratory-is": 4111.5, "selected-is": 4222.5, "final-oos": 4333.5 };
    const roleByPhase = { "exploratory-is": "initial_is", "selected-is": "selected_is", "final-oos": "final_oos" };
    const roleHeading = {
      "exploratory-is": "Detalle ampliado del IS exploratorio M1",
      "selected-is": "Detalle ampliado del IS revalidado M4",
      "final-oos": "Detalle ampliado del OOS final M4",
    };
    const initialBlock = document.querySelector(".phase-card[data-phase='exploratory-is'] .snapshot-block");
    expect(initialBlock.dataset.snapshotRole).toBe(roleByPhase["exploratory-is"]);
    expect(initialBlock.querySelector("[data-group='economy'] [data-metric='net_profit']").textContent).toContain(formatSpanishNumber(roleSentinel["exploratory-is"]));
    expect(initialBlock.closest(".phase-card").querySelectorAll(".snapshot-block")).toHaveLength(1);
    const assertSelectedSnapshot = (view, phase) => {
      document.querySelector(`[data-view='${view}']`).click();
      const block = document.querySelector("#runview .snapshot-block");
      expect(document.querySelectorAll("#runview .snapshot-block")).toHaveLength(1);
      expect(block.dataset.snapshotPhase).toBe(phase);
      expect(block.dataset.snapshotRole).toBe(roleByPhase[phase]);
      expect(block.dataset.snapshotAvailable).toBe("true");
      expect(block.querySelector(".snapshot-head h4").textContent).toBe(roleHeading[phase]);
      expect(block.querySelector("[data-group='economy'] [data-metric='net_profit']").textContent).toContain(formatSpanishNumber(roleSentinel[phase]));
      expect(document.querySelector("#runview .primary-summary")).not.toBeNull();
      expect(document.querySelector("#runview .primary-summary").textContent).not.toContain("[object Object]");
      expect(block.querySelector(".snapshot-head").textContent).not.toContain("backtest-rich-v1");
      expect(block.querySelector(".snapshot-technical")).not.toBeNull();
      const clock = block.querySelector(".snapshot-summary-times [data-field='first_trade_at']");
      expect(clock.textContent).toContain("broker_server_naive_unknown_offset");
      expect(clock.textContent).not.toContain("UTC");
      for (const [otherPhase, sentinel] of Object.entries(roleSentinel)) {
        if (otherPhase !== phase) expect(block.textContent).not.toContain(formatSpanishNumber(sentinel));
      }
      expect(block.querySelectorAll(".snapshot-group")).toHaveLength(3);
      expect(block.querySelectorAll(".snapshot-group > summary")).toHaveLength(3);
      expect(block.querySelectorAll(".snapshot-group > summary").length).toBe(block.querySelectorAll("details.snapshot-group").length);
      expect(block.querySelector(".snapshot-summary")).not.toBeNull();
      expect(block.querySelector(".snapshot-groups")).not.toBeNull();
      expect(block.closest("details.snapshot-disclosure")).toBeNull();
      expect(block.querySelector(".snapshot-technical").open).toBe(false);
      expect(block.querySelector(".snapshot-technical > summary").tagName).toBe("SUMMARY");
    };
    assertSelectedSnapshot("oos", "final-oos");
    assertSelectedSnapshot("is", "selected-is");
    expect(document.querySelector("#runview").textContent).not.toContain(formatSpanishNumber(roleSentinel["final-oos"]));
    // Actual selector-driven absence/refusal states remain visible without opening a
    // disclosure, and never borrow the initial or selected role's sentinel.
    const finalSnapshot = detail.final_oos.snapshot;
    detail.final_oos.snapshot = { ...finalSnapshot, available: false, unavailable_reason: "final_oos_snapshot_missing" };
    document.querySelector("[data-view='oos']").click();
    expect(document.querySelector("#runview .snapshot-block").dataset.snapshotAvailable).toBe("false");
    expect(document.querySelector("#runview .snapshot-block").textContent).toContain("final_oos_snapshot_missing");
    expect(document.querySelector("#runview .primary-summary")).toBeNull();
    expect(document.querySelectorAll("#runview .snapshot-disclosure, #runview .snapshot-group")).toHaveLength(0);
    expect(document.querySelector("#runview .snapshot-technical")).not.toBeNull();
    expect(document.querySelector("#runview .snapshot-technical").open).toBe(false);
    detail.final_oos.snapshot = { ...finalSnapshot, identity: { ...finalSnapshot.identity, role: "selected_is" } };
    document.querySelector("[data-view='oos']").click();
    expect(document.querySelector("#runview .snapshot-mismatch").textContent).toContain("no es el rol de esta fase");
    expect(document.querySelectorAll("#runview .snapshot-metric")).toHaveLength(0);
    expect(document.querySelector("#runview .primary-summary")).toBeNull();
    detail.final_oos.snapshot = { ...finalSnapshot, identity: { ...finalSnapshot.identity, schema_version: 99 } };
    document.querySelector("[data-view='oos']").click();
    expect(document.querySelector("#runview .snapshot-unsupported").textContent).toContain("versión no soportada");
    expect(document.querySelectorAll("#runview .snapshot-metric")).toHaveLength(0);
    expect(document.querySelector("#runview .primary-summary")).toBeNull();
    detail.final_oos.snapshot = finalSnapshot;
    document.querySelector("[data-view='oos']").click();
    expect(document.querySelector("#runview [data-metric='profit_factor']").textContent).toContain("No disponible");
    expect(document.querySelector("#runview [data-metric='orphan_count']").textContent).toContain("0");
    expect(document.querySelector(".detail-meta").textContent).toContain("01 jul 2025");
    expect([...document.querySelectorAll("dl")].every((list) => [...list.children].every((row) => row.querySelector(":scope > dt") && row.querySelector(":scope > dd")))).toBe(true);
    const baseSnapshot = detail.final_oos.snapshot;
    const extraMetrics = [
      ["balance_drawdown_maximal_percent", "native_mt5", "balance_maximal_money_event", "percent", 7.75],
      ["balance_drawdown_relative_percent", "native_mt5", "balance_maximal_relative_event", "percent", 8.25],
      ["equity_drawdown_maximal_percent", "native_mt5", "equity_maximal_money_event", "percent", 9.5],
      ["equity_drawdown_relative_percent", "native_mt5", "equity_maximal_relative_event", "percent", null],
      ["average_net_win", "rtb_derived", "signed_economics", "account_currency", 12.5],
      ["average_net_loss", "rtb_derived", "signed_economics", "account_currency", -7.5],
      ["largest_win", "rtb_derived", "signed_economics", "account_currency", 20.5],
      ["largest_loss", "rtb_derived", "signed_economics", "account_currency", -11.5],
      ["max_win_streak", "rtb_derived", "nonnegative_count", "count", 2],
      ["max_loss_streak", "rtb_derived", "nonnegative_count", "count", 0],
      ["net_win_rate_percent", "rtb_derived", "bounded_percentage", "percent", 44],
      ["average_hold_days", "rtb_derived", "paired_duration", "days", 4.25],
      ["median_hold_days", "rtb_derived", "paired_duration", "days", 2.5],
    ].map(([identifier, source, basis, unit, value]) => ({ identifier, source, basis, unit, value, status: value === null ? "unavailable" : "available", reason: value === null ? "native_label_absent" : null, count_basis: source === "native_mt5" ? "not_applicable" : "paired_net_slices", currency: unit === "account_currency" ? "USD" : null }));
    detail.final_oos.snapshot = { ...baseSnapshot, groups: [...baseSnapshot.groups, { key: "additional", label: "Medidas adicionales", metrics: extraMetrics }] };
    document.querySelector("[data-view='oos']").click();
    const headlineMetrics = document.querySelectorAll("#runview .primary-summary .summary-card");
    expect(headlineMetrics).toHaveLength(9);
    expect(document.querySelectorAll(".initial-run-results .primary-summary .summary-card")).toHaveLength(9);
    expect([...headlineMetrics].map((node) => node.dataset.summaryField)).toEqual(["net_profit", "profit_factor", "max_drawdown_percent", "opened_operation_count", "documented_operation_count", "max_stagnation_days", "expected_payoff", "win_rate_percent", "return_to_max_drawdown"]);
    expect(document.querySelector("#runview [data-summary-field='opened_operation_count']").textContent).toContain("65");
    expect(document.querySelector("#runview [data-summary-field='return_to_max_drawdown']").textContent).toContain("×");
    expect(document.querySelector("#runview [data-summary-table-field='trade_count']")).not.toBeNull();
    expect(document.querySelector("#runview [data-summary-table-field='final_balance']")).not.toBeNull();
    const nativeDd = document.querySelector("#runview [data-summary-group='riesgo'] [data-summary-table-field='balance_drawdown_maximal_percent']");
    expect(nativeDd.textContent).toContain("DD del evento de DD monetario máximo");
    expect(nativeDd.textContent).toContain("7,75 %");
    expect(document.querySelector("#runview [data-summary-table-field='balance_drawdown_relative_percent']").textContent).toContain("8,25 %");
    expect(document.querySelector("#runview [data-summary-table-field='equity_drawdown_maximal_percent']").textContent).toContain("9,50 %");
    expect(document.querySelector("#runview [data-summary-table-field='equity_drawdown_relative_percent']").textContent).toContain("—");
    for (const [identifier, reading] of [["max_loss_streak", "0"], ["max_win_streak", "2"], ["average_net_win", "12,5"], ["average_net_loss", "-7,5"], ["largest_win", "20,5"], ["largest_loss", "-11,5"], ["net_win_rate_percent", "44,00 %"], ["average_hold_days", "4,25"], ["median_hold_days", "2,5"]]) {
      expect(document.querySelector(`#runview [data-summary-table-field='${identifier}']`)?.textContent, identifier).toContain(reading);
    }
    expect(document.querySelector("#runview [data-summary-table-field='losing_trade_count']")).toBeNull();
    expect([...headlineMetrics].every((item) => item.querySelector("dt") && item.querySelector("dd"))).toBe(true);
    expect([...document.querySelectorAll("#runview .summary-table-group")].map((group) => group.dataset.summaryGroup)).toEqual(["rentabilidad", "riesgo", "operaciones"]);
    expect(document.querySelectorAll(".summary-tables th").length).toBeGreaterThanOrEqual(7);
    for (const summary of document.querySelectorAll("#runview .primary-summary")) {
      const siblings = [];
      for (let node = summary.nextElementSibling; node; node = node.nextElementSibling) siblings.push(node);
      const chart = siblings.find((node) => node.classList.contains("chart-panel") || node.classList.contains("chart-layout"));
      const tables = siblings.find((node) => node.classList.contains("summary-tables"));
      expect(chart, "each summary belongs before its own chart").not.toBeUndefined();
      expect(tables, "each summary has supporting tables").not.toBeUndefined();
      expect(summary.compareDocumentPosition(chart) & document.defaultView.Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      expect(chart.compareDocumentPosition(tables) & document.defaultView.Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
    const chartStats = document.querySelector(".chart-stats");
    expect(chartStats.querySelector(".context-block strong").textContent).toContain("13.240");
    expect(chartStats.querySelector(".context-block").classList.contains("primary")).toBe(true);
    expect(chartStats.compareDocumentPosition(document.querySelector(".run-chart-host")) & document.defaultView.Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(document.querySelector("aside.chart-reading")).toBeNull();
    const footer = document.querySelector(".run-chart-host .chart-attribution");
    expect(footer.querySelector('a[href="https://www.tradingview.com/"]')).not.toBeNull();
    expect(footer.textContent).toContain("Inspeccione con puntero");
    expect(document.querySelector(".selected-context").textContent).toContain("Divisa no documentada");
    const visibleText = (root) => {
      const visit = (node) => {
        if (node.nodeType === 3) return node.nodeValue;
        if (node.nodeType !== 1) return "";
        if (node.tagName === "DETAILS" && !node.open) return [...node.children].filter((child) => child.tagName === "SUMMARY").map(visit).join(" ");
        return [...node.childNodes].map(visit).join(" ");
      };
      return visit(root);
    };
    const defaultVisible = visibleText(document.querySelector("#runview"));
    expect(defaultVisible).not.toContain("performance-summary-v1");
    expect(defaultVisible).not.toContain("closing_deal_rows");
    expect(defaultVisible).not.toContain("report_timestamp_without_utc_relabeling");
    expect(defaultVisible).not.toContain("undefined_for_this_sample");
    expect(document.querySelectorAll("#runview .primary-summary")).toHaveLength(1);
    expect(document.querySelectorAll("#runview .summary-tables")).toHaveLength(1);
    for (const technical of document.querySelectorAll("#runview .technical-catalog")) {
      expect(technical.open).toBe(false);
      technical.open = true;
      expect(technical.textContent).toContain("performance-summary-v1");
      technical.open = false;
    }
    for (const category of document.querySelectorAll("#runview .snapshot-group")) {
      category.open = true;
      expect(visibleText(document.querySelector("#runview"))).not.toContain("closing_deal_rows");
      expect(visibleText(document.querySelector("#runview"))).not.toContain("report_timestamp_without_utc_relabeling");
      category.open = false;
    }
    const rawClockTokens = ["report_timestamp_without_utc_relabeling", "broker_server_naive_unknown_offset", "summary_times_are_the_report_own_naive_broker_timestamps"];
    for (const token of rawClockTokens) expect(defaultVisible).not.toContain(token);
    const toneSummary = JSON.parse(JSON.stringify(finalSnapshot.summary));
    const toneValues = new Map(toneSummary.values.map((item) => [item.field, item]));
    toneValues.get("net_profit").value = -5;
    toneValues.get("gross_profit").value = 5;
    toneValues.get("gross_loss").value = -5;
    toneValues.get("expected_payoff").value = 0;
    toneValues.get("profit_factor").value = null;
    toneValues.get("profit_factor").status = "unavailable";
    toneValues.get("max_drawdown").value = 5;
    toneValues.get("trade_count").value = 0;
    toneValues.get("final_balance").value = 100;
    detail.final_oos.snapshot = { ...finalSnapshot, summary: toneSummary };
    document.querySelector("[data-view='oos']").click();
    expect(document.querySelector("[data-summary-field='net_profit']").classList.contains("tone-negative")).toBe(true);
    expect(document.querySelector("[data-summary-field='expected_payoff']").classList.contains("tone-neutral")).toBe(true);
    expect(document.querySelector("[data-summary-field='profit_factor']").classList.contains("tone-neutral")).toBe(true);
    expect(document.querySelector("[data-summary-field='opened_operation_count']").classList.contains("tone-neutral")).toBe(true);
    expect(document.querySelector("[data-summary-field='return_to_max_drawdown']").classList.contains("tone-neutral")).toBe(true);
    expect(document.querySelector("[data-summary-table-field='trade_count']").classList.contains("tone-neutral")).toBe(true);
    expect(document.querySelector("[data-summary-table-field='final_balance']").classList.contains("tone-neutral")).toBe(true);
    expect(document.querySelector("[data-summary-table-field='gross_profit']").classList.contains("tone-positive")).toBe(true);
    expect(document.querySelector("[data-summary-table-field='gross_loss']").classList.contains("tone-negative")).toBe(true);
    detail.final_oos.snapshot = finalSnapshot;
    document.querySelector("[data-view='oos']").click();
    expect(document.querySelector("#como-opera").textContent).toContain("Verificado");
    expect(document.querySelector("#como-opera").textContent).toContain("Diseño de estrategia persistido");
    expect(document.querySelector("#como-opera").textContent).not.toContain("Estructurado disponible");
    expect(document.querySelector("#como-opera").textContent).toContain("persisted_strategy_design");
    expect(document.querySelector("#recorrido").textContent).toContain("7 configuraciones comparadas");
    expect(document.querySelectorAll(".optimization-point")).toHaveLength(7);
    expect([...document.querySelectorAll("#recorrido details")].every((node) => !node.open)).toBe(true);
    expect(document.querySelector("#recorrido").textContent).toContain("\"fast\": 20");
    expect(document.querySelector("#recorrido").textContent).toContain("Ventanas sucesivas");
    expect(document.querySelector("#recorrido").textContent).toContain("Percentiles persistidos");
    expect(document.querySelector("#recorrido").textContent).toContain("\"retry_ordinal\": 1");
    document.querySelector("[data-view='combined']").click();
    expect(document.querySelectorAll(".comparison-card")).toHaveLength(2);
    expect(document.querySelector(".selected-context").textContent).toContain("No existe una estadística global");
    // No independence and no DEPENDENCE is claimed anywhere: the two runs are stated as
    // separate executions whose own evidence cannot affirm statistical independence, in the
    // ONE neutral sentence this page uses for it.
    expect(document.querySelector(".selected-context").textContent)
      .toContain("Son ejecuciones separadas; esta evidencia no permite afirmar independencia estadística.");
    expect(document.querySelector(".selected-context").textContent).not.toContain("muestras independientes");
    // The combined route now also carries the grouped descriptive table, whose columns come
    // from the two EXACT roles' own retained values -- and, on this fixture, whose delta is
    // refused because the evidenced execution model is unknown, while both originals stay visible.
    const combinedComparison = document.querySelector("#runview .comparison-panel");
    expect(combinedComparison.dataset.comparisonAvailable).toBe("true");
    expect(combinedComparison.dataset.comparisonPair).toBe("selected-is:final-oos");
    const combinedTable = combinedComparison.querySelector("table.comparison-table");
    expect(combinedTable.querySelectorAll("thead th[scope='col']")).toHaveLength(4);
    expect(combinedTable.querySelectorAll("tr.comparison-group-row > th[scope='colgroup']").length).toBeGreaterThanOrEqual(9);
    expect(combinedTable.querySelectorAll("tr[data-comparison-summary]").length).toBe(19);
    const combinedMoney = combinedTable.querySelector("tr[data-comparison-metric='net_profit']");
    expect(combinedMoney.dataset.comparisonStatus).toBe("not_comparable");
    expect(combinedMoney.textContent).toContain(formatSpanishNumber(4222.5));
    expect(combinedMoney.textContent).toContain(formatSpanishNumber(4333.5));
    expect(combinedMoney.querySelector(".comparison-delta").textContent).toContain("required_context_unavailable:model");
    expect(document.querySelector("#evidencia").textContent).toContain("Las muestras de balance son balance realizado");
    expect(document.querySelector("#evidencia").textContent)
      .toContain("Son ejecuciones separadas; esta evidencia no permite afirmar independencia estadística.");
    expect(document.querySelector("#evidencia").textContent).not.toContain("muestras independientes");
    expect(document.querySelector("#evidencia").textContent).not.toContain("pruebas IS y OOS son independientes");
    expect(document.querySelector("#evidencia .evidence-grid > section:last-child").textContent).not.toContain("report files are not database-bound evidence in this projection");

    const { structuredValue } = await import("./page.js");
    const deepEvidence = {};
    let cursor = deepEvidence;
    for (let depth = 0; depth < 20; depth += 1) {
      cursor.next = {};
      cursor = cursor.next;
    }
    const broadEvidence = Object.fromEntries(Array.from({ length: 12 }, (_, group) => [`group-${group}`, { children: Object.fromEntries(Array.from({ length: 12 }, (_, item) => [`item-${item}`, "evidence"])) }]));
    const broadArrayEvidence = Array.from({ length: 6 }, () => Array.from({ length: 6 }, () => Array.from({ length: 6 }, () => Array.from({ length: 6 }, () => "evidence"))));
    const circularEvidence = { safe: "<visible>" };
    circularEvidence.self = circularEvidence;
    const deepHtml = structuredValue(deepEvidence);
    const broadHtml = structuredValue(broadEvidence);
    const broadArrayHtml = structuredValue(broadArrayEvidence);
    const circularHtml = structuredValue(circularEvidence);
    expect(deepHtml).toContain("nivel adicional no mostrado");
    expect(broadHtml).toContain("contenido restante no mostrado");
    expect(broadArrayHtml).toContain("contenido restante no mostrado");
    expect(circularHtml).toContain("referencia circular no mostrada");
    expect(circularHtml).toContain("&lt;visible&gt;");
    expect(deepHtml.length).toBeLessThan(5000);
    expect(broadHtml.length).toBeLessThan(20000);
    expect(broadArrayHtml.length).toBeLessThan(20000);
    expect(circularHtml.length).toBeLessThan(2000);

    const css = readFileSync(`${process.cwd()}/report/final-results/page.css`, "utf8");
    expect(css).toContain("--section-index: #bcc7d2");
    expect(css).toContain("--balance: #00a8a8");
    expect(css).toContain("--serif: \"Segoe UI\", \"Helvetica Neue\", sans-serif");
    expect(css).toMatch(/\.structured-value span\s*\{[^}]*overflow-wrap:\s*anywhere\s*;/);
    // The page may not acquire a fixed width that would push a 390px viewport into
    // horizontal overflow. Exactly one rule is allowed a readable fixed width -- the
    // comparison table -- and only because its own labelled region scrolls it, so
    // the guard is asserted with that one rule removed and keeps its purpose for the
    // rest of the stylesheet. It is not evaded with different units.
    const withoutLocalScroll = css.replace(/\.(?:comparison-table|catalogue-table)\s*\{[^}]*\}/g, "");
    expect(withoutLocalScroll).not.toMatch(/(?:^|[;{])\s*(?:width|min-width):\s*(?:[4-9]\d{2,}|[1-9]\d{3,})px/m);
    expect(css).toMatch(/\.comparison-table\s*\{[^}]*min-width:\s*720px/);
    // The counters may not carry a negative offset: an empty counters block would
    // otherwise pull the block below it up into the intro, which is the overlap a
    // waiting or failing catalogue used to produce.
    expect(css).not.toMatch(/\.counters\s*\{[^}]*margin:\s*-/);
    expect(css.indexOf(".summary-cards {")).toBeLessThan(css.indexOf("@media (max-width: 760px) { .summary-cards"));
    expect(css.indexOf(".historical-oos-notice {")).toBeLessThan(css.indexOf("@media (max-width: 760px) { .summary-cards"));
    expect(css).toMatch(/\.historical-records-scroll\s*\{[^}]*min-width:\s*0/);
    const designCss = css.slice(css.indexOf("/* OpenDesign T2"), css.indexOf("@media (max-width: 1100px) {", css.indexOf("/* OpenDesign T2")));
    const lastPrimaryNumeric = designCss.lastIndexOf(".summary-card dd > span {");
    const lastTableNumeric = css.lastIndexOf(".summary-table-group td strong {");
    expect(designCss.slice(lastPrimaryNumeric, designCss.indexOf("}", lastPrimaryNumeric))).toContain("font-size: 29px");
    expect(css.slice(lastTableNumeric, css.indexOf("}", lastTableNumeric))).toMatch(/font:\s*16px\/1\.25\s+"Segoe UI",\s*system-ui,\s*sans-serif/);
    expect(designCss.slice(lastPrimaryNumeric, designCss.indexOf("}", lastPrimaryNumeric))).toContain("font-variant-numeric: tabular-nums");
    expect(css.slice(lastTableNumeric, css.indexOf("}", lastTableNumeric))).toContain("font-variant-numeric: tabular-nums");
    const tableValueRule = css.slice(lastTableNumeric, css.indexOf("}", lastTableNumeric));
    const tableQualifierRuleStart = css.lastIndexOf(".summary-table-group td small {");
    const tableQualifierRule = css.slice(tableQualifierRuleStart, css.indexOf("}", tableQualifierRuleStart));
    const tableCellRuleStart = css.lastIndexOf(".summary-table-group th, .summary-table-group td {");
    const tableCellRule = css.slice(tableCellRuleStart, css.indexOf("}", tableCellRuleStart));
    const valueLineBox = 16 * 1.25;
    const qualifierLineBox = 12 * 1.25;
    const qualifierMargin = Number(tableQualifierRule.match(/margin-top:\s*(\d+)px/)[1]);
    const verticalPadding = Number(tableCellRule.match(/padding:\s*(\d+)px\s+0/)[1]);
    const effectiveShortRowHeight = valueLineBox + qualifierLineBox + qualifierMargin + verticalPadding * 2 + 2;
    expect(effectiveShortRowHeight).toBeGreaterThanOrEqual(40);
    expect(effectiveShortRowHeight).toBeLessThanOrEqual(52);
    expect(tableValueRule).toContain("font: 16px/1.25");
    expect(tableQualifierRule).toContain("font-size: 12px");
    expect(tableQualifierRule).toContain("line-height: 1.25");
    expect(css.slice(lastTableNumeric)).not.toMatch(/@media[\s\S]*\.summary-table-group td strong\s*\{/);
    expect(css).toMatch(/\.technical-catalog[^}]*\.snapshot-id[^}]*font-size:\s*12px/);
    expect(css).toMatch(/\.chart-reading p[^}]*font-size:\s*12px/);
    expect(designCss).toMatch(/\.summary-tables\s*\{[^}]*grid-template-columns:\s*repeat\(3/);
    expect(designCss).toMatch(/\.summary-table-group table\s*\{[^}]*table-layout:\s*fixed/);
    expect(designCss).toMatch(/\.summary-table-group th\s*\{[^}]*padding-right:\s*1[2-9]px/);
    const responsiveDesign = css.slice(css.indexOf("/* OpenDesign T2"));
    expect(responsiveDesign).toMatch(/@media \(max-width: 1000px\)\s*\{[^@]*form\s*\{\s*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/);
    expect(responsiveDesign).toMatch(/@media \(max-width: 1000px\)[^@]*form label:last-of-type\s*\{\s*grid-column:\s*auto/);
    expect(responsiveDesign).not.toMatch(/body\s*\{[^}]*overflow-x:\s*hidden/);
    expect(responsiveDesign).toMatch(/@media \(max-width: 600px\)[\s\S]*\.summary-tables\s*\{[^}]*minmax\(0, 1fr\)/);
    const tabletCardRules = responsiveDesign.slice(responsiveDesign.indexOf("@media (max-width: 850px)"), responsiveDesign.indexOf("@media (max-width: 600px)"));
    expect(tabletCardRules).toMatch(/\.card\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)\s*;/);
    expect(tabletCardRules).toMatch(/\.card-middle\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/);
    expect(tabletCardRules).toMatch(/\.card-identity,\s*\.card-verdict,\s*\.card-middle,\s*\.card-stats,\s*\.card-bottom,\s*\.card\s*>\s*details\s*\{[^}]*grid-column:\s*1\s*;[^}]*grid-row:\s*auto/);
    expect(tabletCardRules).toMatch(/\.card-stats\s*\{[^}]*min-width:\s*0/);
    const narrowCardRules = responsiveDesign.slice(responsiveDesign.indexOf("@media (max-width: 600px)"));
    expect(narrowCardRules).not.toMatch(/\.card-middle\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)\s+minmax\(/);
    const mobileTwoColumn = css.lastIndexOf("@media (max-width: 420px)");
    expect(css.slice(mobileTwoColumn)).toMatch(/\.summary-cards\s*\{[^}]*repeat\(2/);
    expect(css.slice(mobileTwoColumn)).not.toMatch(/\.summary-cards\s*\{[^}]*repeat\(1/);
    expect(css).toMatch(/\.summary-table-group\s*\{[^}]*min-width:\s*0/);

    window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=20260804-xauusd-h4-macd-rsi-c001#recorrido");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await vi.waitFor(() => expect(document.querySelector("#detail h1").textContent).toBe("MACD RSI"));
    expect(document.querySelectorAll("#detail h1")).toHaveLength(1);
    expect(document.querySelectorAll(".phase-card")).toHaveLength(3);
    expect(document.querySelectorAll(".phase-card .phase-trades")).toHaveLength(0);
    expect(document.querySelectorAll(".phase-card .unavailable").length).toBeGreaterThanOrEqual(2);
    expect(document.querySelector("#detail .badge").textContent).toContain("Rechazada");
    expect(document.querySelector(".recorded-summary").textContent).toContain("Resultado económico persistido");
    expect(document.querySelector(".recorded-summary").textContent).toContain("-25");
    expect(document.querySelector(".recorded-summary").textContent).not.toContain("-25 USD");
    document.querySelector("[data-view='oos']").click();
    expect(document.querySelector("#runview .unavailable").textContent).toContain("La evidencia ampliada no está disponible para esta ejecución");
    expect(document.querySelector("#runview .chart-frame")).toBeNull();
    expect(document.querySelector("[data-view='oos']").textContent).toContain("autenticación no disponible");
    expect(document.querySelector("[data-view='oos']").textContent).not.toContain("M4");
    // The phase selector is a named container of the three buttons, not an unnamed
    // div: the name is what a screen reader announces before the controls.
    const phaseSelector = document.querySelector(".selector");
    expect(phaseSelector.getAttribute("role")).toBe("group");
    expect(phaseSelector.getAttribute("aria-label")).toBe("Seleccionar fase");
    expect(document.querySelector("[data-view='is']").disabled).toBe(true);
    expect(document.querySelector("#runview .chart-frame")).toBeNull();
    document.querySelector("[data-view='combined']").click();
    expect(document.querySelector("[data-view='combined']").getAttribute("aria-pressed")).toBe("true");
    expect(document.querySelector(".combined-chart-host .unavailable").textContent).toContain("no se fabrica una curva combinada");
    expect(document.querySelectorAll("#detail h1")).toHaveLength(1);
    expect(document.querySelector("#runview .chart-legend")).toBeNull();
    expect(document.querySelector("#runview").textContent).not.toContain("Capital reiniciado");
    rejectedDetail.selected_is = { ...run, kind: "historical_reported_is", model: null, receipt_context: { available: false }, capital: { initial: 100000 }, metrics: { ...run.metrics, total_net_profit: 155.3, total_trades: 130 }, balance: { available: true, samples: samples.map((sample) => ({ ...sample, balance: sample.balance + 99900 })) } };
    const reopenRejected = async () => {
      window.history.pushState(null, "", "/reports/final-results.html"); window.dispatchEvent(new PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#detail").hidden).toBe(true));
      window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=20260804-xauusd-h4-macd-rsi-c001"); window.dispatchEvent(new PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#detail").hidden).toBe(false));
    };
    await reopenRejected();
    document.querySelector("[data-view='is']").click();
    expect(document.querySelector(".primary-summary")).toBeNull();
    expect(document.querySelector("#runview").textContent).not.toContain("155,3 USD");
    expect(document.querySelector("#runview").textContent).toContain("Divisa no documentada");
    expect(document.querySelector("[data-view='is']").textContent).toBe("IS histórico documentado");
    // The selected view states the historical fallback's absent extension instead of
    // borrowing the initial run's evidence. Documented phase cards contain no duplicate
    // full metric block.
    const fallbackCard = document.querySelector(".phase-card[data-phase='selected-is']");
    expect(fallbackCard.querySelectorAll(".snapshot-block")).toHaveLength(0);
    document.querySelector("[data-view='is']").click();
    expect(document.querySelector("#runview .snapshot-block").dataset.snapshotAvailable).toBe("false");
    expect(document.querySelector("#runview .snapshot-block").textContent).toContain("extensión no registrada");
    expect(document.querySelectorAll("#runview .snapshot-metric")).toHaveLength(0);
    document.querySelector("[data-view='combined']").click();
    expect(document.querySelectorAll("#runview .chart-frame")).toHaveLength(1);
    expect(document.querySelectorAll("#runview .chart-legend span")).toHaveLength(1);
    expect(shellFake.markers).toHaveLength(0);
    // Neither run retains its own extension here, so the grouped comparison computes
    // nothing and states that it does not fill the missing column from another run.
    expect(document.querySelector("#runview .comparison-panel").dataset.comparisonAvailable).toBe("false");
    rejectedDetail.final_oos = run;
    rejectedDetail.campaign_spec = { OOS_IS_CONTAMINATED: { what: "Persisted original warning" } };
    await reopenRejected();
    expect(document.querySelector(".quality-warning").textContent).toContain("no valida una ventaja");
    document.querySelector('[data-stage-key="final_oos_m4"]').click();
    document.querySelector("[data-view='combined']").click();
    expect(document.querySelectorAll(".combined-run-chart-host")).toHaveLength(2);
    expect(document.querySelectorAll("#runview .chart-frame")).toHaveLength(2);
    expect(document.querySelector("#runview .comparison-card").textContent).toContain("100.000");
    expect(document.querySelector("#runview .comparison-card").textContent).not.toContain("100.000 USD");
    expect(shellFake.markers).toHaveLength(0);
    expect(document.querySelector("#runview .comparison-panel").dataset.comparisonAvailable).toBe("false");
  });
});

describe("no-network favicon declarations", () => {
  // Chromium requests `/favicon.ico` from any origin that does not declare an
  // icon, and on these two origins there is no such route: the request is a
  // guaranteed 404 console error. A `data:` href is the smallest declaration
  // that keeps the browser from asking at all, and it needs no asset, route,
  // or CSP relaxation because it never leaves the document.
  const documents = [
    ["React shell", "index.html"],
    ["standalone final-results report", "report/final-results/index.html"],
  ];
  const declaresIcon = (link) => (link.getAttribute("rel") ?? "").toLowerCase().includes("icon");

  it.each(documents)("declares exactly one data: favicon in the %s so the origin is never asked", (_label, relativePath) => {
    const dom = new JSDOM(readFileSync(`${process.cwd()}/${relativePath}`, "utf8"));
    const all = [...dom.window.document.querySelectorAll("link")].filter(declaresIcon);
    // A declaration outside <head> is inert in Chromium: the document still
    // triggers the implicit /favicon.ico request, so requiring the count in
    // both scopes is what makes this guard match the browser rule.
    const inHead = [...dom.window.document.head.querySelectorAll("link")].filter(declaresIcon);
    expect(all).toHaveLength(1);
    expect(inHead).toHaveLength(1);
    expect(inHead[0].getAttribute("rel")).toBe("icon");
    expect(inHead[0].getAttribute("href")).toBe("data:,");
  });
});

afterEach(() => { vi.restoreAllMocks(); window.history.replaceState(null, "", "/"); });

const SUMMARY_VALUE_FIELDS = ["net_profit", "gross_profit", "gross_loss", "profit_factor", "return_to_max_drawdown", "trade_count", "deal_count", "max_drawdown", "max_drawdown_percent", "max_stagnation_days", "expected_payoff", "win_rate_percent", "average_win", "average_loss", "final_balance"];
const SUMMARY_TIME_FIELDS = ["first_trade_at", "last_trade_at", "balance_series_starts_at", "balance_series_ends_at"];

function summaryUnit(field) {
  if (field.endsWith("_percent")) return "percent";
  if (field === "max_stagnation_days") return "days";
  if (field === "trade_count" || field === "deal_count") return "count";
  if (field === "profit_factor" || field === "return_to_max_drawdown") return "ratio";
  return "account_currency";
}

// A faithful minimal summary section: the fifteen numeric fields the API serves
// plus the four timestamps, each with the clock it was read on.
function summarySection() {
  return {
    available: true,
    unavailable_reason: null,
    values: SUMMARY_VALUE_FIELDS.map((field) => {
      const unit = summaryUnit(field);
      return {
        field,
        value: field === "net_profit" ? 1234.5 : 1,
        status: "available",
        reason: "performance_summary_naive_broker_time",
        unit,
        basis: "performance-summary-v1",
        population: "closing_deal_rows",
        currency: unit === "account_currency" ? "USD" : null,
      };
    }),
    timestamps: SUMMARY_TIME_FIELDS.map((field) => ({
      field,
      value: field === "balance_series_starts_at" ? "2024-01-01T00:00:00" : "2024-01-01T00:02:00",
      status: "available",
      reason: "performance_summary_naive_broker_time",
      clock: "broker_server_naive_unknown_offset",
    })),
    time_context: {
      clock: "broker_server_naive_unknown_offset",
      clock_reason: "summary_times_are_the_report_own_naive_broker_timestamps",
      window_from: "2024-01-01",
      window_to: "2024-03-01",
      window_status: "available",
      window_reason: "dispatch_supplied_measured_window",
    },
  };
}

function withSummaryField(section, field, patch) {
  return { ...section, values: section.values.map((item) => item.field === field ? { ...item, ...patch } : item) };
}

function snapshotPayload(overrides = {}) {
  return {
    snapshot: {
      available: true,
      unavailable_reason: null,
      identity: {
        candidate_id: "20260804-eurusd-d1-rsi2-connors-001",
        run_identity: "9f1c",
        stage: "in-sample",
        role: "initial_is",
        attempt_identity: null,
        schema_version: 1,
        calculation_version: "backtest-snapshot-v1",
        rich_calculation_version: "backtest-rich-v1",
      },
      evidence: {
        report_sha256: "a".repeat(64),
        raw_report_sha256: "a".repeat(64),
        raw_report_byte_length: 4096,
        evidence_locator: "fixture:retained-native-report",
        snapshot_created_at_utc: "2026-09-30T12:00:00Z",
        recorded_at_utc: "2026-09-30T12:00:00Z",
        persisted_generations: 1,
      },
      context: {
        model: { value: null, status: "unavailable", reason: "execution_model_is_not_evidenced_by_this_run", source_ref: null },
        configured_start: { value: "2024-01-01T00:00:00Z", status: "available", reason: "declared_campaign_window_start", source_ref: "campaign:c#declared_train_window" },
        configured_end: { value: "2024-03-01T00:00:00Z", status: "available", reason: "declared_campaign_window_end", source_ref: "campaign:c#declared_train_window" },
        configured_clock: { value: "declared_campaign_window_utc", status: "available", reason: "campaign_window_is_a_declared_utc_contract", source_ref: "campaign:c#declared_train_window" },
        observed_clock: { value: "broker_server_naive_unknown_offset", status: "available", reason: "source_evidenced", source_ref: "sha256:a#Deals:time" },
      },
      groups: [
        { key: "economy", label: "Economía", metrics: [
          { registry: "rich", identifier: "net_profit", meaning: "Beneficio neto <script>", unit: "account_currency", source: "rtb_derived", basis: "signed_economics", formula_version: "performance-summary-v1", curve_basis: "balance", count_basis: "closing_deal_rows", window_basis: "full_report_window", value: 1234.5, status: "available", reason: "reused_rtb_derivation", currency: "USD", sample_size: 130, sample_basis: "closing_deal_rows", quality_flags: [] },
          { registry: "rich", identifier: "profit_factor", meaning: "Factor de beneficio", unit: "ratio", source: "rtb_derived", basis: "nonnegative_ratio", formula_version: "performance-summary-v1", curve_basis: "balance", count_basis: "closing_deal_rows", window_basis: "full_report_window", value: null, status: "unavailable", reason: "undefined_for_this_sample", currency: null, sample_size: null, sample_basis: "not_applicable", quality_flags: [] },
        ] },
        { key: "trades", label: "Operaciones y muestras", metrics: [
          { registry: "native", identifier: "incomplete_trade_count", meaning: "Aperturas sin cierre completo", unit: "count", source: "rtb_derived", basis: "incomplete_opening_lifecycle", formula_version: "pairer-volume-lifecycle-v1", curve_basis: "not_applicable", count_basis: "incomplete_opening_lifecycle", window_basis: "full_report_window", value: 0, status: "available", reason: "unambiguous_ordered_volume_closure", currency: null, sample_size: 130, sample_basis: "source_deal_rows", quality_flags: [] },
          { registry: "native", identifier: "completed_trade_count", meaning: "Ciclos completos", unit: "count", source: "rtb_derived", basis: "completed_round_trip", formula_version: "pairer-volume-lifecycle-v1", curve_basis: "not_applicable", count_basis: "completed_round_trip", window_basis: "full_report_window", value: 65, status: "available", reason: "unambiguous_ordered_volume_closure", currency: null, sample_size: 130, sample_basis: "source_deal_rows", quality_flags: [] },
        ] },
        { key: "integrity", label: "Atribución y exposición", metrics: [
          { registry: "rich", identifier: "orphan_count", meaning: "Tramos emparejados marcados como huérfanos", unit: "count", source: "rtb_derived", basis: "nonnegative_count", formula_version: "reporting-integrity-v1", curve_basis: "balance", count_basis: "paired_net_slices", window_basis: "full_report_window", value: 0, status: "available", reason: "reused_rtb_derivation", currency: null, sample_size: 11, sample_basis: "paired_net_slices", quality_flags: [] },
        ] },
      ],
      panels: [
        { key: "paired_net_significance", label: "Error de muestreo", kind: "significance", status: "available", reason: "wald_interval_on_paired_net_hit_rate", references: [], rows: [
          { key: "interval", label: "Intervalo", is_empty: false, measures: [
            { name: "margin_percentage_points", unit: "percent", value: -0.66, status: "available", reason: "net_hit_rate_margin" },
            { name: "confidence_low_percent", unit: "percent", value: null, status: "unavailable", reason: "undefined_for_this_sample" },
          ] },
        ], flags: [
          { identifier: "interval_contains_breakeven", meaning: "El intervalo contiene el equilibrio", value: true, status: "available", reason: "evidenced_boolean" },
        ] },
        { key: "declared_cost_scenario", label: "Escenario de costos declarado", kind: "costs", status: "not_applicable", reason: "no_cost_model_was_declared_for_this_run", references: [], rows: [], flags: [] },
      ],
      notes: ["Balance samples are realized balance, not floating equity."],
      summary: summarySection(),
      ...overrides,
    },
  };
}

describe("retained extension detail renderer", () => {
  it("renders grouped metrics with unit, basis, source, availability and denominators", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: false, status: 503, json: () => Promise.resolve({}) })));
    const { phaseSnapshotHtml, snapshotStatusLabel, snapshotUnitLabel } = await import("./page.js");
    expect(snapshotStatusLabel("available")).toBe("Disponible");
    expect(snapshotStatusLabel("unknown-state")).toBe("unknown-state");
    expect(snapshotUnitLabel("account_currency")).toBe("Moneda de la cuenta");
    expect(snapshotUnitLabel("weird-unit")).toBe("weird-unit");

    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml("exploratory-is", snapshotPayload());
    expect(host.querySelector(".snapshot-block").dataset.snapshotAvailable).toBe("true");
    expect(host.querySelector(".snapshot-technical").textContent).toContain("backtest-rich-v1");
    expect(host.querySelectorAll(".snapshot-metric")).toHaveLength(snapshotPayload().snapshot.groups.flatMap((group) => group.metrics).length);
    const economy = host.querySelector("[data-group='economy']");
    expect(economy.querySelector("[data-metric='net_profit']").textContent).toContain("1234,5 USD");
    expect(economy.querySelector("[data-metric='net_profit']").textContent).toContain("signed_economics");
    expect(economy.querySelector("[data-metric='net_profit']").textContent).toContain("performance-summary-v1");
    expect(economy.querySelector("[data-metric='net_profit']").textContent).toContain("n = 130");
    expect(economy.querySelector("[data-metric='net_profit']").textContent).toContain("closing_deal_rows");
    expect(economy.querySelector("[data-metric='profit_factor']").textContent).toContain("undefined_for_this_sample");
    expect(economy.querySelector("[data-metric='profit_factor']").textContent).toContain("No disponible");
    expect(host.querySelector("[data-group='trades']").textContent).toContain("Recuento");
    expect(host.querySelector(".snapshot-context").textContent).toContain("execution_model_is_not_evidenced_by_this_run");
    expect(host.querySelector(".snapshot-context").textContent).toContain("declared_campaign_window_utc");
    expect(host.querySelector(".snapshot-evidence").textContent).toContain("4096");
    expect(host.querySelector(".snapshot-evidence").textContent).toContain("a".repeat(64));
    expect(host.querySelector("[data-panel='paired_net_significance']").textContent).toContain("margin_percentage_points: -0,66");
    expect(host.querySelector("[data-panel='paired_net_significance']").textContent).toContain("confidence_low_percent: —");
    expect(host.querySelector("[data-panel='paired_net_significance']").textContent).toContain("Sí");
    expect(host.querySelector("[data-panel='declared_cost_scenario']").textContent).toContain("no_cost_model_was_declared_for_this_run");
    expect(host.querySelector(".snapshot-notes").textContent).toContain("floating equity");
    expect(host.textContent).not.toContain("{\"");
    expect(host.innerHTML).toContain("&lt;script&gt;");
    expect(host.querySelectorAll("script")).toHaveLength(0);
  });

  it("labels each sample population in Spanish and never invents one", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: false, status: 503, json: () => Promise.resolve({}) })));
    const { phaseSnapshotHtml, snapshotPopulationLabel } = await import("./page.js");
    expect(snapshotPopulationLabel("paired_net_slices")).toContain("cierres parciales");
    expect(snapshotPopulationLabel("completed_operation")).toContain("contadas una vez");
    expect(snapshotPopulationLabel("invented_population")).toBe("");

    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml("exploratory-is", snapshotPayload());
    const orphan = host.querySelector("[data-metric='orphan_count']");
    // The raw token stays visible beside its Spanish reading, and the reading names
    // the SLICE population rather than a count of finished operations.
    expect(orphan.textContent).toContain("paired_net_slices");
    expect(orphan.textContent).toContain("cierres parciales");
    expect(orphan.textContent).toContain("n = 11");
    // The summary section labels its own populations the same way, so no reader has
    // to decode a token in one section that the next section translates.
    // The closing-deal population is named after the DEAL ROWS it counts, and the
    // completed-operation population is the only one that says "operaciones
    // completadas": a closing deal is one report row, a completed operation is a
    // provable full lifecycle, and a paired slice is a third thing again.
    expect(snapshotPopulationLabel("closing_deal_rows")).toContain("deals de cierre");
    expect(snapshotPopulationLabel("closing_deal_rows")).not.toContain("operaciones");
    expect(snapshotPopulationLabel("winning_closing_deal_rows")).toContain(
      "deals de cierre ganadores"
    );
    expect(snapshotPopulationLabel("losing_closing_deal_rows")).toContain(
      "deals de cierre perdedores"
    );
    expect(snapshotPopulationLabel("completed_operation")).toContain("operaciones completadas");
    expect(host.querySelector("[data-field='net_profit']").textContent).toContain(
      "deals de cierre (bruto)"
    );
    expect(host.querySelector("[data-field='trade_count']").textContent).toContain(
      "Deals de cierre contados"
    );
    const completed = host.querySelector("[data-metric='completed_trade_count']");
    expect(completed.textContent).toContain("completed_round_trip");
    expect(completed.textContent).toContain("ciclo completo");
    expect(completed.textContent).not.toContain("cierres parciales");

    // An unknown population has no label, and none is fabricated for it -- for the
    // count basis AND for the sample basis, so the row cannot show a translated
    // population under an untranslatable one.
    const unknown = snapshotPayload();
    unknown.snapshot.groups[2].metrics[0].count_basis = "invented_population";
    unknown.snapshot.groups[2].metrics[0].sample_basis = "invented_population";
    const other = document.createElement("div");
    other.innerHTML = phaseSnapshotHtml("exploratory-is", unknown);
    expect(other.querySelector("[data-metric='orphan_count']").textContent).toContain(
      "invented_population"
    );
    expect(other.textContent).not.toContain("cierres parciales");
  });

  it("states the absence of the extension and of an unreadable payload", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: false, status: 503, json: () => Promise.resolve({}) })));
    const { phaseSnapshotHtml } = await import("./page.js");
    const legacy = document.createElement("div");
    legacy.innerHTML = phaseSnapshotHtml("exploratory-is", { label: "IS exploratorio M1", available: true });
    expect(legacy.querySelector(".snapshot-absent").textContent).toContain("extensión no registrada");

    const missing = document.createElement("div");
    missing.innerHTML = phaseSnapshotHtml("exploratory-is", {
      snapshot: { available: false, unavailable_reason: "no_retained_extension_for_this_run" },
    });
    expect(missing.querySelector("[data-snapshot-available='false']").textContent).toContain(
      "no_retained_extension_for_this_run"
    );
    expect(missing.querySelectorAll(".snapshot-metric")).toHaveLength(0);
  });

  it("renders the nineteen summary fields with their clock, window and basis", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: false, status: 503, json: () => Promise.resolve({}) })));
    const { phaseSnapshotHtml } = await import("./page.js");
    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml("exploratory-is", snapshotPayload());

    const section = host.querySelector(".snapshot-summary");
    expect(section.dataset.summaryAvailable).toBe("true");
    expect(section.querySelectorAll(".snapshot-summary-values .snapshot-summary-row")).toHaveLength(15);
    expect(section.querySelectorAll(".snapshot-summary-times .snapshot-summary-row")).toHaveLength(4);
    const net = section.querySelector("[data-field='net_profit']");
    expect(net.textContent).toContain("Beneficio neto");
    expect(net.textContent).toContain("1234,5 USD");
    expect(net.textContent).toContain("performance-summary-v1");
    expect(net.textContent).toContain("closing_deal_rows");
    expect(net.textContent).toContain("Moneda de la cuenta");
    // The two time ranges stay visibly different, and each names its own clock.
    const firstTrade = section.querySelector("[data-field='first_trade_at']");
    const balanceStart = section.querySelector("[data-field='balance_series_starts_at']");
    expect(firstTrade.textContent).toContain("2024-01-01T00:02:00");
    expect(balanceStart.textContent).toContain("2024-01-01T00:00:00");
    expect(balanceStart.textContent).toContain("depósito inicial");
    expect(firstTrade.textContent).toContain("broker_server_naive_unknown_offset");
    expect(section.querySelector(".snapshot-time-context").textContent).toContain("2024-01-01 → 2024-03-01");
    expect(section.querySelector(".snapshot-time-context").textContent).toContain("dispatch_supplied_measured_window");
    expect(section.textContent).toContain("no la primera operación");
  });

  it("rejects malformed reported timestamps and preserves calendar components across host timezones", async () => {
    const { phaseSnapshotHtml } = await import("./page.js");
    const originalTZ = process.env.TZ;
    try {
      for (const timezone of ["UTC", "America/New_York"]) {
        process.env.TZ = timezone;
        const payload = snapshotPayload();
        payload.snapshot.summary.timestamps[0].value = "2024-02-31T25:61:00Z";
        const host = document.createElement("div");
        host.innerHTML = phaseSnapshotHtml("exploratory-is", payload);
        const firstTrade = host.querySelector("[data-field='first_trade_at']");
        expect(firstTrade.textContent).toContain("Fecha no disponible");
        expect(firstTrade.textContent).toContain("formato de fecha inválido");
        expect(firstTrade.textContent).not.toContain("31/02/2024");
        expect(firstTrade.textContent).toContain("2024-02-31T25:61:00Z");
        const stable = snapshotPayload();
        const stableHost = document.createElement("div");
        stableHost.innerHTML = phaseSnapshotHtml("exploratory-is", stable);
        expect(stableHost.querySelector("[data-field='first_trade_at']").textContent).toContain("01/01/2024 00:02");
      }
    } finally {
      if (originalTZ === undefined) delete process.env.TZ;
      else process.env.TZ = originalTZ;
    }
  });

  it("never labels an unavailable value as a measured zero", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: false, status: 503, json: () => Promise.resolve({}) })));
    const { phaseSnapshotHtml } = await import("./page.js");
    // A legacy payload whose reused integrity list was copied with its filler zero
    // while the classification that would have measured it never ran.
    const nested = withSummaryField(summarySection(), "max_stagnation_days", {
      value: 0,
      status: "unavailable",
      reason: "orphan_classification_unavailable:too_few_trades",
    });
    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml("exploratory-is", snapshotPayload({ summary: nested }));
    const refusing = host.querySelector("[data-field='max_stagnation_days']");
    expect(refusing.textContent).toContain("orphan_classification_unavailable:too_few_trades");
    // No digit may appear where a refused value is shown: a filler zero from a
    // legacy payload must not read as a measurement.
    expect(refusing.querySelector(".snapshot-summary-value").textContent).not.toMatch(/[0-9]/);
    // A real zero IS a result and keeps its zero.
    const measured = withSummaryField(summarySection(), "trade_count", { value: 0 });
    const other = document.createElement("div");
    other.innerHTML = phaseSnapshotHtml("exploratory-is", snapshotPayload({ summary: measured }));
    expect(other.querySelector("[data-field='trade_count'] .snapshot-summary-value").textContent).toBe("0");
  });

  it("states the absence of the summary section by name", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: false, status: 503, json: () => Promise.resolve({}) })));
    const { phaseSnapshotHtml } = await import("./page.js");
    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml("exploratory-is", snapshotPayload({
      summary: {
        available: false,
        unavailable_reason: "this_extension_version_predates_the_summary_section",
        values: [],
        timestamps: [],
        time_context: null,
      },
    }));
    const section = host.querySelector(".snapshot-summary");
    expect(section.dataset.summaryAvailable).toBe("false");
    expect(section.textContent).toContain("this_extension_version_predates_the_summary_section");
    expect(section.querySelectorAll(".snapshot-summary-row")).toHaveLength(0);
  });

  it("shows the declared role and its own run identity, never another role's", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: false, status: 503, json: () => Promise.resolve({}) })));
    const { phaseSnapshotHtml } = await import("./page.js");
    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml("exploratory-is", snapshotPayload());
    const identity = host.querySelector(".snapshot-identity").textContent;
    expect(identity).toContain("initial_is");
    expect(identity).toContain("9f1c");
    expect(identity).toContain("No aplica");
  });
});

// The role contract of the existing narrative page: every phase, the persisted RunRole
// it owns and the fixture that proves it. The role ids are DERIVED from the persisted
// contract file, and the fixture map is keyed BY role, so a role added to the contract
// fails the coverage assertion below instead of silently losing its coverage.
const CONTRACT_SOURCE = readFileSync(`${process.cwd()}/../backend/src/rtb/backtest_snapshot_contract.py`, "utf8");

function contractRunRoles(source) {
  const block = source.split("class RunRole(StrEnum):")[1]?.split("\nclass ")[0] ?? "";
  return [...block.matchAll(/^ {4}([A-Z][A-Z0-9_]*) = "([a-z0-9_]+)"$/gm)].map((match) => match[2]);
}

const RUN_ROLE_IDS = contractRunRoles(CONTRACT_SOURCE);
const ROLE_SCENARIOS = {
  initial_is: { phase: "exploratory-is", heading: "IS exploratorio M1", sentinel: 111.5, attempt: null },
  selected_is: { phase: "selected-is", heading: "IS revalidado M4", sentinel: 222.5, attempt: "attempt-selected_is" },
  final_oos: { phase: "final-oos", heading: "OOS final M4", sentinel: 333.5, attempt: "attempt-final_oos" },
};
const ATTEMPT_BEARING_ROLES = RUN_ROLE_IDS.filter((role) => ROLE_SCENARIOS[role].attempt !== null);

// The SAME role-aware extension payload for each existing phase, each carrying a value
// ONLY that role measured, so a card can be shown to render its own role's retained
// evidence and never another role's.
function roleFixture(role, sentinel) {
  const payload = snapshotPayload();
  payload.snapshot.identity = {
    ...payload.snapshot.identity,
    role,
    candidate_id: `candidate-${role}`,
    run_identity: `run-${role}`,
    attempt_identity: role === "initial_is" ? null : `attempt-${role}`,
  };
  payload.snapshot.groups[0].metrics[0].value = sentinel;
  return payload.snapshot;
}

function roleRun(role) {
  return { capital: { available: true, initial: 10000 }, snapshot: roleFixture(role, ROLE_SCENARIOS[role].sentinel) };
}

describe("retained extension detail for every declared run role", () => {
  it("declares exactly one phase and one scenario per persisted run role", async () => {
    const { SNAPSHOT_PHASE_CONTRACT } = await import("./page.js");
    expect(RUN_ROLE_IDS.length).toBeGreaterThan(0);
    expect(Object.keys(ROLE_SCENARIOS).sort()).toEqual([...RUN_ROLE_IDS].sort());
    const phases = Object.entries(SNAPSHOT_PHASE_CONTRACT);
    expect(phases.map(([, value]) => value.role).sort()).toEqual([...RUN_ROLE_IDS].sort());
    phases.forEach(([phase, value]) => {
      expect(ROLE_SCENARIOS[value.role].phase).toBe(phase);
      expect(ROLE_SCENARIOS[value.role].heading).toBe(value.heading);
    });
    // The two decisive roles carry an authenticated attempt; the initial role carries
    // the no-attempt sentinel, so the professional refusal cases are derived too.
    expect(ATTEMPT_BEARING_ROLES).toEqual(RUN_ROLE_IDS.filter((role) => role !== "initial_is"));
  });

  it.each(RUN_ROLE_IDS)("renders the %s role with its own heading, context, provenance and units", async (role) => {
    const { phaseSnapshotHtml } = await import("./page.js");
    const { phase, heading, sentinel } = ROLE_SCENARIOS[role];
    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml(phase, roleRun(role));
    const block = host.querySelector(".snapshot-block");
    expect(block.dataset.snapshotRole).toBe(role);
    expect(block.dataset.snapshotExpectedRole).toBe(role);
    expect(block.dataset.snapshotPhase).toBe(phase);
    expect(block.dataset.snapshotAvailable).toBe("true");
    expect(block.querySelector(".snapshot-head h4").textContent).toBe(`Detalle ampliado del ${heading}`);
    expect(block.querySelector(".snapshot-technical").textContent).toContain("backtest-snapshot-v1");
    expect(block.querySelector(".snapshot-technical").textContent).toContain("backtest-rich-v1");
    const identity = block.querySelector(".snapshot-identity").textContent;
    expect(identity).toContain(role);
    expect(identity).toContain(`candidate-${role}`);
    expect(identity).toContain(`run-${role}`);
    expect(identity).toContain(ROLE_SCENARIOS[role].attempt ?? "No aplica");
    // The value ONLY this role measured, with its source, unit and count basis.
    const net = block.querySelector("[data-group='economy'] [data-metric='net_profit']");
    expect(net.textContent).toContain(formatSpanishNumber(sentinel));
    expect(net.textContent).toContain("rtb_derived");
    expect(net.textContent).toContain("signed_economics");
    expect(net.textContent).toContain("performance-summary-v1");
    expect(net.textContent).toContain("closing_deal_rows");
    expect(net.textContent).toContain("deals de cierre (bruto)");
    expect(net.textContent).toContain("Moneda de la cuenta");
    expect(block.querySelector("[data-group='trades']").textContent).toContain("Recuento");
    // An unevidenced execution model stays unknown, and it is never model 0.
    const model = block.querySelector("[data-fact='model']");
    expect(model.textContent).toContain("execution_model_is_not_evidenced_by_this_run");
    expect(model.textContent).toContain("—");
    expect(model.querySelector("dd").textContent).not.toMatch(/[0-9]/);
    expect(block.querySelector("[data-fact='report_symbol']")).not.toBeNull();
    // The nineteen summary fields keep the report's OWN naive broker clock.
    expect(block.querySelectorAll(".snapshot-summary-values .snapshot-summary-row")).toHaveLength(15);
    expect(block.querySelectorAll(".snapshot-summary-times .snapshot-summary-row")).toHaveLength(4);
    const clock = block.querySelector(".snapshot-summary-times [data-field='first_trade_at']");
    expect(clock.textContent).toContain("2024-01-01T00:02:00");
    expect(clock.textContent).toContain("broker_server_naive_unknown_offset");
    expect(clock.textContent).not.toContain("UTC");
    expect(block.querySelector(".snapshot-time-context").textContent).toContain("dispatch_supplied_measured_window");
    // The run's OWN persisted capital, and no currency this payload does not carry.
    const capital = block.querySelector("[data-fact='capital']").textContent;
    expect(capital).toContain("10.000");
    expect(capital).not.toContain("USD");
    // No other role's measurement is presented as this role's.
    for (const [otherRole, scenario] of Object.entries(ROLE_SCENARIOS)) {
      if (otherRole !== role) expect(block.textContent).not.toContain(formatSpanishNumber(scenario.sentinel));
    }
  });

  it("shows retained measure units, refusal reasons and consequential metric quality at their own entries", async () => {
    document.body.innerHTML = comparisonPageSkeleton();
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ total: 0, counters: { total: 0, approved: 0, rejected: 0 }, source_coverage: [], groups: [], items: [] }) })));
    const { phaseSnapshotHtml } = await import("./page.js");
    const run = roleRun("final_oos");
    run.snapshot.groups[0].metrics[0].quality_flags = ["currency_unavailable"];
    run.snapshot.groups[0].metrics[0].curve_basis = "balance";
    run.snapshot.groups[0].metrics[0].window_basis = "full_report_window";
    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml("final-oos", run);
    const measures = host.querySelector("[data-panel='paired_net_significance'] [data-row='interval']");
    expect(measures.textContent).toContain("Porcentaje");
    expect(measures.textContent).toContain("undefined_for_this_sample");
    const metric = host.querySelector("[data-group='economy'] [data-metric='net_profit']");
    expect(metric.textContent).toContain("currency_unavailable");
    expect(metric.textContent).toContain("full_report_window");
    expect(metric.textContent).toContain("balance");
  });

  it.each(RUN_ROLE_IDS)("refuses to present a %s payload under a phase it does not own", async (role) => {
    const { phaseSnapshotHtml } = await import("./page.js");
    const foreignRole = RUN_ROLE_IDS.find((candidate) => candidate !== role);
    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml(ROLE_SCENARIOS[foreignRole].phase, roleRun(role));
    const block = host.querySelector(".snapshot-block");
    expect(block.dataset.snapshotAvailable).toBe("false");
    expect(block.dataset.snapshotRole).toBe(role);
    expect(block.dataset.snapshotExpectedRole).toBe(foreignRole);
    expect(block.textContent).toContain(role);
    expect(block.textContent).toContain(foreignRole);
    expect(block.querySelectorAll(".snapshot-metric, .snapshot-identity, .snapshot-evidence, .snapshot-group")).toHaveLength(0);
    expect(block.textContent).not.toContain(formatSpanishNumber(ROLE_SCENARIOS[role].sentinel));
    expect(block.textContent).not.toContain("signed_economics");
    expect(block.textContent).not.toContain("a".repeat(64));
  });

  it("reports an undeclared role instead of picking a card for it, and escapes it", async () => {
    const { phaseSnapshotHtml } = await import("./page.js");
    const payload = roleRun("initial_is");
    payload.snapshot.identity.role = 'initial_is" onmouseover="alert(1)';
    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml("exploratory-is", payload);
    const block = host.querySelector(".snapshot-block");
    expect(block.dataset.snapshotAvailable).toBe("false");
    expect(block.querySelectorAll(".snapshot-metric")).toHaveLength(0);
    expect(host.querySelectorAll("[onmouseover]")).toHaveLength(0);
    expect(host.innerHTML).toContain("&quot;");
    expect(block.textContent).not.toContain(formatSpanishNumber(ROLE_SCENARIOS.initial_is.sentinel));
  });

  it.each(RUN_ROLE_IDS)("states the absence of the extension for the %s phase", async (role) => {
    const { phaseSnapshotHtml } = await import("./page.js");
    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml(ROLE_SCENARIOS[role].phase, { available: true, label: "legacy run" });
    const block = host.querySelector(".snapshot-block");
    expect(block.dataset.snapshotAvailable).toBe("false");
    expect(block.dataset.snapshotRole).toBe(role);
    expect(block.textContent).toContain("extensión no registrada");
    expect(block.textContent).toContain("no se reemplaza por ceros");
    expect(block.querySelectorAll(".snapshot-metric, .snapshot-group")).toHaveLength(0);
  });

  it.each(ATTEMPT_BEARING_ROLES)("states the authenticated-attempt refusal for the %s role", async (role) => {
    const { phaseSnapshotHtml } = await import("./page.js");
    const payload = roleRun(role);
    payload.snapshot = {
      available: false,
      unavailable_reason: "no_authenticated_attempt_binding_for_this_role",
      unavailable_detail: "authenticated_professional_source_is_unresolved",
      identity: null, evidence: null, context: null, groups: [], panels: [], notes: [],
      summary: { available: false, unavailable_reason: "this_extension_version_predates_the_summary_section", values: [], timestamps: [], time_context: null },
    };
    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml(ROLE_SCENARIOS[role].phase, payload);
    const block = host.querySelector(".snapshot-block");
    expect(block.dataset.snapshotAvailable).toBe("false");
    expect(block.textContent).toContain("no_authenticated_attempt_binding_for_this_role");
    expect(block.textContent).toContain("authenticated_professional_source_is_unresolved");
    expect(block.querySelectorAll(".snapshot-metric, .snapshot-summary-row, .snapshot-group")).toHaveLength(0);
  });

  it("refuses each unsupported retained version instead of reading its values", async () => {
    const { phaseSnapshotHtml, SNAPSHOT_SUPPORTED_VERSIONS } = await import("./page.js");
    const unsupported = {
      schema_version: SNAPSHOT_SUPPORTED_VERSIONS.schema + 1,
      calculation_version: `${SNAPSHOT_SUPPORTED_VERSIONS.calculation}-v9`,
      rich_calculation_version: `${SNAPSHOT_SUPPORTED_VERSIONS.rich}-v9`,
    };
    for (const [field, value] of Object.entries(unsupported)) {
      const payload = roleRun("final_oos");
      expect(Object.keys(payload.snapshot.identity)).toContain(field);
      payload.snapshot.identity[field] = value;
      const host = document.createElement("div");
      host.innerHTML = phaseSnapshotHtml("final-oos", payload);
      const block = host.querySelector(".snapshot-block");
      expect(block.dataset.snapshotAvailable).toBe("false");
      expect(block.dataset.snapshotRole).toBe("final_oos");
      expect(block.textContent).toContain("no soportada");
      expect(block.textContent).toContain(String(value));
      expect(block.querySelectorAll(".snapshot-metric, .snapshot-summary-row")).toHaveLength(0);
      expect(block.textContent).not.toContain(formatSpanishNumber(ROLE_SCENARIOS.final_oos.sentinel));
    }
  });

  it("keeps a partial retained payload honest: absent facts and an absent summary are stated, never zero", async () => {
    const { phaseSnapshotHtml } = await import("./page.js");
    const payload = roleRun("selected_is");
    payload.snapshot.context = { model: { value: null, status: "unavailable", reason: "execution_model_is_not_evidenced_by_this_run" } };
    payload.snapshot.groups = [];
    payload.snapshot.panels = [];
    payload.snapshot.summary = { available: false, unavailable_reason: "this_extension_version_predates_the_summary_section", values: [], timestamps: [], time_context: null };
    payload.capital = { available: false, unavailable_reason: "persisted opening balance is unavailable" };
    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml("selected-is", payload);
    const block = host.querySelector(".snapshot-block");
    expect(block.dataset.snapshotAvailable).toBe("true");
    expect(block.querySelectorAll(".snapshot-group, .snapshot-summary-row")).toHaveLength(0);
    expect(block.querySelector(".snapshot-summary").textContent).toContain("this_extension_version_predates_the_summary_section");
    const currency = block.querySelector("[data-fact='currency']");
    expect(currency.querySelector("dd").textContent).toContain("—");
    expect(currency.textContent).toContain("motivo no declarado en el contexto retenido");
    expect(currency.querySelector("dd").textContent).not.toMatch(/[0-9]/);
    const capital = block.querySelector("[data-fact='capital']");
    expect(capital.textContent).toContain("persisted opening balance is unavailable");
    expect(capital.querySelector("dd").textContent).not.toContain("10.000");
  });

  it("escapes retained context reasons, provenance and notes as well as metric meanings", async () => {
    const { phaseSnapshotHtml } = await import("./page.js");
    const payload = roleRun("initial_is");
    payload.snapshot.context.model = { value: null, status: "unavailable", reason: '<script>alert("context")</script>', source_ref: null };
    payload.snapshot.evidence.evidence_locator = "<img src=x onerror=alert(1)>";
    payload.snapshot.notes = ['<script>alert("note")</script>'];
    payload.snapshot.groups[0].label = "<i>grupo</i>";
    payload.snapshot.panels[0].label = "<b>panel</b>";
    payload.snapshot.identity.stage = '<script>alert("stage")</script>';
    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml("exploratory-is", payload);
    expect(host.querySelectorAll("script, img, b, i")).toHaveLength(0);
    expect(host.innerHTML).toContain("&lt;script&gt;");
    expect(host.innerHTML).toContain("&lt;img src=x onerror=alert(1)&gt;");
    expect(host.textContent).toContain('<script>alert("context")</script>');
    expect(host.textContent).toContain("<b>panel</b>");
    expect(host.textContent).toContain("<i>grupo</i>");
    // The role-local accents are declared in CSS for every role the contract names.
    const css = readFileSync(`${process.cwd()}/report/final-results/page.css`, "utf8");
    for (const role of RUN_ROLE_IDS) expect(css).toContain(`[data-snapshot-role="${role}"]`);
  });
});

// ---------------------------------------------------------------------------
// the GENUINELY captured chain in the existing narrative sections
// ---------------------------------------------------------------------------
//
// One real three-role funnel drive (fake external MT5 ONLY) whose temporary database
// was closed and reopened, whose two endpoints were read through the real HTTP
// surface. The payloads below are the API's OWN narrative blocks, rendered by this
// page's real renderer -- never a block invented here -- so this surface is pinned to
// the same observation the React dossier and the standalone report are pinned to.
//
// WHERE THE ARTIFACT COMES FROM, in this order -- and the order IS the point:
//   1. `RTB_U4B_REOPEN_PROOF`: an EXPLICIT override naming a full capture. A missing file
//      here FAILS; it is never silently replaced by the committed core, because "the
//      artifact named is not the artifact read" is the one thing this boundary must not
//      absorb.
//   2. `RTB_U4B_REOPEN_PROOF_CORE`: names the CORE the fallback reads, so a control can
//      make the fallback unreachable without deleting anything. A missing file FAILS here
//      for the same reason.
//   3. Otherwise the vitest global setup PROVISIONS a complete capture through the committed
//      producer step and hands it to this suite (`frontend/test/u4b-proof-global-setup.ts`),
//      so gate mode is on: an absent heavy section is REFUSED, never skipped. The committed
//      core is the OFFLINE path, selected by `RTB_U4B_REOPEN_PROOF_CORE`; there the three
//      multi-megabyte sections (`lifecycle_cases`, `pages`, `narrative_blocks`) and every
//      machine-local absolute path are absent, so the labels that read one SKIP -- see
//      `requireSection`, whose reason names the command that restores them.
// No third observation enters by either route: every byte of both artifacts came from
// that one real drive.
const REOPEN_PROOF_CORE = [
  "backend", "tests", "fixtures", "reopen_proof", "u4b-reopen-proof-core.json",
];
/* ONE command restores the full coverage, and every skip and refusal in this file quotes it:
 * the committed runner produces a COMPLETE capture and runs all four surfaces against it
 * with ZERO skips. A skip here is therefore never the end of the story -- it names this. */
const RUN_REOPEN_PROOF = "./.venv/Scripts/python.exe scripts/reopen_proof_run.py";

function reopenProofCorePath() {
  const declared = process.env.RTB_U4B_REOPEN_PROOF_CORE;
  if (declared) {
    if (!existsSync(declared)) {
      throw new Error(
        `RTB_U4B_REOPEN_PROOF_CORE names ${declared}, which is not a file; a declared path is `
        + "never silently replaced by the committed core.",
      );
    }
    return declared;
  }
  for (const base of [process.cwd(), `${process.cwd()}/..`]) {
    const candidate = `${base}/${REOPEN_PROOF_CORE.join("/")}`;
    if (existsSync(candidate)) return candidate;
  }
  return null;
}

function reopenProofPath() {
  const declared = process.env.RTB_U4B_REOPEN_PROOF;
  if (declared) {
    if (!existsSync(declared)) {
      throw new Error(
        `RTB_U4B_REOPEN_PROOF names ${declared}, which is not a file; an explicit override is `
        + "never replaced by the committed core fixture.",
      );
    }
    return declared;
  }
  const core = reopenProofCorePath();
  if (core !== null) return core;
  throw new Error(
    "the after-reopen proof did not resolve: RTB_U4B_REOPEN_PROOF is unset and the committed "
    + `core ${REOPEN_PROOF_CORE.join("/")} was not found from the Vitest root. Run the `
    + `complete capture with: ${RUN_REOPEN_PROOF}`,
  );
}

function capturedProof() {
  return JSON.parse(readFileSync(reopenProofPath(), "utf8"));
}

/* The three multi-megabyte sections the committed core does NOT carry.
 *
 * A label that reads an ABSENT section SKIPS here, naming the command that runs the complete
 * capture, instead of failing on data a checkout deliberately does not ship. The skip is not
 * a silent gap: `scripts/reopen_proof_run.py` runs this whole suite against a complete
 * capture with zero skips, and that is what the reason tells the reader to run.
 *
 * GATE MODE IS THE OPPOSITE ANSWER, on purpose. When the vitest global setup provisioned the
 * capture for this run (`frontend/test/u4b-proof-global-setup.ts`), the artifact was verified
 * COMPLETE before any suite started, so an absent section means the artifact the labels were
 * handed is not the one that was verified -- and a skip there would be the hole `npm test`
 * exists to close. It REFUSES instead: never a skip, never a weakened assertion. */
function gateMode() {
  return process.env.RTB_U4B_REOPEN_PROOF_GATE === "1";
}

function requireSection(context, capture, section) {
  if (capture[section] === undefined) {
    if (gateMode()) {
      throw new Error(
        `the gate's capture omits capture.${section}, which this label requires. In gate `
        + "mode the artifact is verified COMPLETE before the suites run, so a missing section "
        + "here means the artifact the labels were handed is not that capture: "
        + `${process.env.RTB_U4B_REOPEN_PROOF}. A skip on this path is never the answer.`,
      );
    }
    context.skip(
      `the committed core fixture omits capture.${section}; that section is only in the `
      + `complete capture. Run it with: ${RUN_REOPEN_PROOF}`,
    );
  }
}

/* THE NARRATIVE SURFACE'S OWN HALF OF THE GATE'S REFUSAL.
 *
 * Its two `capture.narrative_blocks` labels read a section the committed core omits, so with
 * the gate's capture in hand an absent section is REFUSED here rather than skipped: the
 * artifact was verified complete before this suite ran. A fake context and a fake capture keep
 * the control to milliseconds, and the offline tier (the committed core) still skips. */
describe("the gate handoff that hands the narrative labels their capture", () => {
  it("refuses a required narrative section the gate's capture omits, and still skips it offline", () => {
    const skipped = [];
    const context = { skip: (why) => skipped.push(why) };
    const previous = process.env.RTB_U4B_REOPEN_PROOF_GATE;
    try {
      process.env.RTB_U4B_REOPEN_PROOF_GATE = "1";
      expect(() => requireSection(context, {}, "narrative_blocks")).toThrow(/the gate's capture omits/);
      expect(skipped).toEqual([]);
      process.env.RTB_U4B_REOPEN_PROOF_GATE = "0";
      requireSection(context, {}, "narrative_blocks");
      expect(skipped).toHaveLength(1);
      expect(skipped[0]).toContain("committed core fixture omits");
      expect(skipped[0]).toContain("narrative_blocks");
    } finally {
      if (previous === undefined) delete process.env.RTB_U4B_REOPEN_PROOF_GATE;
      else process.env.RTB_U4B_REOPEN_PROOF_GATE = previous;
    }
  });
});

/** The CALLER-declared context facts the contract itself enumerates.
 *
 * Read from `RunContext`'s own source rather than from a second hand-kept list, so a
 * fact added upstream has to reach this page instead of quietly losing its coverage. */
function contractContextFields() {
  const body = CONTRACT_SOURCE.split("class RunContext(_Frozen):")[1]?.split("\nclass ")[0] ?? "";
  return [...body.matchAll(/^ {4}([a-z_]+):/gm)].map((match) => match[1]);
}

/* The VISIBLE text of one measured value, with the nested unit label removed.
 *
 * The page renders `${measured}${currency}<small class="snapshot-unit">…`, so reading
 * the cell verbatim would compare a measurement against the unit it is labelled with.
 * This strips only the page's OWN nested labels and never recomputes a number. */
function visibleMeasured(cell) {
  const clone = cell.cloneNode(true);
  clone.querySelectorAll("small").forEach((node) => node.remove());
  return clone.textContent ?? "";
}

/* The unit suffix the PAGE ITSELF declares for a metric's unit, in the exact spelling
 * `summaryFieldRow` renders into the same cell (`summaryUnitSuffix`: " %", " ×", " días",
 * and nothing for a count or an account currency). The map is restated here rather than
 * imported because this guard must stay independent of the presenter it checks, and a unit
 * this map does not declare earns NO suffix -- an unknown unit is accepted with the numeral
 * alone, never with a word attached. */
const METRIC_UNIT_SUFFIXES = Object.freeze({ percent: " %", ratio: " ×", days: " días", count: "" });

/* The number a reader sees, parsed back out of the page's own Spanish display format
 * (`.` thousands, `,` decimal), or `null` when the cell holds NO numeric representation.
 * `null` is the point: stripping a dash, an empty cell or a word down to an empty string
 * and letting `Number("")` answer a fabricated ZERO is exactly the false measurement
 * this guard exists to prevent. */
function visibleNumber(text, metric, evidence = false) {
  /* The DECLARED grammar of this page's own presenter (`formatSpanishNumber`, es-ES Intl),
   * and nothing wider: a four-digit number is printed UNGROUPED ("1525") while five digits
   * and up are grouped in threes ("12.345,5"), "," carries the recorded decimals, a numeric
   * body is always present (so a blank, an em-dash or a word is refused instead of being
   * parsed to 0), a count carries no decimals, and the only two suffixes allowed are the
   * metric's OWN currency and then its OWN declared unit suffix -- each stripped only when
   * the payload/metric declares it, and only in the order the row renders them. Nothing
   * else is ever stripped, so a suffix belonging to a DIFFERENT unit ("999 %" on a ratio),
   * an unrelated word ("57 ops") or an invented currency ("1.234,50 EUR") is refused by the
   * letter test and the numeral test below. A grouped numeral is accepted only when EVERY
   * group past the first is exactly three digits. */
  const value = String(text);
  const currency = metric && metric.currency ? ` ${metric.currency}` : "";
  const declaredSuffix = metric ? (METRIC_UNIT_SUFFIXES[metric.unit] ?? "") : "";
  let body = value;
  /* Stripped in REVERSE render order (currency then unit suffix is what the row prints),
   * so "1.234,50 USD" and "999 ×" both reduce to the numeral and anything carrying a foreign
   * suffix keeps it -- and is then refused by the two tests below. */
  for (const own of [declaredSuffix, currency]) {
    if (own && body.endsWith(own)) body = body.slice(0, body.length - own.length);
  }
  if (/[A-Za-z]/.test(body)) {
    return null;
  }
  const decimals = metric && metric.unit === "count" ? "" : evidence ? "(?:,\\d+)?" : "(?:,\\d{1,2})?";
  const numeral = "(?:\\d+|\\d{1,3}(?:\\.\\d{3})+)";
  if (!new RegExp(`^-?${numeral}${decimals}$`).test(body)) return null;
  return Number(body.replace(/\./g, "").replace(",", "."));
}

/* The date and clock a row must DISPLAY for a persisted stamp, specified here from the
 * payload's own calendar fields rather than read back from the code under test: an
 * expectation that asked the page what it renders would agree with any rendering at all, so
 * this oracle is INDEPENDENT of the presenter it checks. `YYYY-MM-DDTHH:MM[:SS]` maps to
 * `DD/MM/YYYY HH:MM`, verbatim in the REPORTED clock -- no timezone is applied and no UTC
 * conversion happens, so a shifted clock fails exactly like a wrong date. */
function displayedCalendarLabel(raw) {
  const match = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/.exec(String(raw ?? ""));
  return match ? `${match[3]}/${match[2]}/${match[1]} ${match[4]}:${match[5]}` : "Fecha no disponible";
}

/* The page's own promise, checked against its own payload: a refused value is a dash with
 * no digits in it and never a fabricated number, a count is shown as its own integer, and
 * a money or ratio figure retains its recorded numeric value.
 *
 * WHAT MUST BE PRESENT IS DECLARED, NOT OPTIONAL. `visibleNumber` only PARSES, and a parser
 * that strips a declared suffix when it happens to be there would accept a cell that omits
 * it -- which is how a value can lose the currency it was measured in and still read as a
 * number. So the suffixes are checked HERE, before the amount: the cell must end with the
 * currency the payload declares and with the unit suffix the page declares for the metric's
 * own unit, in that order; and it must carry NEITHER when the payload declares neither. A
 * foreign currency, a foreign unit and an invented word are all refused.
 *
 * `unitSuffixInValue` states WHERE the page declares the unit for this surface, because the
 * two surfaces differ and neither is changed here: a summary ROW prints it inside the value
 * cell (so it is required there), while a metric CARD prints it in its own nested
 * `.snapshot-unit` label (so a suffix in the card's value cell would be a fabrication and is
 * refused instead). Both directions are strict; no renderer changed. */
function expectVisibleValue(cellText, metric, { unitSuffixInValue = false } = {}) {
  const text = String(cellText);
  if (metric.status !== "available") {
    expect(text.startsWith("—")).toBe(true);
    expect(text).not.toMatch(/[0-9]/);
    return;
  }
  const declaredCurrency = metric.currency ? ` ${metric.currency}` : "";
  const declaredSuffix = METRIC_UNIT_SUFFIXES[metric.unit] ?? "";
  const tail = `${declaredCurrency}${unitSuffixInValue ? declaredSuffix : ""}`;
  expect(text.endsWith(tail), `"${text}" does not end with its declared "${tail}"`).toBe(true);
  const body = tail ? text.slice(0, text.length - tail.length) : text;
  // Nothing beyond the declared tail: a fabricated currency, an unrelated word or a suffix
  // that belongs to another unit leaves letters -- or a known unit token -- in the body.
  expect(body).not.toMatch(/[A-Za-z]/);
  for (const [unit, token] of Object.entries(METRIC_UNIT_SUFFIXES)) {
    if (!token || unit === metric.unit) continue;
    expect(body.endsWith(token), `"${text}" carries the ${unit} suffix`).toBe(false);
  }
  if (!unitSuffixInValue) {
    // A card states its unit in the nested label; a suffix in the value cell is invented.
    for (const token of Object.values(METRIC_UNIT_SUFFIXES)) {
      if (token) expect(text.endsWith(token), `the value cell carries a unit suffix "${token}"`).toBe(false);
    }
  }
  const visible = visibleNumber(text, metric, true);
  expect(visible, `no numeric value was displayed for ${text}`).not.toBeNull();
  if (metric.unit === "count") {
    expect(Number.isInteger(metric.value)).toBe(true);
    expect(visible).toBe(metric.value);
    return;
  }
  expect(visible).toBe(metric.value);
}

describe("the genuinely captured chain in the existing narrative sections", () => {
  it("renders each captured role's real narrative block from its own payload", async (context) => {
    const { phaseSnapshotHtml, SNAPSHOT_PHASE_CONTRACT } = await import("./page.js");
    const capture = capturedProof().capture;
    requireSection(context, capture, "narrative_blocks");
    expect(capture.source).toBe("real_three_role_driver_capture");
    const phaseForRole = (role) =>
      Object.entries(SNAPSHOT_PHASE_CONTRACT).find(([, value]) => value.role === role)?.[0] ?? null;
    const declared = contractContextFields();
    expect(declared.length).toBeGreaterThan(0);
    expect(new Set(declared).size).toBe(declared.length);
    const runIdentities = new Set();
    const digests = new Set();
    const models = new Map();

    for (const [role, block] of Object.entries(capture.narrative_blocks)) {
      const phase = phaseForRole(role);
      expect(phase, `no narrative phase is declared for ${role}`).toBeTruthy();
      const snapshot = block.snapshot;
      const host = document.createElement("div");
      host.innerHTML = phaseSnapshotHtml(phase, block);
      const section = host.querySelector(".snapshot-block");
      // The PHASE decides the card, and this payload's own role is the phase's role.
      expect(section.dataset.snapshotAvailable).toBe("true");
      expect(section.dataset.snapshotRole).toBe(role);
      expect(section.dataset.snapshotExpectedRole).toBe(role);
      expect(section.dataset.snapshotPhase).toBe(phase);
      // The identity the reader resolved, restated from the block's OWN identity.
      const identity = snapshot.identity;
      const identityText = section.querySelector(".snapshot-identity").textContent;
      expect(identityText).toContain(role);
      expect(identityText).toContain(String(identity.run_identity));
      expect(identityText).toContain(identity.attempt_identity ?? "No aplica");
      // The three contract versions this retained row was written under.
      const technical = section.querySelector(".snapshot-technical").textContent;
      expect(technical).toContain(String(identity.schema_version));
      expect(technical).toContain(identity.calculation_version);
      expect(technical).toContain(identity.rich_calculation_version);
      // EVERY declared context fact travels: each one is carried by this role's own
      // extension AND rendered from its own value or its own explicit absence.
      for (const name of declared) {
        expect(Object.keys(snapshot.context)).toContain(name);
      }
      const facts = new Map();
      for (const node of section.querySelectorAll("[data-fact]")) {
        facts.set(node.getAttribute("data-fact"), node);
      }
      for (const name of declared) {
        expect(facts.has(name), `no context fact was rendered for ${name}`).toBe(true);
      }
      for (const [key, node] of facts) {
        const dd = node.querySelector("dd").textContent;
        if (key === "capital") {
          // The run's OWN persisted capital, never a program-wide default.
          const capital = block.capital;
          if (capital && capital.available !== false && typeof capital.initial === "number") {
            expect(dd).toContain(formatSpanishNumber(capital.initial));
          } else {
            expect(dd).toContain("—");
          }
          continue;
        }
        const fact = snapshot.context[key];
        expect(fact, `the rendered fact ${key} is not in the captured context`).toBeTruthy();
        if (fact.status === "available") {
          expect(dd).toContain(String(fact.value));
        } else {
          expect(dd).toContain("—");
          expect(dd).toContain(fact.reason);
        }
        if (fact.source_ref) {
          // The fact's OWN provenance is displayed, escaped, under the same class the
          // other surfaces use for it.
          expect(node.querySelector("small.snapshot-id").textContent).toBe(fact.source_ref);
        } else {
          // ...and an absent source draws NOTHING rather than an empty element.
          expect(node.querySelector("small.snapshot-id")).toBeNull();
        }
      }
      models.set(role, snapshot.context.model);
      // The nineteen summary fields, from the payload's own section, each with the
      // VISIBLE value, unit, basis, population and status this page draws for it.
      const { snapshotStatusLabel, snapshotUnitLabel, snapshotPopulationLabel } =
        await import("./page.js");
      const summary = snapshot.summary;
      expect(summary.available).toBe(true);
      expect(section.querySelectorAll(".snapshot-summary-values .snapshot-summary-row"))
        .toHaveLength(summary.values.length);
      for (const item of summary.values) {
        const row = section.querySelector(`[data-field="${item.field}"]`);
        expect(row, `no summary row was rendered for ${item.field}`).not.toBeNull();
        const cell = row.querySelector(".snapshot-summary-value");
        expectVisibleValue(visibleMeasured(cell), item, { unitSuffixInValue: true });
        expect(row.querySelector(".snapshot-unit").textContent)
          .toContain(snapshotUnitLabel(item.unit));
        expect(row.textContent).toContain(snapshotStatusLabel(item.status));
        expect(row.textContent).toContain(item.basis);
        expect(row.textContent).toContain(item.population);
        if (snapshotPopulationLabel(item.population)) {
          expect(row.textContent).toContain(snapshotPopulationLabel(item.population));
        }
        if (item.status !== "available") {
          expect(row.textContent).toContain(item.reason);
        }
      }
      expect(section.querySelectorAll(".snapshot-summary-times .snapshot-summary-row"))
        .toHaveLength(summary.timestamps.length);
      for (const item of summary.timestamps) {
        const row = section.querySelector(`[data-field="${item.field}"]`);
        expect(row, `no summary timestamp was rendered for ${item.field}`).not.toBeNull();
        const cell = row.querySelector(".snapshot-summary-value").textContent;
        /* EXACT equality against the independent oracle above, never containment: a label for
         * another day or a shifted clock cannot pass as this row's value, and no timezone is
         * applied to the reported clock. */
        expect(cell).toBe(item.status === "available" ? displayedCalendarLabel(item.value) : "—");
        if (item.status === "available") {
          /* The raw persisted stamp is UNCHANGED and still required in this row's own
           * technical metadata, beside the clock the stamp was reported on, so the label the
           * cell shows never replaces the provenance. */
          expect(cell).not.toBe(String(item.value));
          expect(row.textContent).toContain(`timestamp original: ${item.value}`);
          expect(row.textContent).toContain(`reloj original: ${item.clock || "no documentado"}`);
        }
        if (item.clock) expect(row.textContent).toContain(String(item.clock));
      }
      // ...and the clock and the exact window it was read over.
      const timeContext = summary.time_context;
      const contextText = section.querySelector(".snapshot-time-context").textContent;
      expect(contextText).toContain(String(timeContext.clock));
      expect(contextText).toContain(String(timeContext.clock_reason));
      expect(contextText).toContain(String(timeContext.window_reason));
      if (timeContext.window_from && timeContext.window_to) {
        expect(contextText).toContain(`${timeContext.window_from} → ${timeContext.window_to}`);
      }
      // Every retained metric, on the page, under its own group, with the VISIBLE
      // value, unit label, status, sample and population this page draws for it.
      let metrics = 0;
      for (const group of snapshot.groups) {
        for (const metric of group.metrics) {
          const card = section.querySelector(
            `[data-group="${group.key}"] [data-metric="${metric.identifier}"]`,
          );
          expect(card, `no metric card was rendered for ${metric.identifier}`).not.toBeNull();
          expectVisibleValue(
            visibleMeasured(card.querySelector(".snapshot-metric-value")), metric,
          );
          expect(card.querySelector(".snapshot-unit").textContent)
            .toContain(snapshotUnitLabel(metric.unit));
          expect(card.textContent).toContain(snapshotStatusLabel(metric.status));
          expect(card.textContent).toContain(metric.meaning);
          expect(card.textContent).toContain(metric.basis);
          if (metric.count_basis) {
            expect(card.textContent).toContain(metric.count_basis);
            if (snapshotPopulationLabel(metric.count_basis)) {
              expect(card.textContent).toContain(snapshotPopulationLabel(metric.count_basis));
            }
          }
          if (metric.sample_size != null) {
            expect(card.textContent).toContain(String(metric.sample_size));
            expect(card.textContent).toContain(metric.sample_basis);
          }
          if (metric.formula_version) {
            expect(card.textContent).toContain(metric.formula_version);
          }
          if (metric.status !== "available") {
            expect(card.textContent).toContain(metric.reason);
          }
          if (metric.status === "available" && metric.value === 0) {
            // A measurable zero is a RESULT: it stays a number and is never drawn as the
            // dash an absence gets.
            expect(visibleMeasured(card.querySelector(".snapshot-metric-value")))
              .toMatch(/^0(?:[,.]0+)?$/);
          }
          metrics += 1;
        }
      }
      expect(metrics).toBeGreaterThan(0);
      // The retained evidence digests travel with the values they describe.
      const evidence = section.querySelector(".snapshot-evidence").textContent;
      for (const digest of [
        snapshot.evidence.report_sha256,
        snapshot.evidence.snapshot_content_sha256,
        snapshot.evidence.rich_content_sha256,
      ]) {
        expect(evidence).toContain(digest);
      }
      runIdentities.add(identity.run_identity);
      digests.add(snapshot.evidence.snapshot_content_sha256);
    }

    // Three roles, three measurements -- distinct identities and content digests.
    expect(runIdentities.size).toBe(3);
    expect(digests.size).toBe(3);
    // The SAME fact means different things per role, from each role's own evidence: the
    // two decisive runs carry model 4 while the exploratory one carries an absence.
    expect(models.get("initial_is").status).not.toBe("available");
    expect(models.get("initial_is").value).toBeNull();
    for (const [role, model] of models) {
      if (role === "initial_is") continue;
      expect(model.status).toBe("available");
      expect(model.value).toBe(4);
    }
  });

  it("keeps every captured role's narrative block free of a sibling's evidence", async (context) => {
    const { phaseSnapshotHtml, SNAPSHOT_PHASE_CONTRACT } = await import("./page.js");
    const capture = capturedProof().capture;
    requireSection(context, capture, "narrative_blocks");
    const phaseForRole = (role) =>
      Object.entries(SNAPSHOT_PHASE_CONTRACT).find(([, value]) => value.role === role)?.[0] ?? null;
    const blocks = Object.entries(capture.narrative_blocks);
    expect(blocks).toHaveLength(3);
    for (const [role, block] of blocks) {
      const host = document.createElement("div");
      host.innerHTML = phaseSnapshotHtml(phaseForRole(role), block);
      const text = host.textContent;
      for (const [siblingRole, sibling] of blocks) {
        if (siblingRole === role) continue;
        expect(text).not.toContain(sibling.snapshot.evidence.snapshot_content_sha256);
        expect(text).not.toContain(String(sibling.snapshot.identity.run_identity));
      }
    }
  });

  it("displays each fact's own escaped provenance and nothing when it is absent", async () => {
    /* The retained context is the ONLY place a run's configured/observed facts are
     * evidenced, so each fact's own locator is part of what the operator has to be able to
     * read -- and it is untrusted text, copied into an HTML document. */
    const { phaseSnapshotHtml } = await import("./page.js");
    const hostile = "</small></dd><img src=x onerror=alert(1)>";
    const payload = roleRun("initial_is");
    payload.snapshot.context = {
      timeframe: {
        value: "H1", status: "available", reason: "observed_post_run_ea_timeframe",
        source_ref: "receipt:abc#post_run_evidence.actual_period",
      },
      model: {
        value: null, status: "unavailable",
        reason: "execution_model_is_not_evidenced_by_this_run", source_ref: null,
      },
      observed_start: {
        value: "2020-01-01", status: "available", reason: "source_evidenced",
        source_ref: hostile,
      },
    };
    const host = document.createElement("div");
    host.innerHTML = phaseSnapshotHtml("exploratory-is", payload);
    const section = host.querySelector(".snapshot-block");

    // SOURCED: the fact's own locator is shown, beside the value it describes.
    const timeframe = section.querySelector("[data-fact='timeframe']");
    expect(timeframe.querySelector("small.snapshot-id").textContent)
      .toBe("receipt:abc#post_run_evidence.actual_period");
    expect(timeframe.querySelector("dd").textContent).toContain("H1");

    // MISSING: an absent source draws nothing -- not an empty element, and not a
    // plausible-looking default -- while the fact's own absence stays stated.
    const model = section.querySelector("[data-fact='model']");
    expect(model.querySelector("small.snapshot-id")).toBeNull();
    expect(model.querySelector("dd").textContent).toContain("—");
    expect(model.textContent).toContain("execution_model_is_not_evidenced_by_this_run");
    expect(model.textContent).toContain("No disponible");

    // HOSTILE: the locator stays TEXT inside its own cell.
    const observed = section.querySelector("[data-fact='observed_start']");
    expect(section.querySelectorAll("img")).toHaveLength(0);
    expect(observed.querySelector("small.snapshot-id").textContent).toBe(hostile);
    expect(observed.innerHTML).toContain("&lt;img src=x onerror=alert(1)&gt;");
  });

  it("renders each captured AC21 population from its own endpoint output", async (context) => {
    /* The other populations AC21 names, each rendered from the NARRATIVE ENDPOINT's own
     * phase output for that role -- what the final report receives -- never from a block
     * reassembled out of the dossier entry. A role the existing gates never promoted is
     * reported as an explicit absence rather than being claimed as the case. */
    const { phaseSnapshotHtml, SNAPSHOT_PHASE_CONTRACT, snapshotStatusLabel } =
      await import("./page.js");
    const capture = capturedProof().capture;
    requireSection(context, capture, "lifecycle_cases");
    const cases = capture.lifecycle_cases;
    expect(Object.keys(cases).sort()).toEqual([
      "ambiguous", "open_at_end", "partial_exit", "zero_completed",
    ]);
    const phaseForRole = (role) =>
      Object.entries(SNAPSHOT_PHASE_CONTRACT).find(([, value]) => value.role === role)?.[0] ?? null;
    for (const [name, scenario] of Object.entries(cases)) {
      expect(scenario.case).toBe(name);
      expect(scenario.outcome_error).toBeNull();
      let covered = 0;
      for (const [role, caseRole] of Object.entries(scenario.roles)) {
        if (caseRole.shape === "baseline") {
          // A role whose report did not carry this case is never presented as it.
          expect(caseRole.entry).toBeNull();
          expect(caseRole.narrative_block).toBeNull();
          continue;
        }
        expect(caseRole.retained, `${name}/${role}: ${caseRole.availability}`).toBe(true);
        const block = caseRole.narrative_block;
        expect(block, `${name}/${role} published no narrative output`).toBeTruthy();
        const host = document.createElement("div");
        host.innerHTML = phaseSnapshotHtml(phaseForRole(role), block);
        const section = host.querySelector(".snapshot-block");
        expect(section.dataset.snapshotAvailable).toBe("true");
        expect(section.dataset.snapshotRole).toBe(role);
        expect(section.dataset.snapshotExpectedRole).toBe(role);
        for (const metric of Object.values(caseRole.counts)) {
          const card = section.querySelector(`[data-metric="${metric.identifier}"]`);
          expect(card, `no card for ${metric.identifier} in ${name}/${role}`).not.toBeNull();
          expectVisibleValue(
            visibleMeasured(card.querySelector(".snapshot-metric-value")), metric,
          );
          expect(card.textContent).toContain(snapshotStatusLabel(metric.status));
          if (metric.status !== "available") {
            expect(card.textContent).toContain(metric.reason);
          } else if (metric.value === 0) {
            // A measurable zero stays a zero and is never drawn as an absence.
            expect(visibleMeasured(card.querySelector(".snapshot-metric-value"))).toBe("0");
          }
        }
        covered += 1;
      }
      expect(covered).toBeGreaterThan(0);
    }
  });

  it("reads a measured value only from the declared numeric grammar", () => {
    /* Positive and negative controls for the helper itself, including a direct check against
     * the presenter's OWN output: the grammar must accept what this page prints and refuse
     * everything else, so a permissive parse cannot pass for a measurement. */
    const money = { unit: "account_currency", currency: "USD" };
    const ratio = { unit: "ratio", currency: null };
    const count = { unit: "count", currency: null };
    const percent = { unit: "percent", currency: null };
    const days = { unit: "days", currency: null };
    expect(visibleNumber(formatSpanishNumber(1234.5), ratio)).toBe(1234.5);
    expect(visibleNumber(formatSpanishNumber(0), ratio)).toBe(0);
    expect(visibleNumber(formatSpanishNumber(-5), ratio)).toBe(-5);
    // The shapes that motivated this helper: es-ES does not group a four-digit number and
    // DOES group five digits, so both numerals must be accepted from the presenter itself.
    expect(visibleNumber(formatSpanishNumber(1525), ratio)).toBe(1525);
    expect(visibleNumber(formatSpanishNumber(12345.5), ratio)).toBe(12345.5);
    expect(visibleNumber("1525", count)).toBe(1525);
    expect(visibleNumber("1.525", count)).toBe(1525);
    expect(visibleNumber("12.345,5", ratio)).toBe(12345.5);
    expect(visibleNumber("1.234.567,50", ratio)).toBe(1234567.5);
    expect(visibleNumber("0", count)).toBe(0);
    expect(visibleNumber("57", count)).toBe(57);
    expect(visibleNumber("-5,00", ratio)).toBe(-5);
    expect(visibleNumber("1.000", ratio)).toBe(1000);
    expect(visibleNumber("1.234,50 USD", money)).toBe(1234.5);
    expect(visibleNumber("-1.234,50 USD", money)).toBe(-1234.5);
    // The metric's OWN declared unit suffix, exactly as `summaryFieldRow` renders it into
    // the same cell: accepted for its own unit, and NOT for any other. This is the
    // regression for the one mismatch this guard had -- a ratio value the page prints as
    // "999 ×" -- and it keeps the anti-fabrication property: a foreign or invented suffix
    // is refused rather than tolerated.
    expect(visibleNumber("999 ×", ratio)).toBe(999);
    expect(visibleNumber("-50 ×", ratio)).toBe(-50);
    expect(visibleNumber("100 %", percent)).toBe(100);
    expect(visibleNumber("0,08 días", days)).toBe(0.08);
    expect(visibleNumber("999 %", ratio)).toBeNull();
    expect(visibleNumber("100 ×", percent)).toBeNull();
    expect(visibleNumber("0,08 ×", days)).toBeNull();
    expect(visibleNumber("999 puntos", ratio)).toBeNull();
    expect(visibleNumber("999 ×", { unit: "invented_unit", currency: null })).toBeNull();
    expect(visibleNumber("999 × USD", ratio)).toBeNull();
    // The PARSER itself still refuses a currency/metric token nobody declared, which is the
    // half `expectVisibleValue` must not have to carry alone.
    expect(visibleNumber("999 USD", ratio)).toBeNull();
    expect(visibleNumber("999 EUR", ratio)).toBeNull();
    expect(visibleNumber("999 ×", money)).toBeNull();
    // DIRECT controls for the declared suffix, in BOTH directions. The positive case is the
    // cell this page really renders for a declared ratio in USD: currency and unit suffix,
    // in that order. Every omission and every substitution is refused, so a cell cannot lose
    // the currency it was measured in, cannot drop its own unit, and cannot borrow another's.
    const declaredRatio = { unit: "ratio", currency: "USD", status: "available", value: 999 };
    expect(() => expectVisibleValue("999 USD ×", declaredRatio, { unitSuffixInValue: true })).not.toThrow();
    expect(() => expectVisibleValue("999 ×", declaredRatio, { unitSuffixInValue: true })).toThrow();
    expect(() => expectVisibleValue("999 USD", declaredRatio, { unitSuffixInValue: true })).toThrow();
    expect(() => expectVisibleValue("999 USD %", declaredRatio, { unitSuffixInValue: true })).toThrow();
    expect(() => expectVisibleValue("999 EUR ×", declaredRatio, { unitSuffixInValue: true })).toThrow();
    expect(() => expectVisibleValue("1.000 USD ×", declaredRatio, { unitSuffixInValue: true })).toThrow();
    expect(() => expectVisibleValue("999 USD puntos", declaredRatio, { unitSuffixInValue: true })).toThrow();
    // Undeclared means ABSENT: a ratio with no currency may not grow one, and a declared
    // percent may not lose its own suffix.
    expect(() => expectVisibleValue("999 USD ×", { ...ratio, status: "available", value: 999 }, { unitSuffixInValue: true })).toThrow();
    expect(() => expectVisibleValue("999 ×", { ...ratio, status: "available", value: 999 }, { unitSuffixInValue: true })).not.toThrow();
    expect(() => expectVisibleValue("100 %", { ...percent, status: "available", value: 100 }, { unitSuffixInValue: true })).not.toThrow();
    expect(() => expectVisibleValue("100", { ...percent, status: "available", value: 100 }, { unitSuffixInValue: true })).toThrow();
    expect(() => expectVisibleValue("0,08 días", { ...days, status: "available", value: 0.08 }, { unitSuffixInValue: true })).not.toThrow();
    expect(() => expectVisibleValue("0,08 ×", { ...days, status: "available", value: 0.08 }, { unitSuffixInValue: true })).toThrow();
    // The metric CARD states its unit in its own nested label, so the same values are
    // checked there with the suffix REQUIRED to be absent from the value cell.
    expect(() => expectVisibleValue("999 USD", declaredRatio)).not.toThrow();
    expect(() => expectVisibleValue("999", { ...ratio, status: "available", value: 999 })).not.toThrow();
    expect(() => expectVisibleValue("999 ×", { ...ratio, status: "available", value: 999 })).toThrow();
    expect(() => expectVisibleValue("999 USD ×", declaredRatio)).toThrow();
    expect(() => expectVisibleValue("999 EUR", declaredRatio)).toThrow();
    expect(() => expectVisibleValue("31", { ...count, status: "available", value: 30 })).toThrow();
    expect(() => expectVisibleValue("31", { ...count, status: "available", value: 31 })).not.toThrow();
    expect(visibleNumber("", ratio)).toBeNull();
    expect(visibleNumber("—", ratio)).toBeNull();
    expect(visibleNumber("abc0xyz", ratio)).toBeNull();
    expect(visibleNumber("57 ops", count)).toBeNull();
    expect(visibleNumber("1.2.3", ratio)).toBeNull();
    expect(visibleNumber("12,34,56", ratio)).toBeNull();
    expect(visibleNumber("1.2345", ratio)).toBeNull();
    expect(visibleNumber("1.234,567", ratio)).toBeNull();
    expect(visibleNumber("57,5", count)).toBeNull();
    expect(visibleNumber("1.234,50 EUR", money)).toBeNull();
    expect(visibleNumber("1.234,50USD", money)).toBeNull();
  });

  it("computes the displayed timestamp from the payload's own reported calendar fields", () => {
    /* NEGATIVE CONTROLS for the timestamp oracle: a wrong date, a shifted clock, the raw
     * stamp itself and an unparsable value are all refused, so the exact-equality assertion
     * above cannot be satisfied by a label that merely resembles the right one. */
    expect(displayedCalendarLabel("2020-01-01T00:00:00")).toBe("01/01/2020 00:00");
    expect(displayedCalendarLabel("2024-12-31T23:58:59")).toBe("31/12/2024 23:58");
    expect(displayedCalendarLabel("2020-01-01T00:00:00")).not.toBe(displayedCalendarLabel("2020-01-02T00:00:00"));
    expect(displayedCalendarLabel("2020-01-01T00:00:00")).not.toBe("02/01/2020 00:00");
    expect(displayedCalendarLabel("2020-01-01T00:00:00")).not.toBe(displayedCalendarLabel("2020-01-01T03:00:00"));
    expect(displayedCalendarLabel("2020-01-01T00:00:00")).not.toBe("01/01/2020 03:00");
    expect(displayedCalendarLabel("2020-01-01T00:00:00")).not.toBe("2020-01-01T00:00:00");
    // A declared offset is DISPLAYED, never applied: the reported clock is preserved and the
    // stamp is not silently converted into another timezone.
    expect(displayedCalendarLabel("2020-01-01T00:00:00+03:00")).toBe("01/01/2020 00:00");
    expect(displayedCalendarLabel("2020-01-01 00:00:00")).toBe("01/01/2020 00:00");
    expect(displayedCalendarLabel("no documentado")).toBe("Fecha no disponible");
    expect(displayedCalendarLabel(undefined)).toBe("Fecha no disponible");
  });
});

// ---------------------------------------------------------------------------
// the descriptive selected-IS versus final-OOS comparison on the combined route
// ---------------------------------------------------------------------------
//
// SYNTHETIC policy fixtures. Every number, identity and definition below is
// constructed here to exercise the presentation of the comparability decision; none
// of it is a captured dataset, an authenticated attempt or an operational authority.
// The GENUINE three-role capture is exercised separately, above.

function comparisonPageSkeleton() {
  return `<header><div class="wrap brand"><b>RTB</b></div></header><main class="wrap"><section id="catalogue"><p class="kicker"></p><h1>Resultados finales</h1><div id="counters"></div><section><p id="coverage-note"></p><div id="coverage"></div></section><form id="filters"><label>Buscar <input name="search"></label><label>Activo <select name="symbol"></select></label><label>Temporalidad <select name="timeframe"></select></label><label>Veredicto <select name="verdict"><option value=""></option></select></label><button>Aplicar</button><button type="reset">Limpiar</button></form><p id="status"></p><div id="cards"></div><button id="more"></button></section><article id="detail" hidden></article></main>`;
}

function comparisonCell(identifier, overrides = {}) {
  return {
    registry: "rich",
    identifier,
    meaning: `Métrica sintética ${identifier}`,
    unit: "account_currency",
    source: "rtb_derived",
    basis: "signed_economics",
    formula_version: "performance-summary-v1",
    curve_basis: "balance",
    count_basis: "closing_deal_rows",
    window_basis: "full_report_window",
    value: 0,
    status: "available",
    reason: "reused_rtb_derivation",
    currency: "USD",
    sample_size: 12,
    sample_basis: "closing_deal_rows",
    quality_flags: [],
    native_traces: [],
    ...overrides,
  };
}

// One synthetic snapshot per role, carrying all NINE declared evidence groups so the
// grouped table can be checked against the group set the contract publishes. The
// registered metrics carry the ACTUAL emitted definition tokens, so the presentation
// exercises the same definitions the reader-facing policy pins.
function comparisonGroupsFixture({ netProfit, factor, rate, netRate, days }) {
  return [
    { key: "economy", label: "Economía <b>sintética</b>", metrics: [
      comparisonCell("net_profit", { value: netProfit, currency: null, meaning: "Beneficio neto de la ventana completa" }),
      comparisonCell("profit_factor", { value: factor, unit: "ratio", basis: "nonnegative_ratio", currency: null, meaning: "Beneficio bruto sobre la pérdida bruta" }),
      comparisonCell("unregistered_economy_metric", { value: 3, meaning: "Métrica no registrada" }),
    ] },
    { key: "risk", label: "Riesgo y drawdown", metrics: [
      comparisonCell("balance_drawdown_maximal_percent", { value: 7.5, unit: "percent", source: "native_mt5", basis: "balance_maximal_money_event", formula_version: "native-label-v1", count_basis: "not_applicable", currency: null, sample_size: null, sample_basis: "not_applicable", meaning: "Balance Drawdown Maximal (money_percent)" }),
    ] },
    { key: "trades", label: "Operaciones, deals y tramos", metrics: [
      comparisonCell("completed_trade_count", { value: 40, registry: "native_snapshot", unit: "count", basis: "completed_round_trip", formula_version: "pairer-volume-lifecycle-v1", curve_basis: "not_applicable", count_basis: "completed_round_trip", sample_basis: "source_deal_rows", currency: null, meaning: "Ciclos completos" }),
    ] },
    { key: "closing", label: "Estadística por deal de cierre (bruto)", metrics: [
      comparisonCell("win_rate_percent", { value: rate, unit: "percent", basis: "bounded_percentage", currency: null, meaning: "Tasa de acierto sobre deals de cierre" }),
    ] },
    { key: "paired", label: "Estadística por tramo emparejado (neto)", metrics: [
      comparisonCell("net_win_rate_percent", { value: netRate, unit: "percent", basis: "bounded_percentage", formula_version: "reporting-analysis-v1", count_basis: "paired_net_slices", sample_basis: "paired_net_slices", currency: null, meaning: "Acierto neto por tramo emparejado" }),
    ] },
    { key: "costs", label: "Costos registrados", metrics: [
      comparisonCell("recorded_cost_total", { value: 25.8, currency: null, meaning: "Costo registrado" }),
    ] },
    { key: "significance", label: "Significancia de la muestra", metrics: [
      comparisonCell("significance_margin_in_standard_errors", { value: 0.66, unit: "ratio", basis: "signed_ratio", formula_version: "reporting-significance-v1", count_basis: "paired_net_slices", currency: null, meaning: "Margen en errores estándar" }),
    ] },
    { key: "integrity", label: "Atribución, exposición y tramos marcados", metrics: [
      comparisonCell("orphan_count", { value: 0, unit: "count", basis: "nonnegative_count", formula_version: "reporting-integrity-v1", count_basis: "paired_net_slices", sample_basis: "paired_net_slices", currency: null, meaning: "Huérfanos" }),
      comparisonCell("measured_window_days", { value: days, unit: "days", basis: "nonnegative_days", formula_version: "reporting-integrity-v1", count_basis: "not_applicable", currency: null, sample_size: null, sample_basis: "not_applicable", meaning: "Denominador de exposición" }),
      comparisonCell("real_exposure_percent", { value: 12.5, unit: "percent", basis: "nonnegative_percent", formula_version: "reporting-integrity-v1", count_basis: "paired_net_slices", sample_basis: "paired_net_slices", currency: null, meaning: "Tiempo real en mercado (porcentaje)" }),
    ] },
    { key: "evidence", label: "Evidencia nativa e historia", metrics: [
      comparisonCell("native_report_rows", { value: 4096, unit: "count", currency: null, meaning: "Filas nativas" }),
    ] },
  ];
}

function comparisonRun(role, { netProfit = 100, factor = 1.5, rate = 50, netRate = 55, days = 33, groups = null, summary = summarySection(), model = 4, configuredWindow = true } = {}) {
  return {
    available: true,
    capital: { available: true, initial: role === "selected_is" ? 10000 : 100000 },
    snapshot: {
      available: true,
      unavailable_reason: null,
      identity: {
        candidate_id: `candidate-${role}`,
        run_identity: `run-${role}`,
        stage: role === "final_oos" ? "final-oos" : "in-sample",
        role,
        attempt_identity: `synthetic-attempt-${role}`,
        schema_version: 1,
        calculation_version: "backtest-snapshot-v1",
        rich_calculation_version: "backtest-rich-v1",
      },
      evidence: {
        report_sha256: "a".repeat(64),
        raw_report_sha256: "a".repeat(64),
        raw_report_byte_length: 4096,
        snapshot_content_sha256: "b".repeat(64),
        rich_content_sha256: "c".repeat(64),
        evidence_locator: "synthetic:comparison-fixture",
        snapshot_created_at_utc: "2026-09-30T12:00:00Z",
        recorded_at_utc: "2026-09-30T12:00:00Z",
        persisted_generations: 1,
      },
      context: {
        model: model == null
          ? { value: null, status: "unavailable", reason: "execution_model_is_not_evidenced_by_this_run", source_ref: null }
          : { value: model, status: "available", reason: "authenticated_receipt_declares_model", source_ref: `attempt-${role}#model` },
        currency: { value: "USD", status: "available", reason: "report_currency", source_ref: "report#currency" },
        ...(configuredWindow ? {
          configured_start: { value: role === "selected_is" ? "2022-01-01T00:00:00Z" : "2025-01-01T00:00:00Z", status: "available", reason: "declared_campaign_window_start", source_ref: "campaign:c#declared_train_window" },
          configured_end: { value: role === "selected_is" ? "2024-12-31T00:00:00Z" : "2025-06-30T00:00:00Z", status: "available", reason: "declared_campaign_window_end", source_ref: "campaign:c#declared_train_window" },
          configured_clock: { value: "declared_campaign_window_utc", status: "available", reason: "campaign_window_is_a_declared_utc_contract", source_ref: "campaign:c#declared_train_window" },
        } : {}),
        observed_clock: { value: "broker_server_naive_unknown_offset", status: "available", reason: "source_evidenced", source_ref: "sha256:a#Deals:time" },
        timeframe: { value: "H1", status: "available", reason: "observed_post_run_ea_timeframe", source_ref: `attempt-${role}#timeframe` },
        parameters_json: { value: "{\"InpEntryPeriod\": 20, \"InpExitPeriod\": 20}", status: "available", reason: "selected_parameters_persisted_with_this_run", source_ref: "candidate:params" },
        risk_sizing: { value: "fixed_cash_risk", status: "available", reason: "persisted_risk_basis", source_ref: "design:risk" },
      },
      groups: groups || comparisonGroupsFixture({ netProfit, factor, rate, netRate, days }),
      panels: [],
      notes: [],
      summary,
    },
  };
}

function comparisonSummarySection(from, to) {
  const section = summarySection();
  return { ...section, time_context: { ...section.time_context, window_from: from, window_to: to } };
}

/** The summary's OWN window, declared on a supported UTC clock, so a run's overlap can be
 * resolved from the MEASURED window instead of from configured campaign facts. */
function measuredUtcSummary(from, to) {
  const section = comparisonSummarySection(from, to);
  return { ...section, time_context: { ...section.time_context, clock: "declared_campaign_window_utc" } };
}

function comparisonPair({ left = {}, right = {}, campaignSpec = null } = {}) {
  return {
    selected_is: comparisonRun("selected_is", left),
    final_oos: comparisonRun("final_oos", right),
    ...(campaignSpec ? { campaign_spec: { OOS_IS_CONTAMINATED: campaignSpec } } : {}),
  };
}

describe("descriptive selected-IS versus final-OOS comparison", () => {
  it("renders the grouped Metric | Selected IS | Final OOS | Difference table with both originals", async () => {
    document.body.innerHTML = comparisonPageSkeleton();
    // A stub is installed BEFORE the module is imported: the page's own bootstrap asks
    // the catalogue endpoint on start, and this test must not reach any real surface.
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ total: 0, counters: { total: 0, approved: 0, rejected: 0 }, source_coverage: [], groups: [], items: [] }) })));
    const { comparisonSectionHtml } = await import("./page.js");
    const payload = comparisonPair({
      left: { netProfit: 4200, factor: 1.5, rate: 100, netRate: 58.5, days: 60, summary: comparisonSummarySection("2024-01-01", "2024-03-01") },
      right: { netProfit: 4333.5, factor: 2, rate: 38.5, netRate: 44.5, days: 60, summary: comparisonSummarySection("2025-01-01", "2025-03-01") },
      campaignSpec: { what: "Advertencia de contaminación declarada" },
    });
    const host = document.createElement("div");
    host.innerHTML = comparisonSectionHtml(payload, { left: "IS revalidado M4", right: "OOS final M4" });

    const section = host.querySelector(".comparison-panel");
    expect(section.dataset.comparisonAvailable).toBe("true");
    expect(section.dataset.comparisonPair).toBe("selected-is:final-oos");
    expect(section.dataset.comparisonBasis).toBe("not_proven");
    const table = section.querySelector("table.comparison-table");
    expect(table).not.toBeNull();
    const disclosure = section.querySelector("details.comparison-technical");
    expect(disclosure).not.toBeNull();
    expect(disclosure.open).toBe(false);
    expect(disclosure.contains(table)).toBe(true);
    expect(disclosure.querySelector("summary").textContent).toContain("Comparación técnica completa");
    // The caption states the convention: a difference, not a verdict.
    expect(table.querySelector("caption").textContent).toContain("OOS final − IS seleccionado");
    expect(table.querySelector("caption").textContent).toContain("descriptiva");
    const headCells = [...table.querySelectorAll("thead th")];
    expect(headCells).toHaveLength(4);
    expect(headCells.map((cell) => cell.getAttribute("scope"))).toEqual(["col", "col", "col", "col"]);
    expect(headCells[0].textContent).toBe("Métrica");
    expect(headCells[1].textContent).toContain("IS seleccionado");
    expect(headCells[1].textContent).toContain("IS revalidado M4");
    expect(headCells[2].textContent).toContain("OOS final");
    expect(headCells[3].textContent).toContain("Diferencia (OOS − IS)");

    // The nine declared groups plus the summary, each as an accessible group header.
    const groupHeaders = [...table.querySelectorAll("tr.comparison-group-row > th")];
    expect(groupHeaders.every((header) => header.getAttribute("scope") === "colgroup" && header.getAttribute("colspan") === "4")).toBe(true);
    const groupKeys = groupHeaders.map((header) => header.querySelector("small").textContent);
    expect(groupKeys.slice(0, 9)).toEqual(["economy", "risk", "trades", "closing", "paired", "costs", "significance", "integrity", "evidence"]);
    expect(groupKeys).toContain("summary");

    // A CUMULATIVE money metric keeps both originals and refuses the difference: the
    // retained payload does not prove a matched observation basis, even though both runs
    // declare a window with a known clock and persist the SAME duration.
    const money = table.querySelector("tr[data-comparison-metric='net_profit']");
    expect(money.dataset.comparisonStatus).toBe("not_comparable");
    expect(money.dataset.comparisonKind).toBe("money");
    expect(money.querySelector("th").getAttribute("scope")).toBe("row");
    expect(money.children[1].dataset.comparisonSide).toBe("left");
    expect(money.children[2].dataset.comparisonSide).toBe("right");
    expect(money.textContent).toContain(formatSpanishNumber(4200));
    expect(money.textContent).toContain(formatSpanishNumber(4333.5));
    const moneyDelta = money.querySelector(".comparison-delta");
    expect(moneyDelta.dataset.comparisonStatus).toBe("not_comparable");
    expect(moneyDelta.querySelector(".comparison-value").textContent).toBe("—");
    expect(moneyDelta.textContent).toContain("observation_basis_not_proven");
    expect(moneyDelta.textContent).toContain("No comparable");
    // The cumulative counts refuse the same way, and the unregistered metrics keep both
    // originals with an explicit reason instead of a fabricated delta.
    for (const identifier of ["completed_trade_count", "orphan_count", "measured_window_days"]) {
      const row = table.querySelector(`tr[data-comparison-metric='${identifier}']`);
      expect(row.dataset.comparisonStatus, identifier).toBe("not_comparable");
    }
    expect(table.querySelector("tr[data-comparison-metric='completed_trade_count'] .comparison-delta").textContent)
      .toContain("observation_basis_not_proven");
    expect(table.querySelector("tr[data-comparison-metric='orphan_count'] .comparison-delta").textContent)
      .toContain("observation_basis_not_proven");
    expect(table.querySelector("tr[data-comparison-metric='measured_window_days'] .comparison-delta").textContent)
      .toContain("metric_identifier_not_registered");

    // A ratio differences in RATIO units.
    const ratio = table.querySelector("tr[data-comparison-metric='profit_factor']");
    expect(ratio.dataset.comparisonStatus).toBe("comparable");
    expect(ratio.querySelector(".comparison-delta").dataset.comparisonDeltaUnit).toBe("ratio");
    expect(ratio.querySelector(".comparison-delta").textContent).toContain(formatSpanishNumber(0.5));
    expect(ratio.querySelector(".comparison-delta").textContent).toContain("Ratio");
    // ...and each rate differences in PERCENTAGE POINTS, each over its own population.
    const grossRate = table.querySelector("tr[data-comparison-metric='win_rate_percent']");
    expect(grossRate.dataset.comparisonStatus).toBe("comparable");
    expect(grossRate.querySelector(".comparison-delta").dataset.comparisonDeltaUnit).toBe("percentage_points");
    expect(grossRate.querySelector(".comparison-delta").textContent).toContain("pp");
    expect(grossRate.querySelector(".comparison-delta").textContent).toContain(formatSpanishNumber(-61.5));
    expect(grossRate.querySelector(".comparison-delta").textContent).toContain("Puntos porcentuales");
    expect(grossRate.textContent).toContain("closing_deal_rows");
    const netRate = table.querySelector("tr[data-comparison-metric='net_win_rate_percent']");
    expect(netRate.dataset.comparisonStatus).toBe("comparable");
    expect(netRate.querySelector(".comparison-delta").dataset.comparisonDeltaUnit).toBe("percentage_points");
    expect(netRate.querySelector(".comparison-delta").textContent).toContain(formatSpanishNumber(-14));
    expect(netRate.textContent).toContain("reporting-analysis-v1");
    expect(netRate.textContent).toContain("paired_net_slices");

    // A metric the registry does not know keeps BOTH originals and states the reason.
    const unknownRow = table.querySelector("tr[data-comparison-metric='unregistered_economy_metric']");
    expect(unknownRow.dataset.comparisonStatus).toBe("not_comparable");
    expect(unknownRow.dataset.comparisonKind).toBe("unregistered");
    expect(unknownRow.querySelector(".comparison-delta").textContent).toContain("metric_identifier_not_registered");
    expect(unknownRow.querySelectorAll("[data-comparison-cell='value']").length).toBe(2);

    // The 19-field summary keeps both originals and refuses the difference by name.
    const summaryRow = table.querySelector("tr[data-comparison-summary='net_profit']");
    expect(summaryRow).not.toBeNull();
    expect(summaryRow.dataset.comparisonStatus).toBe("not_comparable");
    expect(summaryRow.textContent).toContain("summary_field_declares_no_source_or_formula_version");
    expect(summaryRow.querySelectorAll("td").length).toBe(3);
    expect(table.querySelector("tr[data-comparison-summary='first_trade_at']").textContent).toContain("summary_timestamp_is_not_a_delta");

    // Context is visible without opening the progressive details, and the details carry
    // the caveats: declared windows, selection, independence and the basis residual.
    const context = section.querySelector(".comparison-context").textContent;
    expect(context).toContain("Rol declarado: selected_is");
    expect(context).toContain("Rol declarado: final_oos");
    expect(context).toContain("Capital inicial persistido: " + formatSpanishNumber(10000));
    expect(context).toContain("Capital inicial persistido: " + formatSpanishNumber(100000));
    expect(context).toContain("backtest-snapshot-v1");
    expect(context).toContain("backtest-rich-v1");
    // The monetary currency is declared by the CONTEXT here (the emitted metric carries
    // none), so it is read from there and never invented.
    expect(context).toContain("divisa: USD");
    const caveats = section.querySelector(".comparison-caveats");
    expect(caveats.textContent).toContain("No se solapan según sus límites declarados");
    // Each side's window ORIGIN, its dates and its clock are visible, and both sides here
    // used the CONFIGURED campaign window.
    expect(caveats.textContent).toContain("ventana configurada (declarada por la campaña)");
    expect(caveats.textContent).toContain("2022-01-01T00:00:00Z → 2024-12-31T00:00:00Z");
    expect(caveats.textContent).toContain("2025-01-01T00:00:00Z → 2025-06-30T00:00:00Z");
    expect(caveats.textContent).toContain("reloj: declared_campaign_window_utc");
    expect(caveats.textContent).not.toContain("ventana medida del resumen");
    expect(caveats.textContent).not.toContain("origen de ventana no declarado");
    expect(caveats.textContent).toContain("no descuenta esa selección");
    // The ONE neutral sentence, and neither the old categorical wording nor its mirror: a
    // separate identity and separate capital prove neither independence nor dependence.
    expect(caveats.textContent)
      .toContain("Son ejecuciones separadas; esta evidencia no permite afirmar independencia estadística.");
    expect(caveats.textContent).not.toContain("muestras independientes");
    expect(caveats.textContent).not.toContain("no establecen independencia estadística");
    expect(caveats.textContent).toContain("no recalcula duración, exposición, denominador ni tasa de cambio");
    expect(caveats.textContent).toContain("puntos porcentuales");
    expect(caveats.textContent).toContain("OOS_IS_CONTAMINATED");
    expect(caveats.textContent).toContain("Resumen de 19 campos");
    // The removed matched-window claim is GONE: the cumulative refusals are stated as
    // unproven, and each run's OWN window and exposure denominator are shown instead.
    expect(caveats.textContent).toContain("no prueba una base de observación emparejada");
    expect(caveats.textContent).not.toContain("coinciden");
    const ownEvidence = section.querySelectorAll(".comparison-own-evidence");
    expect(ownEvidence).toHaveLength(2);
    const oosOwn = section.querySelector(".comparison-own-evidence[data-comparison-run='final_oos']");
    expect(oosOwn.querySelector("[data-comparison-window-fact='configured_start']").textContent).toContain("2025-01-01");
    expect(oosOwn.querySelector("[data-comparison-window-fact='configured_clock']").textContent).toContain("declared_campaign_window_utc");
    // The cumulative regression, stated in full: BOTH sides declare an AVAILABLE exposure
    // denominator with the SAME value, the SAME declared clock and a DISJOINT declared
    // window, and the two runs carry CONFLICTING initial capital (10.000 vs 100.000) --
    // and the cumulative money delta is still refused.
    expect(section.querySelector("[data-comparison-exposure-metric='measured_window_days'] .comparison-fact-value").textContent).toBe(formatSpanishNumber(60));
    expect(ownEvidence[1].querySelector("[data-comparison-exposure-metric='measured_window_days'] .comparison-fact-value").textContent).toBe(formatSpanishNumber(60));
    expect(context).toContain("Capital inicial persistido: " + formatSpanishNumber(10000));
    expect(context).toContain("Capital inicial persistido: " + formatSpanishNumber(100000));
    expect(oosOwn.querySelector("[data-comparison-exposure-metric='measured_window_days'] .comparison-fact-value").textContent).toBe(formatSpanishNumber(60));
    expect(oosOwn.querySelector("[data-comparison-exposure-metric='real_exposure_percent'] .comparison-fact-value").textContent).toBe(formatSpanishNumber(12.5));

    // Keyboard access and a declared label for the local scroll region.
    const region = section.querySelector(".comparison-table-region");
    expect(region.getAttribute("tabindex")).toBe("0");
    expect(region.getAttribute("role")).toBe("region");
    expect(region.getAttribute("aria-label")).toContain("Tabla comparativa");

    // The progressive details carry each run's OWN provenance: a declared fact shows its
    // value, an undeclared one shows an absence with its reason.
    const oosProvenance = section.querySelector(".comparison-provenance[data-comparison-run='final_oos']");
    expect(oosProvenance).not.toBeNull();
    expect(oosProvenance.querySelectorAll("li")).toHaveLength(16);
    expect(oosProvenance.querySelector("[data-comparison-fact='risk_sizing'] .comparison-fact-value").textContent).toBe("fixed_cash_risk");
    expect(oosProvenance.querySelector("[data-comparison-fact='parameters_json'] .comparison-fact-value").textContent).toContain("InpEntryPeriod");
    const undeclared = oosProvenance.querySelector("[data-comparison-fact='code_identity']");
    expect(undeclared.querySelector(".comparison-fact-value").textContent).toBe("—");
    expect(undeclared.textContent).toContain("motivo no declarado en el contexto retenido");
    // An absent identity is disclosed as an absence and never dressed as an agreement
    // between the two runs.
    expect(oosProvenance.textContent).not.toContain("idéntic");

    // No fabricated curve affordance: the section neither draws nor labels a curve, and
    // neither joins the two runs nor pools them into a global account result.
    expect(section.querySelector(".chart-legend, .chart-frame, .chart-tooltip")).toBeNull();
    expect(section.textContent).not.toContain("Capital reiniciado");

    // Untrusted payload text stays text.
    expect(host.querySelectorAll("script, img, b")).toHaveLength(0);
    expect(host.innerHTML).toContain("Economía &lt;b&gt;sintética&lt;/b&gt;");
  });

  it.each([
    ["net_profit", 4200, 4333.5],
    ["completed_trade_count", 40, 40],
    ["orphan_count", 0, 0],
  ])("refuses the cumulative %s delta from ONE combined fixture with equal windows and conflicting capital", async (identifier, left, right) => {
    document.body.innerHTML = comparisonPageSkeleton();
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ total: 0, counters: { total: 0, approved: 0, rejected: 0 }, source_coverage: [], groups: [], items: [] }) })));
    const { comparisonSectionHtml } = await import("./page.js");
    const payload = comparisonPair({
      left: { netProfit: 4200, days: 60, summary: comparisonSummarySection("2024-01-01", "2024-03-01") },
      right: { netProfit: 4333.5, days: 60, summary: comparisonSummarySection("2024-01-01", "2024-03-01") },
    });
    // IDENTICAL configured window bounds and clock on both sides...
    const facts = payload.selected_is.snapshot.context;
    payload.final_oos.snapshot.context.configured_start = { ...facts.configured_start };
    payload.final_oos.snapshot.context.configured_end = { ...facts.configured_end };
    payload.final_oos.snapshot.context.configured_clock = { ...facts.configured_clock };
    const host = document.createElement("div");
    host.innerHTML = comparisonSectionHtml(payload, {});
    const section = host.querySelector(".comparison-panel");
    const table = section.querySelector("table.comparison-table");
    // ...EQUAL available exposure denominators...
    const denominators = [...section.querySelectorAll("[data-comparison-exposure-metric='measured_window_days'] .comparison-fact-value")];
    expect(denominators).toHaveLength(2);
    expect(denominators[0].textContent).toBe(formatSpanishNumber(60));
    expect(denominators[1].textContent).toBe(formatSpanishNumber(60));
    // ...and CONFLICTING initial capital.
    expect(section.querySelector(".comparison-context").textContent).toContain("Capital inicial persistido: " + formatSpanishNumber(10000));
    expect(section.querySelector(".comparison-context").textContent).toContain("Capital inicial persistido: " + formatSpanishNumber(100000));
    // The identical windows ARE determined and overlapping -- and still prove no basis.
    expect(section.querySelector(".comparison-caveats").textContent).toContain("Se solapan según sus límites declarados");
    // The row refuses, both originals are retained, and nothing pooled or invented appears.
    const row = table.querySelector(`tr[data-comparison-metric='${identifier}']`);
    expect(row.dataset.comparisonStatus).toBe("not_comparable");
    const delta = row.querySelector(".comparison-delta");
    expect(delta.dataset.comparisonStatus).toBe("not_comparable");
    expect(delta.textContent).toContain("observation_basis_not_proven");
    expect(delta.querySelector(".comparison-value").textContent).toBe("—");
    const cells = row.querySelectorAll("[data-comparison-cell='value'] .comparison-value");
    expect(cells).toHaveLength(2);
    expect(cells[0].textContent).toBe(formatSpanishNumber(left));
    expect(cells[1].textContent).toBe(formatSpanishNumber(right));
    expect(section.textContent).not.toContain("estadística global");
    expect(section.textContent).toContain("no recalcula duración, exposición, denominador ni tasa de cambio");
    // No comparison row exists for a metric NEITHER payload declares: no invented field.
    const declaredIdentifiers = new Set(
      [...payload.selected_is.snapshot.groups, ...payload.final_oos.snapshot.groups]
        .flatMap((group) => group.metrics.map((metric) => metric.identifier)),
    );
    for (const comparisonRow of table.querySelectorAll("tr[data-comparison-metric]")) {
      expect(declaredIdentifiers.has(comparisonRow.dataset.comparisonMetric), comparisonRow.dataset.comparisonMetric).toBe(true);
    }
  });

  it("computes nothing when either execution lacks its own retained extension", async () => {
    document.body.innerHTML = comparisonPageSkeleton();
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ total: 0, counters: { total: 0, approved: 0, rejected: 0 }, source_coverage: [], groups: [], items: [] }) })));
    const { comparisonSectionHtml } = await import("./page.js");
    const payload = comparisonPair();
    payload.final_oos = { available: true, label: "OOS final sin extensión registrada" };
    const host = document.createElement("div");
    host.innerHTML = comparisonSectionHtml(payload, { left: "IS revalidado M4", right: "OOS final M4" });
    const section = host.querySelector(".comparison-panel");
    expect(section.dataset.comparisonAvailable).toBe("false");
    expect(section.querySelector(".comparison-table")).toBeNull();
    expect(section.textContent).toContain("no se rellena con el IS exploratorio M1");

    // The exploratory M1 sentinel of the same candidate must never appear here: this
    // view reads the exact selected and final runs only.
    payload.exploratory_is = comparisonRun("initial_is", { netProfit: 4111.5 });
    const other = document.createElement("div");
    other.innerHTML = comparisonSectionHtml(payload, {});
    expect(other.textContent).not.toContain(formatSpanishNumber(4111.5));
    expect(other.textContent).toContain("comparación por métrica no se calcula");
    // ...and the same holds when the MISSING side is the selected IS while the exploratory
    // M1 run exists: the section states the absence and takes nothing from the M1 run.
    const leftMissing = comparisonPair();
    leftMissing.selected_is = { available: true, label: "IS seleccionado sin extensión registrada" };
    leftMissing.exploratory_is = comparisonRun("initial_is", { netProfit: 4111.5 });
    const leftHost = document.createElement("div");
    leftHost.innerHTML = comparisonSectionHtml(leftMissing, {});
    const leftSection = leftHost.querySelector(".comparison-panel");
    expect(leftSection.dataset.comparisonAvailable).toBe("false");
    expect(leftSection.querySelector(".comparison-table")).toBeNull();
    expect(leftHost.textContent).not.toContain(formatSpanishNumber(4111.5));
    expect(leftHost.textContent).not.toContain("IS histórico documentado");
    expect(leftHost.textContent).toContain("La columna faltante no se rellena con el IS exploratorio M1");
  });

  it("keeps a partial payload honest: a metric only one side retains is shown as absent", async () => {
    document.body.innerHTML = comparisonPageSkeleton();
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ total: 0, counters: { total: 0, approved: 0, rejected: 0 }, source_coverage: [], groups: [], items: [] }) })));
    const { comparisonSectionHtml } = await import("./page.js");
    const payload = comparisonPair({
      left: { groups: [], summary: { available: false, unavailable_reason: "this_extension_version_predates_the_summary_section", values: [], timestamps: [], time_context: null } },
      right: { netProfit: 4333.5, days: 33 },
    });
    const host = document.createElement("div");
    host.innerHTML = comparisonSectionHtml(payload, {});
    const section = host.querySelector(".comparison-panel");
    expect(section.dataset.comparisonAvailable).toBe("true");
    const money = section.querySelector("tr[data-comparison-metric='net_profit']");
    // The left group is empty, so its cell is an explicit absence and not a filler zero.
    expect(money.querySelector("[data-comparison-cell='absent']").textContent).toContain("no conserva la métrica");
    expect(money.querySelector(".comparison-delta").textContent).toContain("—");
    expect(section.textContent).toContain("summary_unavailable_on_left:");
    expect(section.textContent).toContain("no recalcula duración, exposición, denominador ni tasa de cambio");
  });

  it("states an undetermined window overlap and both SYNTHETIC percentage-point counterfactual directions", async () => {
    document.body.innerHTML = comparisonPageSkeleton();
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ total: 0, counters: { total: 0, approved: 0, rejected: 0 }, source_coverage: [], groups: [], items: [] }) })));
    const { comparisonSectionHtml } = await import("./page.js");

    // Without a UTC-declared window on both sides the overlap stays UNDETERMINED: the
    // measured windows carry the broker-naive clock, and date strings are never compared
    // as text.
    const undetermined = comparisonPair({
      left: { configuredWindow: false, summary: comparisonSummarySection("2022-01-01", "2024-12-31") },
      right: { configuredWindow: false, summary: comparisonSummarySection("2025-01-01", "2025-06-30") },
    });
    const undeterminedHost = document.createElement("div");
    undeterminedHost.innerHTML = comparisonSectionHtml(undetermined, {});
    const caveats = undeterminedHost.querySelector(".comparison-caveats").textContent;
    expect(caveats).toContain("Solapamiento de ventanas: no se determina");
    expect(caveats).toContain("unsupported_clock_basis");
    expect(caveats).toContain("No se comparan cadenas de fecha ni relojes desconocidos");
    expect(caveats).not.toContain("No se solapan");
    // An UNDETERMINED overlap names NO origin: a window that was never usable is not
    // presented as if it had supported the comparison.
    expect(caveats).not.toContain("ventana medida del resumen");
    expect(caveats).not.toContain("ventana configurada (declarada por la campaña)");
    expect(caveats).not.toContain("origen de ventana no declarado");
    // Each run's own measured window is still shown as its own declaration.
    expect(undeterminedHost.querySelector("[data-comparison-window-fact='observed_clock']")).not.toBeNull();

    // SYNTHETIC counterfactuals, POSITIVE direction (the first comparison test above
    // carries the NEGATIVE one): a percentage-point difference keeps its own unit.
    const positive = comparisonPair({ left: { rate: 38.5, netRate: 44.5 }, right: { rate: 100, netRate: 58.5 } });
    const positiveHost = document.createElement("div");
    positiveHost.innerHTML = comparisonSectionHtml(positive, {});
    const grossDelta = positiveHost.querySelector("tr[data-comparison-metric='win_rate_percent'] .comparison-delta");
    expect(grossDelta.dataset.comparisonStatus).toBe("comparable");
    expect(grossDelta.dataset.comparisonDeltaUnit).toBe("percentage_points");
    expect(grossDelta.textContent).toContain(formatSpanishNumber(61.5));
    expect(grossDelta.textContent).toContain(" pp");
    const netDelta = positiveHost.querySelector("tr[data-comparison-metric='net_win_rate_percent'] .comparison-delta");
    expect(netDelta.dataset.comparisonDeltaUnit).toBe("percentage_points");
    expect(netDelta.textContent).toContain(formatSpanishNumber(14));
    expect(netDelta.textContent).toContain(" pp");
  });

  it("names each side's window ORIGIN, dates and clock, and never relabels one as another", async () => {
    document.body.innerHTML = comparisonPageSkeleton();
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ total: 0, counters: { total: 0, approved: 0, rejected: 0 }, source_coverage: [], groups: [], items: [] }) })));
    const { comparisonSectionHtml } = await import("./page.js");
    // The SELECTED side has no configured facts at all, so its usable window is the
    // summary's own MEASURED one; the FINAL side declares configured facts AND a different
    // measured window, so the configured declaration is the one that must be reported.
    const payload = comparisonPair({
      left: { configuredWindow: false, summary: measuredUtcSummary("2022-01-01T00:00:00Z", "2024-12-31T00:00:00Z") },
      right: { configuredWindow: true, summary: measuredUtcSummary("2030-01-01T00:00:00Z", "2030-06-30T00:00:00Z") },
    });
    const host = document.createElement("div");
    host.innerHTML = comparisonSectionHtml(payload, {});
    const note = host.querySelector(".comparison-caveats").textContent;
    // The MEASURED side is named as measured, with its own dates and clock...
    expect(note).toContain("ventana medida del resumen (su propia declaración)");
    expect(note).toContain("2022-01-01T00:00:00Z → 2024-12-31T00:00:00Z");
    expect(note).toContain("reloj: declared_campaign_window_utc");
    // ...the CONFIGURED side is named as configured, with ITS OWN dates...
    expect(note).toContain("ventana configurada (declarada por la campaña)");
    expect(note).toContain("2025-01-01T00:00:00Z → 2025-06-30T00:00:00Z");
    // ...and the window that did NOT support the overlap is never shown as the one that did:
    // the final run's measured 2030 bounds appear nowhere in the note.
    expect(note).not.toContain("2030-01-01");
    expect(note).not.toContain("2030-06-30");
    // The two origins are allowed to differ, and the overlap is still decided.
    expect(note).toContain("No se solapan según sus límites declarados");
    expect(note).not.toContain("origen de ventana no declarado");
  });

  it("renders a one-sided provenance declaration as a refusal and still shows each run's own fact", async () => {
    document.body.innerHTML = comparisonPageSkeleton();
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ total: 0, counters: { total: 0, approved: 0, rejected: 0 }, source_coverage: [], groups: [], items: [] }) })));
    const { comparisonSectionHtml } = await import("./page.js");
    const payload = comparisonPair();
    // ONLY the selected-IS run declares a code identity; the final run carries none.
    payload.selected_is.snapshot.context.code_identity = {
      value: "code:selected", status: "available", reason: "persisted_code_identity", source_ref: "design#code",
    };
    const host = document.createElement("div");
    host.innerHTML = comparisonSectionHtml(payload, {});
    const section = host.querySelector(".comparison-panel");
    const row = section.querySelector("tr[data-comparison-metric='profit_factor']");
    expect(row.dataset.comparisonStatus).toBe("not_comparable");
    const delta = row.querySelector(".comparison-delta");
    expect(delta.textContent).toContain("declared_provenance_missing_counterpart:code_identity");
    expect(delta.textContent).toContain("solo una de las ejecuciones declara la identidad de procedencia");
    expect(delta.querySelector(".comparison-value").textContent).toBe("—");
    // Both originals stay visible...
    expect(row.querySelectorAll("[data-comparison-cell='value'] .comparison-value")).toHaveLength(2);
    // ...and each run discloses its OWN fact: the declared one beside the absent one.
    const declaredRow = section.querySelector(".comparison-provenance[data-comparison-run='selected_is'] [data-comparison-fact='code_identity']");
    expect(declaredRow.querySelector(".comparison-fact-value").textContent).toBe("code:selected");
    const absentRow = section.querySelector(".comparison-provenance[data-comparison-run='final_oos'] [data-comparison-fact='code_identity']");
    expect(absentRow.querySelector(".comparison-fact-value").textContent).toBe("—");
  });

  it("renders the sampled-population refusal, keeping both originals and inventing no delta", async () => {
    document.body.innerHTML = comparisonPageSkeleton();
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ total: 0, counters: { total: 0, approved: 0, rejected: 0 }, source_coverage: [], groups: [], items: [] }) })));
    const { comparisonSectionHtml } = await import("./page.js");
    const payload = comparisonPair();
    // The final run reports the net rate over its paired slices WITHOUT the measured size
    // the contract requires for that population.
    const paired = payload.final_oos.snapshot.groups.find((group) => group.key === "paired");
    paired.metrics.find((metric) => metric.identifier === "net_win_rate_percent").sample_size = null;
    const host = document.createElement("div");
    host.innerHTML = comparisonSectionHtml(payload, {});
    const row = host.querySelector("tr[data-comparison-metric='net_win_rate_percent']");
    expect(row.dataset.comparisonStatus).toBe("not_comparable");
    const delta = row.querySelector(".comparison-delta");
    expect(delta.dataset.comparisonStatus).toBe("not_comparable");
    expect(delta.textContent).toContain("metric_sample_size_not_evidenced_on_right");
    expect(delta.textContent).toContain("tamaño de muestra medido");
    expect(delta.querySelector(".comparison-value").textContent).toBe("—");
    const cells = row.querySelectorAll("[data-comparison-cell='value'] .comparison-value");
    expect(cells).toHaveLength(2);
    expect(cells[0].textContent).toBe(formatSpanishNumber(55));
    expect(cells[1].textContent).toBe(formatSpanishNumber(55));
  });

  it("styles the table as a labeled local scroll region without viewport overflow", async () => {
    document.body.innerHTML = comparisonPageSkeleton();
    const css = readFileSync(`${process.cwd()}/report/final-results/page.css`, "utf8");
    expect(css).toMatch(/\.comparison-table-region\s*\{[^}]*overflow-x:\s*auto/);
    expect(css).toMatch(/\.comparison-table-region\s*\{[^}]*max-width:\s*100%/);
    expect(css).toContain(".comparison-table-region:focus-visible");
    expect(css).toMatch(/\.comparison-table\s*\{[^}]*width:\s*100%/);
    // The table keeps a readable width of its own, and the region above scrolls it
    // locally under keyboard control -- which is the purpose of that region.
    expect(css).toMatch(/\.comparison-table\s*\{[^}]*min-width:\s*720px/);
    expect(css).toMatch(/\.comparison-table caption\s*\{[^}]*text-align:\s*left/);
    expect(css).toContain('.comparison-table tbody th[scope="row"]');
    expect(css).toMatch(/\.comparison-provenance\s*\{[^}]*margin-top:/);
    expect(css).toMatch(/\.comparison-provenance ul\s*\{[^}]*grid-template-columns:\s*1fr/);
    expect(css).toMatch(/\.comparison-reason-label\s*\{[^}]*display:\s*block/);
    expect(css).toMatch(/@media \(max-width: 760px\) \{[^@]*\.comparison-table/);
    // The page may not acquire a fixed width that would push a 390px viewport into
    // horizontal overflow -- the same guard the existing stylesheet already carries.
    // The comparison table is the single exception, and only because its own labelled
    // region scrolls it: strip that rule and the guard still holds everywhere else.
    expect(css.replace(/\.(?:comparison-table|catalogue-table)\s*\{[^}]*\}/g, "")).not.toMatch(/(?:^|[;{])\s*(?:width|min-width):\s*(?:[4-9]\d{2,}|[1-9]\d{3,})px/m);
  });
});

describe("shared table idiom on the comparison, summary and historical tables", () => {
  async function comparisonHost(options = {}) {
    document.body.innerHTML = comparisonPageSkeleton();
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ total: 0, counters: { total: 0, approved: 0, rejected: 0 }, source_coverage: [], groups: [], items: [] }) })));
    const { comparisonSectionHtml, comparisonDeltaCell } = await import("./page.js");
    const payload = comparisonPair({
      left: { netProfit: 4200, factor: 1.5, rate: 100, netRate: 58.5, days: 60, summary: comparisonSummarySection("2024-01-01", "2024-03-01") },
      right: { netProfit: 4333.5, factor: 2, rate: 38.5, netRate: 44.5, days: 60, summary: comparisonSummarySection("2025-01-01", "2025-03-01") },
      ...options,
    });
    const host = document.createElement("div");
    host.innerHTML = comparisonSectionHtml(payload, { left: "IS revalidado M4", right: "OOS final M4" });
    return { host, comparisonDeltaCell };
  }

  it("uses the shared wrapper, table class and numeric classes without making the comparison sortable", async () => {
    const { host } = await comparisonHost();
    const region = host.querySelector(".comparison-table-region");
    const table = region.querySelector("table.comparison-table");
    expect(region.classList.contains("data-table-wrap")).toBe(true);
    expect(table.classList.contains("data-table")).toBe(true);
    expect(table.querySelector("caption").textContent).toContain("OOS final − IS seleccionado");
    expect(table.hasAttribute("data-sortable")).toBe(false);
    expect(table.querySelector("button")).toBeNull();
    expect(table.querySelector("thead th[aria-sort]")).toBeNull();
    // The row order is the comparison policy's: group order, then the summary.
    expect([...table.querySelectorAll("tr.comparison-group-row > th small")].slice(0, 3).map((node) => node.textContent)).toEqual(["economy", "risk", "trades"]);
    expect(table.querySelector("tr[data-comparison-metric='profit_factor'] td.comparison-delta").classList.contains("num")).toBe(true);
  });

  it("states each delta's sign and direction in words only from the declared direction table", async () => {
    const { host } = await comparisonHost();
    const delta = (identifier) => host.querySelector(`tr[data-comparison-metric='${identifier}'] td.comparison-delta`);
    const factor = delta("profit_factor");
    expect(factor.querySelector(".comparison-value").textContent).toBe("+" + formatSpanishNumber(0.5));
    expect(factor.querySelector(".comparison-direction").textContent).toBe("OOS mayor que IS");
    expect(factor.className).not.toMatch(/sign-/);
    expect(factor.textContent).not.toMatch(/mejor para|peor para/);
    // The declared direction is data only: the row header has no title and no rendered markup says "favorable".
    expect(host.querySelector("tr[data-comparison-metric='profit_factor'] th[scope='row']").hasAttribute("title")).toBe(false);
    expect(host.querySelector("[title]")).toBeNull();
    expect(host.innerHTML).not.toMatch(/favorable/i);
    const gross = delta("win_rate_percent");
    expect(gross.querySelector(".comparison-value").textContent).toBe(formatSpanishNumber(-61.5) + " pp");
    expect(gross.querySelector(".comparison-direction").textContent).toBe("OOS menor que IS");
    expect(gross.className).not.toMatch(/sign-/);
    expect(gross.textContent).not.toMatch(/mejor para|peor para/);
    // The existing difference label and unit stay.
    expect(gross.textContent).toContain("OOS final − IS seleccionado");
    expect(gross.textContent).toContain("Puntos porcentuales");
    // A refused difference states no direction and no tint, and keeps its reason.
    const refused = delta("net_profit");
    expect(refused.querySelector(".comparison-direction")).toBeNull();
    expect(refused.className).not.toMatch(/sign-/);
    expect(refused.querySelector(".comparison-value").textContent).toBe("—");
    expect(refused.classList.contains("cell-null")).toBe(true);
    expect(refused.textContent).toContain("observation_basis_not_proven");
  });

  it("gives the signed difference and no judgment word where the direction is undeclared, and the zero case no direction", async () => {
    const { comparisonDeltaCell } = await comparisonHost();
    const cell = (row) => { const tr = document.createElement("table"); tr.innerHTML = "<tbody><tr>" + comparisonDeltaCell(row) + "</tr></tbody>"; return tr.querySelector("td"); };
    const undeclared = cell({ identifier: "unlisted_metric", status: "comparable", delta: 1.5, deltaUnit: "ratio" });
    expect(undeclared.querySelector(".comparison-value").textContent).toBe("+" + formatSpanishNumber(1.5));
    expect(undeclared.querySelector(".comparison-direction").textContent).toBe("OOS mayor que IS");
    expect(undeclared.textContent).not.toMatch(/mejor|peor/);
    expect(undeclared.className).not.toMatch(/sign-/);
    const negative = cell({ identifier: "unlisted_metric", status: "comparable", delta: -2, deltaUnit: "ratio" });
    expect(negative.querySelector(".comparison-value").textContent).toBe(formatSpanishNumber(-2));
    expect(negative.querySelector(".comparison-direction").textContent).toBe("OOS menor que IS");
    const zero = cell({ identifier: "profit_factor", status: "comparable", delta: 0, deltaUnit: "ratio" });
    expect(zero.querySelector(".comparison-value").textContent).toBe("0");
    expect(zero.querySelector(".comparison-direction").textContent).toBe("Sin diferencia");
    expect(zero.className).not.toMatch(/sign-/);
  });

  it("renders every existing caveat verbatim as a callout note and adds no winner or verdict", async () => {
    const { host } = await comparisonHost({ campaignSpec: { what: "x" } });
    const notes = [...host.querySelectorAll(".comparison-caveats > p.comparison-note")];
    expect(notes.length).toBeGreaterThanOrEqual(6);
    for (const note of notes) {
      expect(note.classList.contains("callout"), note.textContent).toBe(true);
      expect(note.getAttribute("role")).toBe("note");
    }
    const text = notes.map((note) => note.textContent).join("\n");
    expect(text).toContain("no hay umbral, mejora, ventaja ni veredicto, y una diferencia positiva de riesgo no significa una mejora.");
    expect(text).toContain("Son ejecuciones separadas; esta evidencia no permite afirmar independencia estadística.");
    expect(text).toContain("no se calcula ninguna diferencia y se conservan ambos valores originales");
    expect(host.querySelector(".comparison-panel .chart-unit").textContent).toBe("Descriptivo · sin veredicto");
    expect(host.querySelector("[data-winner], .winner, .verdict-badge")).toBeNull();
  });

  it("escapes hostile titles in the comparison headers", async () => {
    document.body.innerHTML = comparisonPageSkeleton();
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ total: 0, counters: { total: 0, approved: 0, rejected: 0 }, source_coverage: [], groups: [], items: [] }) })));
    const { comparisonSectionHtml } = await import("./page.js");
    const host = document.createElement("div");
    host.innerHTML = comparisonSectionHtml(comparisonPair({}), { left: "<script>alert(1)</script>", right: "<img src=x onerror=alert(2)>" });
    expect(host.querySelector("script")).toBeNull();
    expect(host.querySelector("img")).toBeNull();
    expect(host.querySelector("thead").textContent).toContain("<script>alert(1)</script>");
  });
});

describe("shared table idiom on the captured historical report", () => {
  // Same shell harness as the position-opening suite: the real index.html, the real
  // module imported against this DOM, and every global restored afterwards.
  async function openShell(fetchStub, run) {
    const html = readFileSync(`${process.cwd()}/report/final-results/index.html`, "utf8");
    const dom = new JSDOM(html, { pretendToBeVisual: true, url: "https://example.invalid/reports/final-results.html" });
    const previous = { document: globalThis.document, window: globalThis.window };
    globalThis.document = dom.window.document;
    globalThis.window = dom.window;
    vi.stubGlobal("location", dom.window.location);
    vi.stubGlobal("history", dom.window.history);
    vi.stubGlobal("fetch", fetchStub());
    try {
      vi.resetModules();
      mockVendor();
      applyFakeTokens(dom.window.document, "dark");
      await import("./page.js");
      return await run(dom.window.document, dom.window);
    } finally {
      vi.resetModules();
      vi.doUnmock("./vendor-lightweight-charts.mjs");
      globalThis.document = previous.document;
      globalThis.window = previous.window;
      vi.unstubAllGlobals();
      dom.window.close();
    }
  }

  async function openHistorical(check, mutate = () => {}) {
    const payload = capturedApiDto();
    mutate(payload);
    await openShell(() => vi.fn(() => Promise.resolve(new Response(JSON.stringify(payload), { headers: { "Content-Type": "application/json" } }))), async (document, window) => {
      window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=20260805-xauusd-h4-macd-rsi-c001#etapa-final_oos_m4");
      window.dispatchEvent(new window.PopStateEvent("popstate"));
      await vi.waitFor(() => expect(document.querySelector("#historical-oos-panel")).not.toBeNull());
      await check(document, payload.historical_reported_oos.documented_metrics.records);
    });
  }

  it("gives the summary tables a header, numeric cells and a sign tint that follows the existing tone", async () => {
    await openHistorical((document) => {
      const groups = [...document.querySelectorAll("#historical-oos-panel .summary-table-group")];
      expect(groups.map((group) => group.querySelector("h3").textContent)).toEqual(["Rentabilidad", "Riesgo", "Operaciones y duración"]);
      for (const group of groups) {
        const table = group.querySelector("table");
        expect(table.classList.contains("data-table")).toBe(true);
        expect(table.querySelector("caption").textContent).toBe(group.querySelector("h3").textContent);
        expect([...table.querySelectorAll("thead th")].map((th) => [th.textContent, th.getAttribute("scope")])).toEqual([["Métrica", "col"], ["Valor", "col"]]);
        expect(table.hasAttribute("data-sortable")).toBe(false);
      }
      const rows = [...document.querySelectorAll("#historical-oos-panel .summary-table-row")];
      const tinted = rows.filter((row) => row.classList.contains("tone-positive") || row.classList.contains("tone-negative"));
      expect(tinted.length).toBeGreaterThan(0);
      for (const row of rows) {
        const cell = row.querySelector("td");
        expect(cell.classList.contains("num")).toBe(true);
        expect(cell.classList.contains("sign-positive")).toBe(row.classList.contains("tone-positive"));
        expect(cell.classList.contains("sign-negative")).toBe(row.classList.contains("tone-negative"));
        expect(cell.classList.contains("cell-null"), row.dataset.summaryTableField).toBe(cell.querySelector("strong").textContent === "—");
      }
    });
  });

  it("gives every summary region of a detail with historical and native summaries its own accessible name", async () => {
    await openHistorical((document) => {
      const detail = document.querySelector("#detail");
      const named = [...detail.querySelectorAll("[role='region'], section[aria-label], nav[aria-label], aside[aria-label], header[aria-label]")]
        .filter((node) => !node.closest("[hidden]"));
      const names = named.map((node) => node.getAttribute("aria-label"));
      expect(named.every((node) => names[named.indexOf(node)])).toBe(true);
      const duplicated = names.filter((name, index) => names.indexOf(name) !== index);
      expect(duplicated).toEqual([]);
      const groups = [...detail.querySelectorAll(".summary-table-group")];
      expect(groups.some((group) => group.closest("#historical-oos-panel"))).toBe(true);
      expect(groups.some((group) => !group.closest("#historical-oos-panel"))).toBe(true);
      const nativeHost = [...detail.querySelectorAll("#runview .primary-summary h2")].find((heading) => !heading.closest("#historical-oos-panel")).textContent.replace(/^Resumen principal · /, "");
      for (const group of groups) {
        const host = group.closest("#historical-oos-panel") ? detail.querySelector("#historical-oos-panel h2").textContent : nativeHost;
        expect(host).not.toBe("");
        expect(group.getAttribute("aria-label")).toBe(`${host} · ${group.querySelector("h3").textContent}: métricas locales`);
        expect(group.querySelector("h3").textContent).toBe(group.querySelector("caption").textContent);
      }
      for (const wrapper of detail.querySelectorAll(".summary-tables")) {
        expect(wrapper.getAttribute("aria-label")).toMatch(/^Detalle resumido de métricas · .+/);
      }
      // The context lives in the accessible name only: the visible labels are unchanged.
      for (const historical of [true, false]) {
        const headings = [...detail.querySelectorAll("#runview .summary-table-group h3")].filter((heading) => Boolean(heading.closest("#historical-oos-panel")) === historical);
        expect(headings.map((heading) => heading.textContent)).toEqual(["Rentabilidad", "Riesgo", "Operaciones y duración"]);
      }
      expect(detail.textContent).not.toContain("métricas locales");
      expect(detail.textContent).not.toContain("Detalle resumido de métricas");
    }, (payload) => {
      const { snapshot } = snapshotPayload();
      payload.final_oos.snapshot = { ...snapshot, identity: { ...snapshot.identity, role: "final_oos", stage: "out-of-sample" } };
    });
  });

  it("sorts the documented trades by their exact number, with the default order one click cycle away", async () => {
    await openHistorical((document, records) => {
      const details = [...document.querySelectorAll("#historical-oos-panel details.historical-records")].find((node) => node.querySelector("summary").textContent.startsWith("Operaciones documentadas"));
      const wrap = details.querySelector(".historical-records-scroll");
      const table = wrap.querySelector("table");
      expect(wrap.classList.contains("data-table-wrap")).toBe(true);
      expect(table.classList.contains("data-table")).toBe(true);
      expect(table.hasAttribute("data-sortable")).toBe(true);
      const heads = [...table.querySelectorAll("thead th")];
      expect(heads.map((th) => th.querySelector("button").textContent)).toEqual(["number", "side", "entry time", "exit time", "hold days", "gross", "net", "commission", "swap", "volume", "is orphan"]);
      expect(heads.every((th) => th.getAttribute("aria-sort") === "none")).toBe(true);
      const net = heads.find((th) => th.textContent === "net");
      const first = () => table.querySelector("tbody tr").querySelectorAll("td")[heads.indexOf(net)];
      const defaultOrder = [...table.querySelectorAll("tbody tr")].map((row) => row.cells[0].textContent);
      expect(defaultOrder).toEqual(records.trades.map((trade) => String(trade.number)));
      net.querySelector("button").click();
      expect(net.getAttribute("aria-sort")).toBe("ascending");
      expect(first().dataset.sortValue).toBe(String(Math.min(...records.trades.map((trade) => trade.net))));
      expect(first().textContent).toBe(first().dataset.sortValue);
      net.querySelector("button").click();
      expect(net.getAttribute("aria-sort")).toBe("descending");
      expect(first().dataset.sortValue).toBe(String(Math.max(...records.trades.map((trade) => trade.net))));
      net.querySelector("button").click();
      expect(net.getAttribute("aria-sort")).toBe("none");
      expect([...table.querySelectorAll("tbody tr")].map((row) => row.cells[0].textContent)).toEqual(defaultOrder);
      expect(table.querySelectorAll("tbody tr")).toHaveLength(records.trades.length);
      expect(table.querySelector("tbody td:not(.num)")).not.toBeNull();
    });
  });

  it("applies the idiom to the breakdown tables without making them sortable", async () => {
    await openHistorical((document) => {
      const tables = [...document.querySelectorAll("#historical-oos-panel .historical-breakdown-table")];
      expect(tables.length).toBeGreaterThanOrEqual(5);
      for (const table of tables) {
        expect(table.classList.contains("data-table")).toBe(true);
        expect(table.closest(".historical-records-scroll").classList.contains("data-table-wrap")).toBe(true);
        expect(table.hasAttribute("data-sortable")).toBe(false);
        expect(table.querySelector("button")).toBeNull();
      }
    });
  });

  it("renders hostile record values, headers and display names as text in every new template", async () => {
    const hostile = "<script>alert(1)</script>";
    await openHistorical((document) => {
      const root = document.querySelector("#detail");
      expect(root.querySelector("script")).toBeNull();
      const trades = [...document.querySelectorAll("#historical-oos-panel details.historical-records")].find((node) => node.querySelector("summary").textContent.startsWith("Operaciones documentadas"));
      expect(trades.querySelector("tbody td:nth-child(2)").textContent).toBe(hostile);
      expect(trades.querySelector("tbody td:nth-child(2)").dataset.sortValue).toBe(hostile);
      const breakdown = document.querySelector("#historical-oos-panel .historical-breakdown-table");
      expect(breakdown.querySelector("script")).toBeNull();
      expect(breakdown.textContent).toContain(hostile);
      expect(root.textContent).toContain(hostile);
    }, (payload) => {
      const records = payload.historical_reported_oos.documented_metrics.records;
      records.trades[0].side = hostile;
      const [key] = Object.keys(records.breakdowns);
      const rows = Array.isArray(records.breakdowns[key]) ? records.breakdowns[key] : [records.breakdowns[key]];
      const first = rows.find((row) => row && typeof row === "object");
      first[Object.keys(first)[0]] = hostile;
      payload.identity.display_name = hostile;
    });
  });
});
