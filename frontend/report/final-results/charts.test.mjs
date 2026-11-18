import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { JSDOM } from "jsdom";
import { readFileSync } from "node:fs";
import { configureCharts, disposeCharts, renderCombinedChart, renderMiniChart, renderRunChart } from "./charts.mjs";
import { applyFakeTokens, createFakeCharts, FAKE_TOKENS } from "./chart-fake.mjs";

function withDom(run) {
  const dom = new JSDOM("<main><div id='host'></div></main>", { pretendToBeVisual: true });
  const previous = { document: globalThis.document, window: globalThis.window };
  globalThis.document = dom.window.document;
  globalThis.window = dom.window;
  try { return run(dom.window.document, dom.window); }
  finally {
    globalThis.document = previous.document;
    globalThis.window = previous.window;
    dom.window.close();
  }
}

async function withDomAsync(run) {
  const dom = new JSDOM("<main><div id='host'></div></main>", { pretendToBeVisual: true });
  const previous = { document: globalThis.document, window: globalThis.window };
  globalThis.document = dom.window.document;
  globalThis.window = dom.window;
  try { return await run(dom.window.document, dom.window); }
  finally {
    globalThis.document = previous.document;
    globalThis.window = previous.window;
    dom.window.close();
  }
}

// Same as `withDom`, with the fake factory injected and the dark tokens declared.
function withFake(run, { failOnCreate = false } = {}) {
  return withDom((document, window) => {
    const fake = createFakeCharts({ failOnCreate });
    configureCharts(fake.api);
    applyFakeTokens(document, "dark");
    return run(document, window, fake);
  });
}
function withFakeAsync(run) {
  return withDomAsync(async (document, window) => {
    const fake = createFakeCharts();
    configureCharts(fake.api);
    applyFakeTokens(document, "dark");
    return run(document, window, fake);
  });
}

beforeEach(() => configureCharts(null));
afterEach(() => { configureCharts(null); vi.unstubAllEnvs(); });


const sampleRun = (label, offset = 0) => ({
  label,
  capital: { initial: 100 },
  balance: { available: true, samples: [
    { time_utc: `2024-01-0${offset + 1}T00:00:00Z`, balance: 100, drawdown: 0 },
    { time_utc: `2024-01-0${offset + 2}T00:00:00Z`, balance: 92, drawdown: -8 },
  ] },
});
const frameOf = (host) => host.querySelector(".chart-frame");
const key = (window, node, name) => node.dispatchEvent(new window.KeyboardEvent("keydown", { key: name, bubbles: true }));

describe("run chart composition through the injected factory", () => {
  it("builds one autosized chart with a balance pane over a drawdown pane", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("IS"), { phase: "is", currencyLabel: "divisa no declarada" });
    expect(fake.charts).toHaveLength(1);
    const [chart] = fake.charts;
    expect(chart.options.autoSize).toBe(true);
    expect(chart.series.map((series) => [series.type, series.paneIndex])).toEqual([[fake.AreaSeries, 0], [fake.AreaSeries, 1]]);
    const [balance, drawdown] = chart.series;
    expect(balance.data).toEqual([{ time: 1, value: 100 }, { time: 2, value: 92 }]);
    expect(drawdown.data).toEqual([{ time: 1, value: 0 }, { time: 2, value: -8 }]);
    expect(drawdown.options.invertFilledArea).toBe(true);
    expect(chart.fitCalls).toBe(1);
    expect(chart.paneList.map((pane) => pane.stretch)).toEqual([320, 150]);
    // Dynamic values go through CSSOM custom properties only, never literal style markup.
    host.querySelectorAll("[style]").forEach((node) => expect(node.getAttribute("style")).toMatch(/^(?:--[\w-]+:\s*[^;]+;\s*)+$/));
  }));

  it("resolves IS solid in the balance token and drawdown in its own token from the page tokens", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("IS"), { phase: "is" });
    const [balance, drawdown] = fake.charts[0].series;
    expect(balance.options.lineColor).toBe(FAKE_TOKENS.dark["--balance"]);
    expect(balance.options.lineStyle).toBe(fake.LineStyle.Solid);
    expect(drawdown.options.lineColor).toBe(FAKE_TOKENS.dark["--drawdown"]);
    expect(fake.charts[0].options.layout.textColor).toBe(FAKE_TOKENS.dark["--text"]);
    expect(fake.charts[0].options.grid.horzLines.color).toBe(FAKE_TOKENS.dark["--grid"]);
  }));

  it("reserves dashed strokes for OOS, not inspection crosshairs", () => withFakeAsync(async (document, window, fake) => {
    const host = document.getElementById("host");
    document.body.append(host);
    renderRunChart(host, sampleRun("IS"));
    const solid = { vertLine: { style: fake.LineStyle.Solid }, horzLine: { style: fake.LineStyle.Solid } };
    expect(fake.LineStyle.Solid).not.toBe(fake.LineStyle.Dashed);
    expect(fake.LineStyle.Solid).not.toBe(fake.LineStyle.LargeDashed);
    expect(fake.charts[0].options.crosshair).toMatchObject(solid);
    applyFakeTokens(document, "light");
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(fake.charts[0].optionCalls.at(-1).crosshair).toMatchObject(solid);
  }));

  it("draws an OOS run dashed in the comparison token, by phase and never by verdict", () => withFake((document, window, fake) => {
    for (const verdict of ["approved", "rejected"]) {
      const host = document.getElementById("host");
      renderRunChart(host, { ...sampleRun("OOS"), verdict }, { phase: "oos" });
      const [balance, drawdown] = fake.charts.at(-1).series;
      expect(balance.options.lineColor).toBe(FAKE_TOKENS.dark["--comparison"]);
      expect(balance.options.lineStyle).toBe(fake.LineStyle.Dashed);
      expect(drawdown.options.lineStyle).toBe(fake.LineStyle.Dashed);
    }
    renderRunChart(document.getElementById("host"), sampleRun("IS"), { phase: "is" });
    expect(fake.charts.at(-1).series[0].options.lineStyle).toBe(fake.LineStyle.Solid);
  }));

  it("marks the capital as a solid price line on the balance series and zero on the drawdown pane", () => withFake((document, _window, fake) => {
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("IS"), { phase: "is" });
    const [balance, drawdown] = fake.charts[0].series;
    expect(balance.priceLines).toHaveLength(1);
    expect(balance.priceLines[0].options).toMatchObject({ price: 100, title: "Capital inicial", color: FAKE_TOKENS.dark["--axis"], lineStyle: fake.LineStyle.Solid });
    expect(drawdown.priceLines).toHaveLength(1);
    expect(drawdown.priceLines[0].options).toMatchObject({ price: 0, lineStyle: fake.LineStyle.Solid });
  }));

  it("does not call a derived first retained balance an opening in titles, label, price line or mini chart", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    const derived = sampleRun("OOS"); derived.capital.derived = true;
    renderRunChart(host, derived);
    expect(host.querySelector(".chart-pane-title").textContent).toContain("primer balance conservado (derivado)");
    expect(frameOf(host).getAttribute("aria-label")).toContain("primer balance conservado (derivado)");
    expect(fake.charts[0].series[0].priceLines[0].options.title).toBe("Primer balance conservado (derivado)");
    renderMiniChart(host, derived);
    expect(host.querySelector("svg.result-chart").getAttribute("aria-label")).toContain("primer balance conservado (derivado)");
    const archived = sampleRun("IS histórico");
    archived.capital = { initial: 100, source: "first_recorded_curve_sample" };
    renderRunChart(host, archived);
    expect(host.querySelector(".chart-pane-title").textContent).toContain("primer balance conservado (derivado)");
    renderCombinedChart(host, sampleRun("IS", 2), derived);
    expect(host.querySelector(".chart-pane-title").textContent).toContain("capital inicial y primer balance conservado (derivado)");
  }));

  it("keeps the pane titles, the honesty line and the zero-line wording", () => withFake((document) => {
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("IS"), { currencyLabel: "divisa no declarada" });
    const titles = [...host.querySelectorAll(".chart-pane-title")].map((node) => node.textContent);
    expect(titles[0]).toContain("Balance realizado · divisa no declarada · línea fina continua: capital inicial");
    expect(titles[1]).toContain("Drawdown monetario · divisa no declarada · cero: línea fina continua");
    expect(titles.join(" ")).not.toMatch(/discontinu/);
  }));

  it("enables wheel/pinch zoom and drag pan but not touch kinetic scroll, and offers 'Restablecer zoom'", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("IS"));
    const { options, fitCalls } = fake.charts[0];
    expect(options.handleScale).toMatchObject({ mouseWheel: true, pinch: true });
    expect(options.handleScroll).toMatchObject({ pressedMouseMove: true, horzTouchDrag: true });
    expect(options.kineticScroll.touch).toBe(false);
    const button = host.querySelector("button.chart-reset");
    expect(button.textContent).toBe("Restablecer zoom");
    expect(button.type).toBe("button");
    button.click();
    expect(fake.charts[0].fitCalls).toBe(fitCalls + 1);
    expect(fake.charts[0].series.every((series) => series.scale.optionCalls.some((call) => call.autoScale === true))).toBe(true);
  }));

  it("uses compact heights under 480 px and restores them from the library's size events", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    Object.defineProperty(host, "clientWidth", { value: 320, configurable: true });
    renderRunChart(host, sampleRun("IS"));
    const chart = fake.charts[0];
    expect(chart.paneList.map((pane) => pane.stretch)).toEqual([240, 120]);
    Object.defineProperty(frameOf(host), "clientWidth", { value: 900, configurable: true });
    chart.sizeHandlers.forEach((handler) => handler(900, 400));
    expect(chart.paneList.map((pane) => pane.stretch)).toEqual([320, 150]);
    expect(frameOf(host).style.getPropertyValue("--chart-height")).toBe("501px");
  }));

  it("formats prices and dates with the page's Spanish helpers", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("IS"));
    const { localization, timeScale } = fake.charts[0].options;
    expect(localization.priceFormatter(1234.5)).toBe("1234,5");
    expect(localization.timeFormatter(2)).toBe("02/01/2024 · 2024-01-02T00:00:00Z reloj no documentado");
    expect(timeScale.tickMarkFormatter(2)).toBe("02/01/2024 00:00");
    expect(timeScale.tickMarkFormatter(99)).toBe("");
  }));

  it("keeps the long chart notes in a closed disclosure without hiding zoom", () => withFake((document) => {
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("IS"));
    const guide = host.querySelector("details.chart-reading-guide");
    expect(guide?.open).toBe(false);
    expect(guide.querySelector("summary").textContent).toBe("Cómo leer el gráfico");
    expect(guide.querySelector(".chart-axis-note").textContent).toContain("no es proporcional al tiempo calendario");
    expect(host.querySelector(".chart-reset").closest("details")).toBeNull();
  }));

  it("uses date-only ticks on a narrow chart and preserves the full inspection timestamp", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    Object.defineProperty(window.HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 320 });
    renderRunChart(host, sampleRun("IS"));
    const { timeScale, localization } = fake.charts[0].options;
    expect(timeScale.tickMarkFormatter(2)).toBe("02/01/2024");
    expect(localization.timeFormatter(2)).toBe("02/01/2024 · 2024-01-02T00:00:00Z reloj no documentado");
  }));

  it("maps every ordinal back to its own sample through the injected date formatter and the preserved clock", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    const seen = [];
    const dateFormatter = (value) => { seen.push(value); return `fecha(${value.slice(0, 10)})`; };
    renderRunChart(host, sampleRun("IS"), { dateFormatter, clockLabel: "UTC" });
    const { localization, timeScale } = fake.charts[0].options;
    seen.length = 0; // The summary text also formats dates; only the axis callbacks are under test.
    expect(timeScale.tickMarkFormatter(1)).toBe("fecha(2024-01-01) 00:00");
    expect(localization.timeFormatter(2)).toBe("fecha(2024-01-02) · 2024-01-02T00:00:00Z UTC");
    expect(seen).toEqual(["2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z"]);
  }));

  it("draws two samples of the same second at distinct ordinals and reaches both by keyboard with their exact timestamps", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    const run = sampleRun("IS");
    run.balance.samples = [
      { time_utc: "2024-01-01T00:00:00Z", balance: 100, drawdown: 0 },
      { time_utc: "2024-01-01T00:00:00Z", balance: 97, drawdown: -30 },
      { time_utc: "2024-01-02T00:00:00Z", balance: 92, drawdown: -8 },
    ];
    renderRunChart(host, run);
    const [balance, drawdown] = fake.charts[0].series;
    expect(balance.data).toEqual([{ time: 1, value: 100 }, { time: 2, value: 97 }, { time: 3, value: 92 }]);
    expect(drawdown.data).toEqual([{ time: 1, value: 0 }, { time: 2, value: -30 }, { time: 3, value: -8 }]);
    const frame = frameOf(host);
    const output = host.querySelector("output");
    key(window, frame, "Home");
    expect(output.textContent).toContain("Balance realizado: 100 ");
    expect(output.dataset.sampleTime).toBe("2024-01-01T00:00:00Z");
    key(window, frame, "ArrowRight");
    expect(output.textContent).toContain("Balance realizado: 97 ");
    expect(output.textContent).toContain("Drawdown monetario: -30 ");
    expect(output.dataset.sampleTime).toBe("2024-01-01T00:00:00Z");
    expect(fake.charts[0].crosshairCalls.at(-1)).toMatchObject({ price: 97, time: 2 });
    key(window, frame, "ArrowRight");
    expect(output.textContent).toContain("Balance realizado: 92 ");
    fake.charts[0].moveCrosshair(2);
    expect(output.textContent).toContain("Balance realizado: 97 ");
  }));

  it("states in the reading guide and chart label that the horizontal axis is one position per sample", () => withFake((document) => {
    const host = document.getElementById("host");
    const caption = "Eje horizontal: una posición por muestra registrada: la apertura y cada operación cerrada; no es proporcional al tiempo calendario.";
    renderRunChart(host, sampleRun("IS"));
    const note = host.querySelector(".chart-heading .chart-axis-note");
    expect(note.textContent).toBe(caption);
    expect(note.hidden).toBe(false);
    expect(note.getAttribute("style")).toBeNull();
    const guide = host.querySelector(".chart-reading-guide");
    expect([...guide.children].slice(1).map((node) => node.className)).toEqual(["chart-pane-title", "chart-pane-title drawdown-label", "chart-axis-note"]);
    guide.open = true;
    expect(guide.contains(note)).toBe(true);
    const label = frameOf(host).getAttribute("aria-label");
    expect(label).toContain("eje horizontal: una posición por muestra registrada (la apertura y cada operación cerrada), no proporcional al tiempo calendario");
    expect(label).toContain("2 muestras");
    renderCombinedChart(host, sampleRun("IS"), sampleRun("OOS", 3));
    expect(host.querySelector(".chart-axis-note").textContent).toBe(caption);
    expect(frameOf(host).getAttribute("aria-label")).toContain("eje horizontal: una posición por muestra registrada (la apertura y cada operación cerrada)");
  }));

  it("words the horizontal axis from the same capital provenance as the baseline label", () => withFake((document) => {
    const host = document.getElementById("host");
    const derived = (label, offset) => { const run = sampleRun(label, offset); run.capital.derived = true; return run; };
    const noteOf = () => host.querySelector(".chart-axis-note").textContent;
    const labelOf = () => frameOf(host).getAttribute("aria-label");
    const note = (list) => `Eje horizontal: una posición por muestra registrada: ${list}; no es proporcional al tiempo calendario.`;
    const label = (list) => `eje horizontal: una posición por muestra registrada (${list}), no proporcional al tiempo calendario`;
    const derivedList = "el primer balance conservado y cada operación cerrada";
    const mixedList = "el primer balance conservado de cada ejecución y cada operación cerrada";
    const documentedList = "la apertura y cada operación cerrada";
    renderRunChart(host, derived("OOS", 0));
    expect(noteOf()).toBe(note(derivedList));
    expect(labelOf()).toContain(label(derivedList));
    expect(noteOf()).not.toContain("apertura"); expect(labelOf()).not.toContain("apertura");
    renderCombinedChart(host, derived("IS", 0), derived("OOS", 3));
    expect(noteOf()).toBe(note(derivedList));
    expect(labelOf()).toContain(label(derivedList));
    renderRunChart(host, sampleRun("IS"));
    expect(noteOf()).toBe(note(documentedList));
    expect(labelOf()).toContain(label(documentedList));
    renderCombinedChart(host, sampleRun("IS", 0), sampleRun("OOS", 3));
    expect(noteOf()).toBe(note(documentedList));
    renderCombinedChart(host, sampleRun("IS", 0), derived("OOS", 3));
    expect(noteOf()).toBe(note(mixedList));
    expect(labelOf()).toContain(label(mixedList));
    expect(noteOf()).not.toContain("apertura"); expect(labelOf()).not.toContain("apertura");
  }));

  it("emits whitespace, not zeros, for a sample without a measured value", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    const run = sampleRun("IS");
    run.balance.samples[1].drawdown = null;
    renderRunChart(host, run);
    expect(fake.charts[0].series[1].data[1]).toEqual({ time: 2 });
  }));

  it("is independent of the host timezone for the reported-calendar surrogate", () => {
    for (const timezone of ["UTC", "America/New_York"]) {
      vi.stubEnv("TZ", timezone);
      withFake((document, window, fake) => {
        const host = document.getElementById("host");
        const run = { label: "OOS histórico", balance: { available: true, samples: [
          { time_utc: "2024-01-01 00:00:00", balance: 100, drawdown: 0 },
          { time_utc: "2024-01-01 00:00:02", balance: 102, drawdown: -2 },
        ] } };
        renderRunChart(host, run, { reportedCalendar: true, currencyLabel: "divisa no declarada", clockLabel: "reloj original; huso horario desconocido", dateFormatter: (value) => value.slice(0, 10) });
        expect(fake.charts[0].series[0].data.map((point) => point.time)).toEqual([1, 2]);
        fake.charts[0].moveCrosshair(2);
        const output = host.querySelector("output");
        expect(output.dataset.sampleTime).toBe("2024-01-01 00:00:02");
        expect(output.textContent).toContain("2024-01-01");
        expect(output.textContent).toContain("102");
        expect(output.textContent).not.toContain("UTC");
      });
    }
  });
});

describe("page constraints measured in a real browser", () => {
  it("turns the library's injected attribution logo off and keeps its notice and link in plain markup", () => withFake((document, window, fake) => {
    // The logo injects a <style> element, which the page's style-src 'self' policy blocks.
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("IS"));
    expect(fake.charts[0].options.layout.attributionLogo).toBe(false);
    const notice = host.querySelector("p.chart-attribution");
    expect(notice.textContent).toContain("TradingView Lightweight Charts™ Copyright (c) 2026 TradingView, Inc.");
    const link = notice.querySelector("a");
    expect(link.getAttribute("href")).toBe("https://www.tradingview.com/");
    expect(link.rel).toBe("noopener noreferrer");
    expect(notice.getAttribute("style")).toBeNull();
    renderCombinedChart(host, sampleRun("IS"), sampleRun("OOS", 3));
    expect(fake.charts.at(-1).options.layout.attributionLogo).toBe(false);
    expect(host.querySelectorAll("p.chart-attribution")).toHaveLength(1);
    expect(host.querySelector("p.chart-attribution a").getAttribute("href")).toBe("https://www.tradingview.com/");
  }));

  it("tolerates a scale with no visible price range and only widens the axis, never the data", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("IS"));
    const [balance, drawdown] = fake.charts[0].series;
    const provider = balance.options.autoscaleInfoProvider;
    expect(provider(() => null)).toBeNull();
    const empty = { priceRange: null, margins: { above: 1, below: 1 } };
    expect(provider(() => empty)).toBe(empty);
    expect(provider(() => ({ priceRange: { minValue: 120, maxValue: 130 } })).priceRange).toEqual({ minValue: 100, maxValue: 130 });
    expect(drawdown.options.autoscaleInfoProvider(() => ({ priceRange: { minValue: -8, maxValue: -2 } })).priceRange).toEqual({ minValue: -8, maxValue: 0 });
    expect(balance.data.map((point) => point.value)).toEqual([100, 92]);
  }));

  it("re-fits on size changes only until the reader zooms or pans", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("IS"));
    const [chart] = fake.charts;
    const frame = frameOf(host);
    const initial = chart.fitCalls;
    chart.sizeHandlers.forEach((handler) => handler(700, 400));
    expect(chart.fitCalls).toBe(initial + 1);
    frame.dispatchEvent(new window.Event("wheel", { bubbles: true }));
    chart.sizeHandlers.forEach((handler) => handler(800, 400));
    expect(chart.fitCalls).toBe(initial + 1);
    host.querySelector("button.chart-reset").click();
    chart.sizeHandlers.forEach((handler) => handler(900, 400));
    expect(chart.fitCalls).toBe(initial + 3);
  }));
});

describe("axis legibility measured in a real browser", () => {
  it("reserves room for the longest date and time label so ticks are not truncated", () => withFake((document, window, fake) => {
    renderRunChart(document.getElementById("host"), sampleRun("IS"));
    const { timeScale } = fake.charts[0].options;
    expect(timeScale.tickMarkMaxCharacterLength).toBeGreaterThanOrEqual(timeScale.tickMarkFormatter(1).length);
    expect(timeScale.tickMarkMaxCharacterLength).toBeGreaterThanOrEqual("30/06/2025 23:59".length);
  }));

  it("labels ticks with the sample's own date and HH:MM for a UTC clock and for the reported calendar", () => withFake((document, window, fake) => {
    const run = (samples) => ({ label: "IS", capital: { initial: 100 }, balance: { available: true, samples } });
    const utc = document.getElementById("host");
    renderRunChart(utc, run([
      { time_utc: "2024-03-05T13:45:30Z", balance: 100, drawdown: 0 },
      { time_utc: "2024-03-05T23:59:59.900Z", balance: 101, drawdown: 0 },
    ]), { clockLabel: "UTC", reportedCalendar: false, dateFormatter: (value) => `d:${value.slice(0, 10)}` });
    const utcScale = fake.charts[0].options.timeScale;
    expect(utcScale.tickMarkFormatter(1)).toBe("d:2024-03-05 13:45");
    expect(utcScale.tickMarkFormatter(2)).toBe("d:2024-03-05 23:59");
    expect(utcScale.tickMarkFormatter(99)).toBe("");
    const reported = document.createElement("div"); document.body.append(reported);
    renderRunChart(reported, run([
      { time_utc: "2026-08-03 23:58:59", balance: 100, drawdown: 0 },
      { time_utc: "2026-08-04 00:05:00", balance: 101, drawdown: 0 },
    ]), { clockLabel: "reloj original; huso horario desconocido", reportedCalendar: true });
    const reportedScale = fake.charts[1].options.timeScale;
    expect(reportedScale.tickMarkFormatter(1)).toBe("03/08/2026 23:58");
    expect(reportedScale.tickMarkFormatter(2)).toBe("04/08/2026 00:05");
    expect(reportedScale.tickMarkFormatter(1)).not.toContain("reloj");
  }));

  it("keeps zero near the top edge of the drawdown pane instead of under the default margin", () => withFake((document, window, fake) => {
    renderRunChart(document.getElementById("host"), sampleRun("IS"));
    const call = fake.charts[0].priceScaleCalls.find((entry) => entry.paneIndex === 1);
    expect(call.id).toBe("right");
    expect(call.options.scaleMargins.top).toBeLessThanOrEqual(0.05);
    expect(fake.charts[0].priceScaleCalls.some((entry) => entry.paneIndex === 0 && entry.options.scaleMargins)).toBe(false);
  }));

  it("labels the capital once when both phases share it, and keeps each label when they differ", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    renderCombinedChart(host, sampleRun("IS"), sampleRun("OOS", 3));
    let [isBalance, oosBalance] = fake.charts[0].series;
    expect(isBalance.priceLines[0].options).toMatchObject({ title: "Capital inicial", axisLabelVisible: true });
    expect(oosBalance.priceLines[0].options).toMatchObject({ price: 100, title: "", axisLabelVisible: false });
    const different = sampleRun("OOS", 3); different.capital.initial = 200;
    renderCombinedChart(host, sampleRun("IS"), different);
    [isBalance, oosBalance] = fake.charts.at(-1).series;
    expect(oosBalance.priceLines[0].options).toMatchObject({ price: 200, title: "Capital inicial", axisLabelVisible: true });
  }));
});

describe("combined chart composition", () => {
  const combined = (host, oosCapital = 100) => {
    const oos = sampleRun("OOS", 3); oos.capital.initial = oosCapital;
    return renderCombinedChart(host, sampleRun("IS"), oos);
  };

  it("puts IS and OOS on one chart as separate series in a fixed order", () => withFake((document, window, fake) => {
    combined(document.getElementById("host"), 200);
    expect(fake.charts).toHaveLength(1);
    const [chart] = fake.charts;
    expect(chart.series.map((series) => series.paneIndex)).toEqual([0, 0, 1, 1]);
    const [isBalance, oosBalance, isDrawdown, oosDrawdown] = chart.series;
    expect(isBalance.options.lineColor).toBe(FAKE_TOKENS.dark["--balance"]);
    expect(isBalance.options.lineStyle).toBe(fake.LineStyle.Solid);
    expect(oosBalance.options.lineColor).toBe(FAKE_TOKENS.dark["--comparison"]);
    expect(oosBalance.options.lineStyle).toBe(fake.LineStyle.Dashed);
    expect(isDrawdown.options.lineStyle).toBe(fake.LineStyle.Solid);
    expect(oosDrawdown.options.lineStyle).toBe(fake.LineStyle.Dashed);
    expect(isBalance.priceLines[0].options.price).toBe(100);
    expect(oosBalance.priceLines[0].options.price).toBe(200);
    expect(isBalance.data.map((point) => point.time)).toEqual([1, 2]);
    expect(oosBalance.data.map((point) => point.time)).toEqual([3, 4]);
  }));

  it("labels the OOS start with a marker on its first sample and a vertical reference primitive", () => withFake((document, window, fake) => {
    combined(document.getElementById("host"));
    const [isBalance, oosBalance] = fake.charts[0].series;
    expect(isBalance.markers).toBeNull();
    expect(oosBalance.markers).toEqual([expect.objectContaining({ time: 3, text: "Inicio OOS", color: FAKE_TOKENS.dark["--heading"] })]);
    expect(oosBalance.primitives).toHaveLength(1);
    expect(oosBalance.primitives[0].paneViews()).toHaveLength(1);
    expect(document.getElementById("host").querySelector(".chart-pane-title").textContent).toContain("barra vertical: inicio OOS");
  }));

  it("gives overlapping IS and OOS windows distinct ordinals, IS first on equal timestamps", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    const left = sampleRun("IS");
    const right = sampleRun("OOS");
    right.balance.samples[0].balance = 500;
    renderCombinedChart(host, left, right);
    const [chart] = fake.charts;
    const [isBalance, oosBalance] = chart.series;
    // Ordering: timestamp, then IS before OOS, then the sample's own order.
    expect(isBalance.data.map((point) => point.time)).toEqual([1, 3]);
    expect(oosBalance.data).toEqual([{ time: 2, value: 500 }, { time: 4, value: 92 }]);
    const output = host.querySelector("output");
    chart.moveCrosshair(1);
    expect(output.textContent).toContain("IS");
    chart.moveCrosshair(2);
    expect(output.textContent).toContain("OOS");
    expect(output.textContent).toContain("500");
    chart.click(3);
    expect(output.textContent).toContain("IS");
    expect(output.dataset.sampleTime).toBe("2024-01-02T00:00:00Z");
    key(window, frameOf(host), "End");
    expect(output.hidden).toBe(false);
    expect(output.textContent).toContain("OOS");
  }));

  it("places consecutive ordinals across a long IS to OOS gap, with real dates on both sides and the marker on the first OOS sample", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    const isRun = { label: "IS", capital: { initial: 100 }, balance: { available: true, samples: [
      { time_utc: "2020-01-01T00:00:00Z", balance: 100, drawdown: 0 },
      { time_utc: "2020-01-02T00:00:00Z", balance: 105, drawdown: 0 },
    ] } };
    const oosRun = { label: "OOS", capital: { initial: 100 }, balance: { available: true, samples: [
      { time_utc: "2025-06-30T00:00:00Z", balance: 90, drawdown: -10 },
      { time_utc: "2025-07-01T00:00:00Z", balance: 95, drawdown: -5 },
    ] } };
    renderCombinedChart(host, isRun, oosRun);
    const [chart] = fake.charts;
    const [isBalance, oosBalance, isDrawdown, oosDrawdown] = chart.series;
    expect(isBalance.data.map((point) => point.time)).toEqual([1, 2]);
    expect(oosBalance.data.map((point) => point.time)).toEqual([3, 4]);
    expect(isDrawdown.data.map((point) => point.time)).toEqual([1, 2]);
    expect(oosDrawdown.data.map((point) => point.time)).toEqual([3, 4]);
    const { localization, timeScale } = chart.options;
    expect([2, 3].map((value) => timeScale.tickMarkFormatter(value))).toEqual(["02/01/2020 00:00", "30/06/2025 00:00"]);
    expect(localization.timeFormatter(2)).toContain("2020-01-02T00:00:00Z");
    expect(localization.timeFormatter(3)).toContain("2025-06-30T00:00:00Z");
    expect(oosBalance.markers).toEqual([expect.objectContaining({ time: 3, text: "Inicio OOS" })]);
    expect(oosBalance.primitives[0].position).toBe(3);
    expect(host.querySelector(".chart-axis-note").textContent).toBe("Eje horizontal: una posición por muestra registrada: la apertura y cada operación cerrada; no es proporcional al tiempo calendario.");
    chart.moveCrosshair(3);
    expect(host.querySelector("output").dataset.sampleTime).toBe("2025-06-30T00:00:00Z");
  }));

  it("keeps inspection within each source window", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    combined(host);
    const output = host.querySelector("output");
    key(window, frameOf(host), "End");
    expect(output.textContent).toContain("OOS");
    expect(output.dataset.sampleTime).toBe("2024-01-05T00:00:00Z");
    fake.charts[0].moveCrosshair(9); // A position that owns no sample.
    expect(output.hidden).toBe(true);
  }));
});

describe("inspection and accessibility", () => {
  it("drives the aria-live readout from crosshair moves and hides it when the crosshair leaves", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("IS"), { currencyLabel: "divisa no declarada" });
    const output = host.querySelector("output");
    expect(output.hidden).toBe(true);
    expect(output.getAttribute("aria-live")).toBe("polite");
    fake.charts[0].moveCrosshair(2);
    expect(output.hidden).toBe(false);
    expect(output.dataset.sampleTime).toBe("2024-01-02T00:00:00Z");
    expect(output.textContent).toBe("IS · 02/01/2024 · 2024-01-02T00:00:00Z reloj no documentado · Balance realizado: 92 divisa no declarada · Drawdown monetario: -8 divisa no declarada");
    const tip = host.querySelector(".chart-floating-tip");
    expect(tip.hidden).toBe(false);
    expect(tip.getAttribute("aria-hidden")).toBe("true");
    expect(tip.textContent).toContain("02/01/2024");
    expect(tip.textContent).toContain("92");
    expect(tip.textContent).toContain("-8");
    expect(tip.textContent).toContain("IS");
    fake.charts[0].moveCrosshair(undefined);
    expect(output.hidden).toBe(true);
    expect(tip.hidden).toBe(true);
  }));

  it("moves the crosshair with the keyboard and updates the readout for Home, End, arrows and Escape", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("IS"), { currencyLabel: "divisa no declarada" });
    const [chart] = fake.charts;
    const frame = frameOf(host);
    const output = host.querySelector("output");
    key(window, frame, "Home");
    expect(output.textContent).toContain("Drawdown monetario: 0 divisa no declarada");
    expect(chart.crosshairCalls.at(-1)).toMatchObject({ price: 100, time: 1, series: chart.series[0] });
    key(window, frame, "End");
    expect(output.dataset.sampleTime).toBe("2024-01-02T00:00:00Z");
    expect(output.textContent).toContain("Drawdown monetario: -8 divisa no declarada");
    expect(chart.crosshairCalls.at(-1)).toMatchObject({ price: 92, time: 2 });
    key(window, frame, "ArrowLeft");
    expect(output.dataset.sampleTime).toBe("2024-01-01T00:00:00Z");
    key(window, frame, "ArrowRight");
    expect(output.dataset.sampleTime).toBe("2024-01-02T00:00:00Z");
    key(window, frame, "Escape");
    expect(output.hidden).toBe(true);
    expect(chart.clearedCrosshair).toBe(1);
  }));

  it("gives the canvas a focusable image role named by phase, currency, clock and sample count", () => withFake((document) => {
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("OOS final M4"), { phase: "oos", currencyLabel: "GBP", clockLabel: "UTC" });
    const frame = frameOf(host);
    expect(frame.getAttribute("role")).toBe("img");
    expect(frame.getAttribute("tabindex")).toBe("0");
    const label = frame.getAttribute("aria-label");
    expect(label).toContain("OOS final M4");
    expect(label).toContain("GBP");
    expect(label).toContain("UTC");
    expect(label).toContain("línea fina continua: capital inicial");
    expect(label).toContain("2 muestras");
    expect(label).toMatch(/balance realizado/);
  }));

  it("counts only drawn samples in the label and declares the excluded ones in label and summary", () => withFake((document) => {
    const host = document.getElementById("host");
    const run = sampleRun("IS");
    run.balance.samples.splice(1, 0, { time_utc: "garbage", balance: 50, drawdown: -50 });
    expect(run.balance.samples).toHaveLength(3);
    renderRunChart(host, run);
    const declaration = "1 muestra persistida sin fecha legible excluida del dibujo y del resumen";
    const legacyPlural = "1 muestras persistidas sin fecha legible excluidas del dibujo y del resumen";
    const label = frameOf(host).getAttribute("aria-label");
    expect(label).not.toContain(legacyPlural);
    expect(label).toContain("2 muestras");
    expect(label).not.toContain("3 muestras");
    expect(label).toContain(declaration);
    const summary = host.querySelector(".chart-data-summary").textContent;
    expect(summary).toContain(declaration);
    expect(summary).not.toContain("-50");
    expect(summary).toContain("-8");
    // Nothing excluded: no declaration.
    renderRunChart(host, sampleRun("IS"));
    expect(frameOf(host).getAttribute("aria-label")).not.toContain("sin fecha legible");
    expect(host.querySelector(".chart-data-summary").textContent).not.toContain("sin fecha legible");
  }));

  it("shows the excluded-sample declaration in the visible axis note only when samples are excluded", () => withFake((document) => {
    const host = document.getElementById("host");
    const run = sampleRun("IS");
    run.balance.samples.splice(1, 0, { time_utc: "garbage", balance: 50, drawdown: -50 });
    renderRunChart(host, run);
    const axis = "Eje horizontal: una posición por muestra registrada: la apertura y cada operación cerrada; no es proporcional al tiempo calendario.";
    expect(host.querySelector(".chart-axis-note").textContent).toBe(`${axis} 1 muestra persistida sin fecha legible excluida del dibujo y del resumen.`);
    expect(host.querySelectorAll(".chart-axis-note")).toHaveLength(1);
    run.balance.samples.push({ time_utc: "bad", balance: 40, drawdown: -60 });
    renderRunChart(host, run);
    expect(host.querySelector(".chart-axis-note").textContent).toContain("2 muestras persistidas sin fecha legible excluidas del dibujo y del resumen");
    renderRunChart(host, sampleRun("IS"));
    expect(host.querySelector(".chart-axis-note").textContent).toBe(axis);
    expect(host.querySelector(".chart-axis-note").textContent).not.toContain("sin fecha legible");
  }));

  it("keeps the plural declaration when two or more samples are excluded", () => withFake((document) => {
    const host = document.getElementById("host");
    const run = sampleRun("IS");
    run.balance.samples.splice(1, 0, { time_utc: "garbage", balance: 50, drawdown: -50 }, { time_utc: "bad", balance: 40, drawdown: -60 });
    renderRunChart(host, run);
    const declaration = "2 muestras persistidas sin fecha legible excluidas del dibujo y del resumen";
    expect(frameOf(host).getAttribute("aria-label")).toContain(declaration);
    const summary = host.querySelector(".chart-data-summary").textContent;
    expect(summary).toContain(declaration);
    expect(summary).not.toMatch(/-50|-60/);
  }));

  it("exposes a visually hidden summary of the first and last sample, final balance and deepest drawdown", () => withFake((document) => {
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("IS"), { currencyLabel: "divisa no declarada" });
    const summary = host.querySelector(".chart-data-summary");
    expect(summary.classList.contains("visually-hidden")).toBe(true);
    expect(summary.textContent).toContain("01/01/2024");
    expect(summary.textContent).toContain("02/01/2024");
    expect(summary.textContent).toContain("92 divisa no declarada");
    expect(summary.textContent).toContain("-8 divisa no declarada");
  }));
});

describe("theme and lifecycle", () => {
  it("re-applies colors when html[data-theme] changes without setting data again", () => withFakeAsync(async (document, window, fake) => {
    const host = document.getElementById("host");
    document.body.append(host);
    combinedWithMarker(host);
    const [chart] = fake.charts;
    const writes = chart.series.map((series) => series.setDataCalls);
    applyFakeTokens(document, "light");
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(chart.optionCalls.at(-1).layout.textColor).toBe(FAKE_TOKENS.light["--text"]);
    expect(chart.series[0].optionCalls.at(-1).lineColor).toBe(FAKE_TOKENS.light["--balance"]);
    expect(chart.series[1].optionCalls.at(-1).lineColor).toBe(FAKE_TOKENS.light["--comparison"]);
    expect(chart.series[0].priceLines[0].optionCalls.at(-1).color).toBe(FAKE_TOKENS.light["--axis"]);
    expect(fake.markers[0].setCalls.at(-1)[0]).toMatchObject({ text: "Inicio OOS", color: FAKE_TOKENS.light["--heading"] });
    expect(chart.series.map((series) => series.setDataCalls)).toEqual(writes);
  }));

  it("disposes the previous chart when the same host renders again, and stops observing a detached host", () => withFakeAsync(async (document, window, fake) => {
    const host = document.getElementById("host");
    renderRunChart(host, sampleRun("IS"));
    renderRunChart(host, sampleRun("IS"));
    expect(fake.charts.map((chart) => chart.removed)).toEqual([true, false]);
    host.remove();
    applyFakeTokens(document, "light");
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(fake.charts[1].removed).toBe(true);
  }));

  it("disposeCharts releases every live chart under a root and disconnects their theme observers", () => withFakeAsync(async (document, window, fake) => {
    const root = document.createElement("section");
    document.body.append(root);
    const first = document.createElement("div");
    const second = document.createElement("div");
    root.append(first, second);
    renderRunChart(first, sampleRun("IS"));
    renderCombinedChart(second, sampleRun("IS"), sampleRun("OOS", 3));
    expect(fake.charts.map((chart) => chart.removed)).toEqual([false, false]);
    disposeCharts(root);
    expect(fake.charts.map((chart) => chart.removed)).toEqual([true, true]);
    expect(first._chartDispose).toBeNull();
    expect(second._chartDispose).toBeNull();
    const calls = fake.charts.map((chart) => chart.optionCalls.length);
    applyFakeTokens(document, "light");
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(fake.charts.map((chart) => chart.optionCalls.length)).toEqual(calls);
    expect(() => disposeCharts(root)).not.toThrow();
    expect(() => disposeCharts(null)).not.toThrow();
  }));

  it("declares unreadable-date samples excluded from a combined chart, keeps the inputs intact and stops observing after disposal", () => withFakeAsync(async (document, window, fake) => {
    const run = (label, samples) => ({ label, capital: { initial: 100 }, balance: { available: true, samples } });
    const sample = (time_utc, balance, drawdown) => ({ time_utc, balance, drawdown });
    const isRun = run("IS", [sample("2024-01-01T00:00:00Z", 100, 0), sample("bad", 50, -50)]);
    const oosRun = run("OOS", [sample("bad", 40, -60), sample("2025-01-01T00:00:00Z", 90, -10)]);
    const before = JSON.stringify([isRun, oosRun]);
    const host = document.getElementById("host");
    renderCombinedChart(host, isRun, oosRun);
    const note = "2 muestras persistidas sin fecha legible excluidas del dibujo y del resumen";
    expect(frameOf(host).getAttribute("aria-label")).toContain(`; 2 muestras; ${note}`);
    const summary = host.querySelector(".chart-data-summary").textContent;
    expect(summary).toContain(note);
    expect(summary).not.toMatch(/-50|-60/);
    expect(fake.charts[0].series.flatMap((series) => series.data).every((point) => point.time === 1 || point.time === 2)).toBe(true);
    expect(JSON.stringify([isRun, oosRun])).toBe(before);
    disposeCharts(document.querySelector("main"));
    expect(fake.charts[0].removed).toBe(true);
    const calls = fake.charts[0].optionCalls.length;
    applyFakeTokens(document, "light");
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(fake.charts[0].optionCalls.length).toBe(calls);
  }));

  function combinedWithMarker(host) {
    const oos = sampleRun("OOS", 3);
    renderCombinedChart(host, sampleRun("IS"), oos);
  }
});

describe("without a usable factory", () => {
  const unavailableRun = { balance: { available: false, samples: [], unavailable_reason: "samples unavailable" } };

  for (const [name, setup] of [
    ["never configured", () => configureCharts(null)],
    ["configured but the canvas cannot be created", (fake) => configureCharts(fake.api)],
  ]) {
    it(`renders the readout and summary from data without throwing (${name})`, () => withDom((document, window) => {
      applyFakeTokens(document, "dark");
      setup(createFakeCharts({ failOnCreate: true }));
      const host = document.getElementById("host");
      expect(() => renderRunChart(host, sampleRun("IS"), { currencyLabel: "divisa no declarada" })).not.toThrow();
      expect(host.querySelector(".chart-fallback").textContent).toContain("Gráfico interactivo no disponible");
      key(window, frameOf(host), "End");
      expect(host.querySelector("output").textContent).toContain("Balance realizado: 92 divisa no declarada");
      expect(host.querySelector(".chart-data-summary").textContent).toContain("92 divisa no declarada");
      expect(() => renderCombinedChart(host, sampleRun("IS"), sampleRun("OOS", 3))).not.toThrow();
      expect(host.querySelector("output")).not.toBeNull();
    }));
  }

  it("keeps the existing unavailable messages whether or not a factory exists", () => withFake((document) => {
    for (const configured of [true, false]) {
      if (!configured) configureCharts(null);
      const host = document.getElementById("host");
      expect(() => renderRunChart(null, unavailableRun)).not.toThrow();
      expect(() => renderCombinedChart(null, unavailableRun, unavailableRun)).not.toThrow();
      expect(renderRunChart(host, unavailableRun)).toBeNull();
      expect(host.textContent).toContain("No hay muestras de balance vinculadas");
      expect(renderCombinedChart(host, sampleRun("IS"), unavailableRun)).toBeNull();
      expect(host.textContent).toBe("La comparación requiere ambas series persistidas; no se fabrica una curva combinada.");
    }
  }));
});

describe("module contract", () => {
  const source = readFileSync(`${process.cwd()}/report/final-results/charts.mjs`, "utf8");
  it("does not import the vendored library and never hardcodes a color literal", () => {
    expect(source).not.toMatch(/vendor-lightweight-charts|from\s+["']lightweight-charts/);
    expect(source).not.toMatch(/#[\da-f]{3,8}\b/i);
    expect(source).not.toMatch(/\.style\.cssText|setAttribute\(["']style["']|style=/);
  });
});

describe("mini chart resize lifecycle", () => {
  function withResizeObserver(run) {
    const previous = globalThis.ResizeObserver;
    const observers = [];
    globalThis.ResizeObserver = class {
      constructor(callback) { this.callback = callback; this.active = false; observers.push(this); }
      observe() { this.active = true; }
      disconnect() { this.active = false; }
      trigger() { if (this.active) this.callback(); }
    };
    try { return withDom((document) => run(document, observers)); }
    finally { globalThis.ResizeObserver = previous; }
  }

  it.each(["no samples", "no readable dates", "no readable balances"])("keeps the unavailable notice after resize with %s", (kind) => withResizeObserver((document, observers) => {
    const host = document.getElementById("host");
    let width = 700;
    Object.defineProperty(host, "clientWidth", { get: () => width });
    renderMiniChart(host, sampleRun("IS"));
    const [observer] = observers;
    const run = sampleRun("IS");
    if (kind === "no samples") run.balance.samples = [];
    else if (kind === "no readable dates") run.balance.samples.forEach((sample) => { sample.time_utc = "garbage"; });
    else run.balance.samples.forEach((sample) => { sample.balance = null; });
    expect(renderMiniChart(host, run)).toBeNull();
    const notice = host.querySelector(".unavailable");
    const expectedNotice = kind === "no samples" ? "No hay muestras de balance vinculadas para este gráfico."
      : kind === "no readable dates" ? "2 muestras persistidas sin fecha legible excluidas del dibujo."
        : "2 muestras persistidas sin balance legible excluidas del dibujo.";
    expect(notice.textContent).toBe(expectedNotice);
    width = 320;
    observer.trigger();
    expect(host.querySelector(".unavailable") === notice, "resize must preserve the unavailable notice").toBe(true);
    expect(host.querySelector("svg")).toBeNull();
    expect(observers).toHaveLength(1);
    expect(observer.active).toBe(false);
    expect(host._chartObserver).toBeNull();
  }));

  it("still redraws a valid mini chart when its host changes width", () => withResizeObserver((document, observers) => {
    const host = document.getElementById("host");
    let width = 700;
    Object.defineProperty(host, "clientWidth", { get: () => width });
    renderMiniChart(host, sampleRun("IS"));
    const [observer] = observers;
    expect(host.querySelector("svg").getAttribute("viewBox")).toBe("0 0 700 112");
    width = 320;
    observer.trigger();
    expect(host.querySelector("svg").getAttribute("viewBox")).toBe("0 0 320 112");
    expect(host.querySelectorAll("svg")).toHaveLength(1);
    expect(observer.active).toBe(false);
    expect(observers).toHaveLength(2);
    expect(host._chartObserver).toBe(observers[1]);
  }));
});

describe("mini chart unavailable exclusions", () => {
  it.each([
    [[], "No hay muestras de balance vinculadas para este gráfico."],
    [[{ time_utc: "garbage", balance: 100 }], "1 muestra persistida sin fecha legible excluida del dibujo."],
    [[{ time_utc: "2024-01-01T00:00:00Z", balance: null }], "1 muestra persistida sin balance legible excluida del dibujo."],
    [[{ time_utc: "garbage", balance: 100 }, { time_utc: "2024-01-01T00:00:00Z", balance: null }], "1 muestra persistida sin fecha legible excluida del dibujo; 1 muestra persistida sin balance legible excluida del dibujo."],
  ])("distinguishes zero samples from excluded persisted samples: %j", (samples, expected) => withDom((document) => {
    const host = document.getElementById("host");
    const run = sampleRun("IS");
    run.balance.samples = samples;
    const before = structuredClone(run);
    expect(renderMiniChart(host, run)).toBeNull();
    expect(host.querySelector(".unavailable").textContent).toBe(expected);
    expect(host.querySelectorAll(".unavailable")).toHaveLength(1);
    expect(host.querySelector("svg, output")).toBeNull();
    expect(run).toEqual(before);
  }));
});

describe("mini chart unreadable balances", () => {
  const invalidBalances = [null, "92", Number.NaN, undefined];
  it.each(invalidBalances.flatMap((balance) => [0, 1, 2].map((index) => [balance, index])))("excludes balance %s at position %i from drawing and inspection", (balance, index) => withDom((document, window) => {
    const host = document.getElementById("host");
    const run = sampleRun("IS");
    run.balance.samples.splice(index, 0, { time_utc: "2024-01-01T12:00:00Z", balance, drawdown: -999 });
    const before = structuredClone(run);
    renderMiniChart(host, run);
    const chart = host.querySelector("svg.mini-chart");
    const assertFiniteAttributes = () => {
      for (const node of [chart, ...chart.querySelectorAll("*")]) {
        for (const attribute of node.attributes) expect(attribute.value, `${node.tagName}.${attribute.name}`).not.toMatch(/NaN|Infinity/);
      }
    };
    assertFiniteAttributes();
    expect(chart.querySelector(".balance-path").getAttribute("d")).toBe("M12.00 19.00 L682.00 80.00");
    expect(chart.querySelector(".capital-baseline").getAttribute("x1")).toBe("12");
    expect(chart.querySelector(".capital-baseline").getAttribute("x2")).toBe("682");
    const declaration = "1 muestra persistida sin balance legible excluida del dibujo";
    expect(chart.getAttribute("aria-label")).toContain(`; ${declaration}`);
    expect(host.querySelector(".chart-axis-note").textContent).toBe(`${declaration}.`);
    const output = host.querySelector("output");
    for (const [name, time, value] of [
      ["Home", "2024-01-01T00:00:00Z", "100"],
      ["ArrowRight", "2024-01-02T00:00:00Z", "92"],
      ["End", "2024-01-02T00:00:00Z", "92"],
      ["ArrowLeft", "2024-01-01T00:00:00Z", "100"],
    ]) {
      key(window, chart, name);
      expect(output.dataset.sampleTime).toBe(time);
      expect(output.textContent).toContain(`Balance realizado: ${value} `);
      assertFiniteAttributes();
    }
    expect(run).toEqual(before);
  }));

  it("declares plural unreadable balances separately from unreadable dates", () => withDom((document) => {
    const host = document.getElementById("host");
    const run = sampleRun("IS");
    run.balance.samples.push(
      { time_utc: "2024-01-03T00:00:00Z", balance: null },
      { time_utc: "2024-01-04T00:00:00Z", balance: "bad" },
      { time_utc: "garbage", balance: 50 },
    );
    renderMiniChart(host, run);
    const dateNote = "1 muestra persistida sin fecha legible excluida del dibujo";
    const balanceNote = "2 muestras persistidas sin balance legible excluidas del dibujo";
    expect(host.querySelector(".chart-axis-note").textContent).toBe(`${dateNote}; ${balanceNote}.`);
    expect(host.querySelector("svg").getAttribute("aria-label")).toContain(`; ${dateNote}; ${balanceNote}`);
    renderMiniChart(host, sampleRun("IS"));
    expect(host.querySelector(".chart-axis-note")).toBeNull();
    expect(host.querySelector("svg").getAttribute("aria-label")).not.toContain("sin balance legible");
  }));
});

describe("mini chart unreadable dates", () => {
  it.each([0, 1, 2])("excludes a garbage sample at position %i from drawing and inspection", (index) => withDom((document, window) => {
    const host = document.getElementById("host");
    for (const reportedCalendar of [true, false]) {
      const run = sampleRun("IS");
      run.balance.samples.splice(index, 0, { time_utc: "garbage", balance: -999, drawdown: -1099 });
      const before = JSON.stringify(run);
      renderMiniChart(host, run, { reportedCalendar });
      const chart = host.querySelector("svg.mini-chart");
      const assertFiniteAttributes = () => {
        for (const node of [chart, ...chart.querySelectorAll("*")]) {
          for (const attribute of node.attributes) expect(attribute.value, `${node.tagName}.${attribute.name}`).not.toContain("NaN");
        }
      };
      assertFiniteAttributes();
      expect(chart.querySelector(".balance-path").getAttribute("d")).toBe("M12.00 19.00 L682.00 80.00");
      expect(chart.querySelector(".capital-baseline").getAttribute("x1")).toBe("12");
      expect(chart.querySelector(".capital-baseline").getAttribute("x2")).toBe("682");
      const output = host.querySelector("output");
      for (const [name, time, balance] of [
        ["Home", "2024-01-01T00:00:00Z", "100"],
        ["ArrowRight", "2024-01-02T00:00:00Z", "92"],
        ["End", "2024-01-02T00:00:00Z", "92"],
        ["ArrowLeft", "2024-01-01T00:00:00Z", "100"],
      ]) {
        key(window, chart, name);
        expect(output.dataset.sampleTime).toBe(time);
        expect(output.textContent).toContain(`Balance realizado: ${balance} `);
        assertFiniteAttributes();
      }
      expect(JSON.stringify(run)).toBe(before);
    }
  }));

  it("renders unavailable without throwing when every sample date is unreadable", () => withDom((document) => {
    const host = document.getElementById("host");
    const run = sampleRun("IS");
    run.balance.samples.forEach((sample) => { sample.time_utc = "garbage"; });
    for (const reportedCalendar of [true, false]) {
      renderMiniChart(host, sampleRun("IS"));
      let result;
      expect(() => { result = renderMiniChart(host, run, { reportedCalendar }); }).not.toThrow();
      expect(result).toBeNull();
      expect(host.querySelector("p.unavailable").textContent).toBe("2 muestras persistidas sin fecha legible excluidas del dibujo.");
      expect(host.querySelector("svg, output")).toBeNull();
    }
  }));

  it.each([
    [1, "1 muestra persistida sin fecha legible excluida del dibujo"],
    [2, "2 muestras persistidas sin fecha legible excluidas del dibujo"],
  ])("declares %i excluded samples in the mini chart label and visible note", (count, declaration) => withDom((document) => {
    const host = document.getElementById("host");
    const run = sampleRun("IS");
    run.balance.samples.push(...Array.from({ length: count }, () => ({ time_utc: "garbage", balance: 50, drawdown: -50 })));
    renderMiniChart(host, run);
    expect(host.querySelector("svg").getAttribute("aria-label")).toContain(`; ${declaration}`);
    expect(host.querySelector("svg").getAttribute("aria-label")).not.toContain("resumen");
    const note = host.querySelector("p.chart-axis-note");
    expect(note.textContent).toBe(`${declaration}.`);
    expect(note.textContent).not.toContain("resumen");
    expect(note.hidden).toBe(false);
    expect(note.classList.contains("visually-hidden")).toBe(false);
    expect(note.getAttribute("style")).toBeNull();
    renderMiniChart(host, sampleRun("IS"));
    expect(host.querySelector("svg").getAttribute("aria-label")).not.toContain("sin fecha legible");
    expect(host.querySelector(".chart-axis-note")).toBeNull();
  }));
});

// Mini charts stay SVG: these cases are unchanged by the library move.
it("anchors the compact preview tooltip within its plot rather than below the catalogue card", () => withDom((document, window) => {
  const host = document.getElementById("host");
  renderMiniChart(host, sampleRun("IS"));
  const chart = host.querySelector(".mini-chart");
  chart.dispatchEvent(new window.KeyboardEvent("keydown", { key: "End", bubbles: true }));
  const output = host.querySelector("output");
  expect(output.hidden).toBe(false);
  expect(output.style.position).toBe(""); // CSS owns absolute positioning for previews.
  expect(output.style.top).toBe("8px");
  expect(host.querySelectorAll(".drawdown-chart, .chart-readout")).toHaveLength(0);
}));

it("keeps the mini chart minimum height rule", () => {
  const css = readFileSync(`${process.cwd()}/report/final-results/page.css`, "utf8");
  expect(css).toMatch(/\.mini-chart\s*\{[^}]*min-height:\s*58px/);
});

it("renders a series longer than the engine's argument limit without a RangeError", () => withDom((document) => {
  const host = document.getElementById("host");
  const start = Date.UTC(2020, 0, 1);
  const samples = Array.from({ length: 300_000 }, (_, index) => ({ time_utc: new Date(start + index * 60_000).toISOString(), balance: 100 + (index % 7), drawdown: -(index % 5) }));
  expect(() => renderMiniChart(host, { label: "IS", capital: { initial: 100 }, balance: { available: true, samples } })).not.toThrow();
  expect(host.querySelector("svg.result-chart")).not.toBeNull();
}), 60_000);
