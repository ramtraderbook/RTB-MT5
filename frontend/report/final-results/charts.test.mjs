import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { JSDOM } from "jsdom";
import { readFileSync } from "node:fs";
import { configureCharts, renderCombinedChart, renderMiniChart, renderRunChart } from "./charts.mjs";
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

const sec = (iso) => Date.parse(iso) / 1000;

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
    expect(balance.data).toEqual([{ time: sec("2024-01-01T00:00:00Z"), value: 100 }, { time: sec("2024-01-02T00:00:00Z"), value: 92 }]);
    expect(drawdown.data).toEqual([{ time: sec("2024-01-01T00:00:00Z"), value: 0 }, { time: sec("2024-01-02T00:00:00Z"), value: -8 }]);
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
    expect(localization.timeFormatter(sec("2024-01-02T00:00:00Z"))).toBe("02/01/2024");
    expect(timeScale.tickMarkFormatter(sec("2024-01-02T00:00:00Z"))).toBe("02/01/2024");
  }));

  it("keeps the last sample of a repeated second on the canvas while keyboard navigation still visits both", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    const run = sampleRun("IS");
    run.balance.samples.splice(1, 0, { time_utc: "2024-01-01T00:00:00Z", balance: 97, drawdown: -3 });
    renderRunChart(host, run);
    expect(fake.charts[0].series[0].data.map((point) => point.value)).toEqual([97, 92]);
    const frame = frameOf(host);
    key(window, frame, "Home");
    expect(host.querySelector("output").textContent).toContain("Balance realizado: 100 ");
    key(window, frame, "ArrowRight");
    expect(host.querySelector("output").textContent).toContain("Balance realizado: 97 ");
  }));

  it("emits whitespace, not zeros, for a sample without a measured value", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    const run = sampleRun("IS");
    run.balance.samples[1].drawdown = null;
    renderRunChart(host, run);
    expect(fake.charts[0].series[1].data[1]).toEqual({ time: sec("2024-01-02T00:00:00Z") });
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
        expect(fake.charts[0].series[0].data.map((point) => point.time)).toEqual([Date.UTC(2024, 0, 1) / 1000, Date.UTC(2024, 0, 1) / 1000 + 2]);
        fake.charts[0].moveCrosshair(Date.UTC(2024, 0, 1) / 1000 + 2);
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
  it("reserves room for the longest date label so ticks do not overlap", () => withFake((document, window, fake) => {
    renderRunChart(document.getElementById("host"), sampleRun("IS"));
    expect(fake.charts[0].options.timeScale.tickMarkMaxCharacterLength).toBeGreaterThanOrEqual(11);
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
    expect(oosBalance.data[0].time).toBe(sec("2024-01-04T00:00:00Z"));
  }));

  it("labels the OOS start with a marker on its first sample and a vertical reference primitive", () => withFake((document, window, fake) => {
    combined(document.getElementById("host"));
    const [isBalance, oosBalance] = fake.charts[0].series;
    expect(isBalance.markers).toBeNull();
    expect(oosBalance.markers).toEqual([expect.objectContaining({ time: sec("2024-01-04T00:00:00Z"), text: "Inicio OOS", color: FAKE_TOKENS.dark["--heading"] })]);
    expect(oosBalance.primitives).toHaveLength(1);
    expect(oosBalance.primitives[0].paneViews()).toHaveLength(1);
    expect(document.getElementById("host").querySelector(".chart-pane-title").textContent).toContain("barra vertical: inicio OOS");
  }));

  it("selects the segment that owns the crosshair time, then cycles coincident samples by click", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    const left = sampleRun("IS");
    const right = sampleRun("OOS");
    right.balance.samples[0].balance = 500;
    renderCombinedChart(host, left, right);
    const [chart] = fake.charts;
    const output = host.querySelector("output");
    chart.moveCrosshair(sec("2024-01-01T00:00:00Z"));
    expect(output.textContent).toContain("IS");
    chart.click(sec("2024-01-01T00:00:00Z"));
    expect(output.textContent).toContain("OOS");
    expect(output.textContent).toContain("500");
    chart.moveCrosshair(sec("2024-01-01T00:00:00Z"));
    expect(output.textContent).toContain("500"); // The echo of a click keeps the cycled phase.
    chart.click(sec("2024-01-01T00:00:00Z"));
    expect(output.textContent).toContain("IS");
    key(window, frameOf(host), "End");
    expect(output.hidden).toBe(false);
  }));

  it("keeps inspection within each source window", () => withFake((document, window, fake) => {
    const host = document.getElementById("host");
    combined(host);
    const output = host.querySelector("output");
    key(window, frameOf(host), "End");
    expect(output.textContent).toContain("OOS");
    expect(output.dataset.sampleTime).toBe("2024-01-05T00:00:00Z");
    fake.charts[0].moveCrosshair(sec("2024-01-03T00:00:00Z")); // The gap between IS and OOS owns no sample.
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
    fake.charts[0].moveCrosshair(sec("2024-01-02T00:00:00Z"));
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
    expect(chart.crosshairCalls.at(-1)).toMatchObject({ price: 100, time: sec("2024-01-01T00:00:00Z"), series: chart.series[0] });
    key(window, frame, "End");
    expect(output.dataset.sampleTime).toBe("2024-01-02T00:00:00Z");
    expect(output.textContent).toContain("Drawdown monetario: -8 divisa no declarada");
    expect(chart.crosshairCalls.at(-1)).toMatchObject({ price: 92, time: sec("2024-01-02T00:00:00Z") });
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
