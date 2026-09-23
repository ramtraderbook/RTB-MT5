import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { JSDOM } from "jsdom";
import { renderCatalogueCharts } from "./catalogue.mjs";
import { renderCombinedChart, renderMiniChart, renderRunChart } from "./charts.mjs";
import { catalogueQuery, facets, mergePage, requestPath, routeFromUrl } from "./helpers.mjs";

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

function chartRun(label = "OOS final M4") {
  return { label, balance: { available: true, samples } };
}

describe("final-results routes and chart inspection", () => {
  it("uses source-qualified direct routes while reserving section hashes for navigation", () => {
    const route = routeFromUrl("/reports/final-results.html?symbol=EURUSD&source=pilot&candidate=candidate-1#recorrido");
    const query = catalogueQuery({ get: (key) => ({ search: "ema", symbol: "EURUSD", timeframe: "H1", verdict: "" })[key] }, route.query);
    expect(route).toMatchObject({ sourceId: "pilot", candidateId: "candidate-1", detailId: null, hash: "#recorrido" });
    expect(requestPath("/api/reports/final-results.html", query)).toBe("/api/final-results-report?symbol=EURUSD&search=ema&timeframe=H1");
    expect(requestPath("/api/reports/final-results.html", new URLSearchParams(), "candidate-1", "pilot")).toBe("/api/final-results-report/sources/pilot/candidate-1");
    expect(routeFromUrl("/reports/final-results.html#legacy-candidate").detailId).toBe("legacy-candidate");
    expect(routeFromUrl("/reports/final-results.html#resultado").detailId).toBeNull();
    expect(facets([{ symbol: "EURUSD", timeframe: "H1" }])).toEqual({ symbols: ["EURUSD"], timeframes: ["H1"] });
    expect(mergePage([{ result_key: "operational:a" }], [{ result_key: "pilot:a" }, { result_key: "operational:a" }])).toEqual([{ result_key: "operational:a" }, { result_key: "pilot:a" }]);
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
    expect(host.querySelector("output").textContent).toContain("05 ene 2024");
    expect(link.getAttribute("href")).toBe("#candidate");
  }));

  it("renders synchronized balance and drawdown inspection with keyboard and Escape", () => withDom((document, window) => {
    const host = document.getElementById("host");
    renderRunChart(host, chartRun());
    const [balance, drawdown] = host.querySelectorAll("svg");
    expect(host.querySelector("output").hidden).toBe(true);
    balance.dispatchEvent(new window.KeyboardEvent("keydown", { key: "End", bubbles: true }));
    const markers = host.querySelectorAll(".chart-marker");
    expect(markers[0].getAttribute("cx")).toBe(markers[1].getAttribute("cx"));
    expect(host.querySelector("output").textContent).toMatch(/Drawdown monetario: -10 USD/);
    balance.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect(host.querySelector("output").hidden).toBe(true);
    expect(drawdown.getAttribute("role")).toBe("presentation");
    expect(drawdown.hasAttribute("aria-label")).toBe(false);
    expect(drawdown.hasAttribute("tabindex")).toBe(false);
    expect(balance.getAttribute("aria-label")).toMatch(/sincroniza el drawdown/);
    expect(host.querySelectorAll(".chart-tick").length).toBeGreaterThan(2);
    expect(drawdown.classList.contains("drawdown-chart")).toBe(true);
    const plotLeft = Number(balance.getAttribute("data-plot-left"));
    const yLabels = balance.querySelectorAll(".chart-y-tick");
    expect(plotLeft).toBeGreaterThan(80);
    expect([...yLabels].every((label) => label.getAttribute("text-anchor") === "end" && Number(label.getAttribute("x")) < plotLeft)).toBe(true);
    expect(balance.querySelector(".balance-path").getAttribute("d")).toMatch(new RegExp(`^M${plotLeft}\\.`));
  }));

  it("maps pointer coordinates within the visible plot and keeps run markers synchronized", () => withDom((document, window) => {
    const host = document.getElementById("host");
    renderRunChart(host, chartRun());
    const [balance, drawdown] = host.querySelectorAll("svg");
    Object.defineProperty(balance, "getBoundingClientRect", { value: () => ({ left: 10, width: 700 }) });
    const left = Number(balance.dataset.plotLeft);
    const right = Number(balance.dataset.plotRight);
    balance.dispatchEvent(new window.MouseEvent("pointerdown", { clientX: 10 + left, bubbles: true }));
    expect(host.querySelector("output").textContent).toContain("01 ene 2024");
    balance.dispatchEvent(new window.MouseEvent("pointermove", { clientX: 10 + 700 - right, bubbles: true }));
    expect(host.querySelector("output").textContent).toContain("05 ene 2024");
    expect(balance.querySelector(".chart-marker").getAttribute("cx")).toBe(drawdown.querySelector(".chart-marker").getAttribute("cx"));
    expect(balance.getAttribute("viewBox").split(" ").slice(0, 3).join(" ")).toBe(drawdown.getAttribute("viewBox").split(" ").slice(0, 3).join(" "));
  }));

  it("keeps combined paths disconnected and annotates the inter-run reset", () => withDom((document, window) => {
    const host = document.getElementById("host");
    const oos = { label: "OOS final M4", balance: { available: true, samples: [{ time_utc: "2024-02-01T00:00:00Z", balance: 200, drawdown: 0 }] } };
    renderCombinedChart(host, chartRun("IS revalidado M4"), oos);
    expect(host.querySelectorAll(".balance-path")).toHaveLength(2);
    expect(host.querySelector(".reset-marker")).not.toBeNull();
    expect(host.querySelector("output").hidden).toBe(true);
    const chart = host.querySelector("svg");
    chart.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Home", bubbles: true }));
    expect(host.querySelector("output").textContent).toMatch(/IS revalidado/);
  }));

  it("maps nonuniform timestamps at the actual viewport width and hides gap markers", () => withDom((document, window) => {
    const host = document.getElementById("host");
    Object.defineProperty(host, "clientWidth", { value: 1000 });
    const irregular = { label: "IS seleccionado", balance: { available: true, samples: [
      { time_utc: "2024-01-01T00:00:00", balance: 100, drawdown: 0 },
      { time_utc: "2024-01-02T00:00:00", balance: 130, drawdown: 0 },
      { time_utc: "2024-01-11T00:00:00", balance: 110, drawdown: -20 },
    ] } };
    renderRunChart(host, irregular);
    const chart = host.querySelector("svg");
    Object.defineProperty(chart, "getBoundingClientRect", { value: () => ({ left: 30, width: 1000 }) });
    expect(chart.getAttribute("viewBox")).toMatch(/^0 0 1000 /);
    chart.dispatchEvent(new window.MouseEvent("pointermove", { clientX: 30 + 104 + (1000 - 104 - 18) * 0.1 }));
    expect(host.querySelector("output").dataset.sampleTime).toBe("2024-01-02T00:00:00");
    expect(host.querySelector("output").textContent).toContain("130 USD");
    chart.dispatchEvent(new window.MouseEvent("pointermove", { clientX: 31 }));
    expect([...host.querySelectorAll(".chart-marker")].every((marker) => marker.getAttribute("visibility") === "hidden")).toBe(true);

    const final = { label: "OOS final", balance: { available: true, samples: [
      { time_utc: "2024-01-21T00:00:00", balance: 200, drawdown: 0 },
      { time_utc: "2024-01-31T00:00:00", balance: 220, drawdown: 0 },
    ] } };
    renderCombinedChart(host, irregular, final);
    const combined = host.querySelector("svg");
    Object.defineProperty(combined, "getBoundingClientRect", { value: () => ({ left: 30, width: 1000 }) });
    combined.dispatchEvent(new window.MouseEvent("pointermove", { clientX: 30 + 104 + (1000 - 104 - 18) / 2 }));
    expect(host.querySelector("output").hidden).toBe(true);
    expect([...host.querySelectorAll(".chart-marker")].every((marker) => marker.getAttribute("visibility") === "hidden")).toBe(true);
  }));

  it("keeps a touch selection after pointerup and pointerleave, but clears intentional mouse leave and Escape", () => withDom((document, window) => {
    const host = document.getElementById("host");
    renderRunChart(host, chartRun());
    const chart = host.querySelector("svg");
    Object.defineProperty(chart, "getBoundingClientRect", { value: () => ({ left: 10, width: 700 }) });
    const dispatch = (type, pointerType, clientX = 10 + 394) => {
      const event = new window.MouseEvent(type, { clientX, bubbles: true });
      Object.defineProperty(event, "pointerType", { value: pointerType });
      chart.dispatchEvent(event);
    };
    dispatch("pointerdown", "touch");
    expect(host.querySelector("output").dataset.sampleTime).toBe("2024-01-03T00:00:00Z");
    dispatch("pointerup", "touch");
    dispatch("pointerout", "touch");
    dispatch("pointerleave", "touch");
    expect(host.querySelector("output").hidden).toBe(false);
    expect([...host.querySelectorAll(".chart-marker")].every((marker) => marker.getAttribute("visibility") === "visible")).toBe(true);
    chart.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect(host.querySelector("output").hidden).toBe(true);
    dispatch("pointermove", "mouse");
    expect(host.querySelector("output").hidden).toBe(false);
    dispatch("pointerleave", "mouse");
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
    const detail = { candidate_id: "candidate-1", campaign_id: "campaign-1", verdict: "approved", identity: { strategy_id: "Estrategia declarada", symbol: "EURUSD", timeframe: "H1" }, recorded_reason: "Motivo persistido de la evaluación.", recorded_summary: { recorded_at_utc: "2025-07-01T00:00:00Z" }, final_oos: run, selected_model4_is: { ...run, label: "IS revalidado M4", metrics: { ...run.metrics, total_trades: 190 } }, exploratory_is: { ...run, label: "IS exploratorio M1", metrics: { ...run.metrics, total_trades: 189 } }, design: { design_id: "design-1", status: "VERIFIED", source: "Persisted logic", source_provenance: "persisted_strategy_design" }, campaign_window: { train_start_utc: "2022-01-01T00:00:00Z", train_end_utc: "2024-12-31T00:00:00Z", oos_start_utc: "2025-01-01T00:00:00Z", oos_end_utc: "2025-06-30T00:00:00Z" }, journey: [{ key: "optimization", label: "Optimización", kind: "optimization", available: true, passes: [{ pass_number: 1, base_params_json: { available: true, value: { fast: 10 } }, grid_points_json: { available: true, value: [{ fast: 8 }, { fast: 10 }, { fast: 12 }, { fast: 14 }, { fast: 16 }, { fast: 18 }, { fast: 20 }] }, grid_metrics_json: { available: true, value: [{ net: 100 }] }, scores_json: { available: true, value: [0.7] }, objective_name: "net", best_index: 0, best_params_json: { available: true, value: { fast: 10 } }, best_score: 0.7, evaluation_window: { from_utc: "2024-01-01T00:00:00Z", to_utc: "2024-06-30T00:00:00Z" }, passed: true, recorded_at_utc: "2025-06-20T00:00:00Z" }] }, { key: "sensitivity", label: "Sensibilidad", available: true, base_params_json: { available: true, value: { fast: 10 } }, grid_points_json: { available: true, value: [{ fast: 8 }] }, grid_metrics_json: { available: true, value: [{ net: 80 }] }, robust_point_fraction: 0.8, baseline_net_profit: 100, evaluation_window: { from_utc: "2024-01-01T00:00:00Z", to_utc: "2024-06-30T00:00:00Z" }, passed: true, recorded_at_utc: "2025-06-20T00:00:00Z" }, { key: "classic_walk_forward", label: "Walk-forward clásico", available: true, fold_windows_json: { available: true, value: [{ train: "2024", test: "2025" }] }, fold_metrics_json: { available: true, value: [{ net: 75 }] }, profitable_fold_fraction: 0.75, max_fold_profit_share: 0.4, provenance_authentication: { status: "recorded_only" }, passed: true, recorded_at_utc: "2025-06-20T00:00:00Z" }, { key: "monte_carlo", label: "Monte Carlo", available: true, result_json: { available: true, value: { distributions: { drawdown: [1, 2] }, criteria: { p90: 2 } } }, real_max_drawdown: 20, passed: true, recorded_at_utc: "2025-06-20T00:00:00Z" }, { key: "professional_attempts", label: "Intentos autenticados", available: true, attempts: [{ attempt_id: "attempt-1", stage: "winner-revalidation", ordinal: 1, shortlist_position: 1, retry_ordinal: 1, dispatched_at_utc: "2025-06-19T00:00:00Z", committed_at_utc: "2025-06-20T00:00:00Z", verdict: "PASS", state: "COMMITTED", receipt_authentication: { status: "authenticated" } }] }], limitations: ["Balance samples are realized balance, not floating equity.", "report files are not database-bound evidence in this projection"] };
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
      limitations: ["Missing evidence is unavailable and is not replaced with zero."],
    };
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve(location.search.includes("candidate=20260804-xauusd-h4-macd-rsi-c001") ? rejectedDetail : location.search.includes("source=pilot") ? pilotDetail : location.search.includes("candidate=candidate-1") ? detail : catalogue) })));
    window.history.replaceState(null, "", "/reports/final-results.html?source=operational&candidate=20260804-xauusd-h4-macd-rsi-c001");
    await import("./page.js");
    await vi.waitFor(() => expect(document.querySelector("#detail h1").textContent).toBe("MACD RSI"));
    expect(document.querySelector("#catalogue").hidden).toBe(true);
    expect(document.querySelector("#runview svg")).toBeNull();
    const requestsBeforeAnchorNavigation = fetch.mock.calls.length;
    window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=20260804-xauusd-h4-macd-rsi-c001#recorrido");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await Promise.resolve();
    expect(fetch).toHaveBeenCalledTimes(requestsBeforeAnchorNavigation);
    expect(document.querySelector("#detail h1").textContent).toBe("MACD RSI");
    window.history.pushState(null, "", "/reports/final-results.html");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await vi.waitFor(() => expect(document.querySelector(".card-middle")).not.toBeNull());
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
    expect(rejectedCard.textContent).toContain("-45,57 USD");
    expect(rejectedCard.textContent).toContain("45,57 USD");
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
    expect(fetch).toHaveBeenCalledTimes(requestsBeforeSourceChange + 1);
    window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=candidate-1#recorrido");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await vi.waitFor(() => expect(document.querySelector("#detail h1").textContent).toBe("Estrategia declarada"));
    expect(fetch).toHaveBeenCalledTimes(requestsBeforeSourceChange + 2);
    const parameterDisclosure = [...document.querySelectorAll("#runview details")].find((node) => node.querySelector("summary").textContent === "Parámetros completos de la ejecución");
    expect(parameterDisclosure.textContent).toContain("InpSmaPeriod");
    expect(parameterDisclosure.textContent).toContain("200");
    expect(parameterDisclosure.textContent).toContain("InpStopAtrMultiple");
    expect(parameterDisclosure.querySelectorAll("[data-parameter]")).toHaveLength(10);
    expect(document.querySelector(".recorded-summary").closest("details").open).toBe(false);
    expect(document.querySelector(".recorded-summary").closest("#evidencia")).not.toBeNull();
    expect(document.querySelector(".notice").textContent).toContain("Motivo registrado");
    expect(document.querySelector(".section-nav")).not.toBeNull();
    expect(document.querySelectorAll("#detail h1")).toHaveLength(1);
    expect(document.querySelectorAll(".phase-card .phase-mini-chart-host")).toHaveLength(3);
    expect(document.querySelectorAll(".phase-card svg, .phase-card .unavailable")).toHaveLength(3);
    const phaseCards = [...document.querySelectorAll(".phase-card")];
    expect(phaseCards.map((card) => card.querySelector(".phase-trades").textContent)).toEqual([
      "Operaciones cerradas: 189",
      "Operaciones cerradas: 190",
      "Operaciones cerradas: 96",
    ]);
    expect(document.querySelector(".detail-meta").textContent).toContain("01 jul 2025");
    expect([...document.querySelectorAll("dl")].every((list) => [...list.children].every((row) => row.querySelector(":scope > dt") && row.querySelector(":scope > dd")))).toBe(true);
    const headlineMetrics = document.querySelectorAll(".metric-strip > .metric-item");
    expect(headlineMetrics).toHaveLength(4);
    expect([...headlineMetrics].map((node) => node.dataset.metric)).toEqual(["net-profit", "return-to-max-drawdown", "max-drawdown-percent", "closed-trades"]);
    expect(document.querySelectorAll(".metric-strip dt")).toHaveLength(4);
    expect(document.querySelectorAll(".metric-strip dd")).toHaveLength(4);
    expect([...headlineMetrics].every((item) => [...item.children].every((child) => ["DT", "DD"].includes(child.tagName)))).toBe(true);
    expect(document.querySelectorAll(".metric-strip dd small")).toHaveLength(4);
    expect(document.querySelector(".chart-reading .context-block strong").textContent).toContain("13.240 USD");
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
    expect(document.querySelector("#evidencia").textContent).toContain("Las muestras de balance son balance realizado");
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
    expect(css).toContain("--section-index: #6f5f49");
    expect(css).toMatch(/\.structured-value span\s*\{[^}]*overflow-wrap:\s*anywhere\s*;/);
    expect(css).not.toMatch(/(?:^|[;{])\s*(?:width|min-width):\s*(?:[4-9]\d{2,}|[1-9]\d{3,})px/m);

    window.history.pushState(null, "", "/reports/final-results.html?source=operational&candidate=20260804-xauusd-h4-macd-rsi-c001#recorrido");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await vi.waitFor(() => expect(document.querySelector("#detail h1").textContent).toBe("MACD RSI"));
    expect(document.querySelectorAll("#detail h1")).toHaveLength(1);
    expect(document.querySelectorAll(".phase-card")).toHaveLength(0);
    expect(document.querySelectorAll(".phase-card .phase-trades")).toHaveLength(0);
    expect(document.querySelector("#detail .badge").textContent).toContain("Rechazada");
    expect(document.querySelector(".recorded-summary").textContent).toContain("Resultado económico persistido");
    expect(document.querySelector(".recorded-summary").textContent).toContain("-25 USD");
    expect(document.querySelector("#runview .unavailable").textContent).toContain("No hay una ejecución vinculada disponible");
    expect(document.querySelector("#runview svg")).toBeNull();
    expect(document.querySelector("[data-view='oos']").textContent).toContain("modelo no autenticado");
    expect(document.querySelector("[data-view='oos']").textContent).not.toContain("M4");
    document.querySelector("[data-view='is']").click();
    expect(document.querySelector("[data-view='is']").getAttribute("aria-pressed")).toBe("true");
    expect(document.querySelector("[data-view='oos']").getAttribute("aria-pressed")).toBe("false");
    expect(document.querySelector("#runview svg")).toBeNull();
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
    expect(document.querySelector(".metric-strip").textContent).toContain("155,3 USD");
    expect(document.querySelector("[data-view='is']").textContent).toBe("IS histórico documentado");
    document.querySelector("[data-view='combined']").click();
    expect(document.querySelectorAll("#runview .balance-path")).toHaveLength(1);
    expect(document.querySelectorAll("#runview .chart-legend span")).toHaveLength(1);
    expect(document.querySelector("#runview .reset-marker")).toBeNull();
    rejectedDetail.final_oos = run;
    rejectedDetail.campaign_spec = { OOS_IS_CONTAMINATED: { what: "Persisted original warning" } };
    await reopenRejected();
    expect(document.querySelector(".quality-warning").textContent).toContain("no valida una ventaja");
    document.querySelector("[data-view='combined']").click();
    expect(document.querySelectorAll(".combined-run-chart-host")).toHaveLength(2);
    expect(document.querySelectorAll("#runview .balance-path")).toHaveLength(2);
    expect(document.querySelector("#runview").textContent).toContain("100.000 USD");
    expect(document.querySelector("#runview .reset-marker")).toBeNull();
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
