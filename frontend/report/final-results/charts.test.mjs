import { afterEach, describe, expect, it, vi } from "vitest";
import { JSDOM } from "jsdom";
import { readFileSync } from "node:fs";
import { renderCombinedChart, renderMiniChart, renderRunChart } from "./charts.mjs";

function withDom(run) {
  const dom = new JSDOM("<main><div id='host'></div></main>", { pretendToBeVisual: true });
  const previous = { document: globalThis.document, window: globalThis.window };
  globalThis.document = dom.window.document;
  globalThis.window = dom.window;
  try { return run(dom.window.document, dom.window); }
  finally {
    globalThis.document = previous.document;
    globalThis.window = previous.window;
  }
}

afterEach(() => vi.unstubAllEnvs());

const sampleRun = (label, offset = 0) => ({
  label,
  capital: { initial: 100 },
  balance: { available: true, samples: [
    { time_utc: `2024-01-0${offset + 1}T00:00:00Z`, balance: 100, drawdown: 0 },
    { time_utc: `2024-01-0${offset + 2}T00:00:00Z`, balance: 92, drawdown: -8 },
  ] },
});

it("inspects both monetary panes with one synchronized keyboard and pointer selection", () => withDom((document, window) => {
  const host = document.getElementById("host");
  renderRunChart(host, sampleRun("IS"), { currencyLabel: "divisa no declarada" });
  const [balance, dd] = host.querySelectorAll("svg.result-chart");
  const output = host.querySelector("output");
  expect(balance.getAttribute("tabindex")).toBe("0");
  expect(dd.getAttribute("tabindex")).toBe("0");
  dd.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Home", bubbles: true }));
  expect(output.textContent).toContain("Drawdown monetario: 0 divisa no declarada");
  expect(host.querySelectorAll(".chart-marker[visibility='visible']")).toHaveLength(2);
  dd.dispatchEvent(new window.KeyboardEvent("keydown", { key: "End", bubbles: true }));
  expect(output.dataset.sampleTime).toBe("2024-01-02T00:00:00Z");
  expect(output.textContent).toContain("Drawdown monetario: -8 divisa no declarada");
  Object.defineProperty(dd, "getBoundingClientRect", { value: () => ({ left: 0, width: 700 }) });
  dd.dispatchEvent(new window.MouseEvent("pointermove", { clientX: Number(dd.dataset.plotLeft), bubbles: true }));
  expect(output.dataset.sampleTime).toBe("2024-01-01T00:00:00Z");
  expect(host.querySelector(".chart-crosshair[visibility='visible']")).not.toBeNull();
}));

it("keeps combined account baselines and inspection within their own source windows", () => withDom((document, window) => {
  const host = document.getElementById("host");
  const oos = sampleRun("OOS", 3); oos.capital.initial = 200;
  renderCombinedChart(host, sampleRun("IS"), oos);
  expect(host.querySelectorAll(".balance-path, .drawdown-path")).toHaveLength(4);
  expect(host.querySelectorAll(".capital-baseline")).toHaveLength(2);
  const dd = host.querySelector(".drawdown-chart");
  dd.dispatchEvent(new window.KeyboardEvent("keydown", { key: "End", bubbles: true }));
  expect(host.querySelector("output").textContent).toContain("OOS");
  expect(host.querySelector("output").dataset.sampleTime).toBe("2024-01-05T00:00:00Z");
  renderMiniChart(host, sampleRun("IS"));
  expect(host.querySelectorAll(".drawdown-chart, .chart-pane-title, .chart-crosshair")).toHaveLength(0);
}));

it("does not call a derived first retained balance an opening in full, mini or combined chart labels", () => withDom((document) => {
  const host = document.getElementById("host");
  const derived = sampleRun("OOS"); derived.capital.derived = true;
  renderRunChart(host, derived);
  expect(host.querySelector(".chart-pane-title").textContent).toContain("primer balance conservado (derivado)");
  expect(host.querySelector("svg.result-chart").getAttribute("aria-label")).toContain("primer balance conservado (derivado)");
  renderMiniChart(host, derived);
  expect(host.querySelector("svg.result-chart").getAttribute("aria-label")).toContain("primer balance conservado (derivado)");
  const ordinary = sampleRun("IS", 2);
  renderCombinedChart(host, ordinary, derived);
  expect(host.querySelector(".chart-pane-title").textContent).toContain("capital inicial y primer balance conservado (derivado)");
  const archived = sampleRun("IS histórico");
  archived.capital = { initial: 100, source: "first_recorded_curve_sample" };
  renderRunChart(host, archived);
  expect(host.querySelector(".chart-pane-title").textContent).toContain("primer balance conservado (derivado)");
}));

it("selects the nearest phase inside overlapping compatible segments, not always the first", () => withDom((document, window) => {
  const host = document.getElementById("host");
  const left = sampleRun("IS");
  const right = sampleRun("OOS");
  right.balance.samples = [
    { time_utc: "2024-01-01T12:00:00Z", balance: 500, drawdown: 0 },
    { time_utc: "2024-01-02T12:00:00Z", balance: 450, drawdown: -50 },
  ];
  renderCombinedChart(host, left, right, { reportedCalendar: false });
  const chart = host.querySelector("svg.result-chart");
  Object.defineProperty(chart, "getBoundingClientRect", { value: () => ({ left: 0, width: 700 }) });
  const x = Number(chart.dataset.plotLeft) + (700 - Number(chart.dataset.plotLeft) - Number(chart.dataset.plotRight)) / 3;
  chart.dispatchEvent(new window.MouseEvent("pointermove", { clientX: x, bubbles: true }));
  expect(host.querySelector("output").textContent).toContain("OOS");
  expect(host.querySelector("output").textContent).toContain("500");
  chart.dispatchEvent(new window.MouseEvent("pointermove", { clientX: Number(chart.dataset.plotLeft), bubbles: true }));
  expect(host.querySelector("output").textContent).toContain("IS");
}));

it("cycles coincident overlapping samples by tap without losing keyboard selection", () => withDom((document, window) => {
  const host = document.getElementById("host");
  const left = sampleRun("IS");
  const right = sampleRun("OOS");
  right.balance.samples[0].balance = 500;
  renderCombinedChart(host, left, right, { reportedCalendar: false });
  const chart = host.querySelector("svg.result-chart");
  Object.defineProperty(chart, "getBoundingClientRect", { value: () => ({ left: 0, width: 700 }) });
  const clientX = Number(chart.dataset.plotLeft);
  const output = host.querySelector("output");
  chart.dispatchEvent(new window.MouseEvent("pointermove", { clientX, bubbles: true }));
  expect(output.textContent).toContain("IS");
  chart.dispatchEvent(new window.MouseEvent("pointerdown", { clientX, bubbles: true }));
  expect(output.textContent).toContain("OOS");
  expect(output.textContent).toContain("500");
  const touch = new window.Event("touchstart", { bubbles: true });
  Object.defineProperty(touch, "touches", { value: [{ clientX }] });
  chart.dispatchEvent(touch);
  expect(output.textContent).toContain("IS");
  chart.dispatchEvent(new window.KeyboardEvent("keydown", { key: "End", bubbles: true }));
  expect(output.hidden).toBe(false);
}));

it("treats one touch pointerdown plus touchstart as one coincident-sample tap", () => withDom((document, window) => {
  const host = document.getElementById("host");
  const left = sampleRun("IS");
  const right = sampleRun("OOS");
  right.balance.samples[0].balance = 500;
  renderCombinedChart(host, left, right, { reportedCalendar: false });
  const chart = host.querySelector("svg.result-chart");
  Object.defineProperty(chart, "getBoundingClientRect", { value: () => ({ left: 0, width: 700 }) });
  const clientX = Number(chart.dataset.plotLeft);
  const output = host.querySelector("output");
  const oneTap = () => {
    const pointer = new window.Event("pointerdown", { bubbles: true });
    Object.defineProperties(pointer, { clientX: { value: clientX }, pointerType: { value: "touch" } });
    chart.dispatchEvent(pointer);
    const touch = new window.Event("touchstart", { bubbles: true });
    Object.defineProperty(touch, "touches", { value: [{ clientX }] });
    chart.dispatchEvent(touch);
  };
  oneTap();
  expect(output.textContent).toContain("IS");
  oneTap();
  expect(output.textContent).toContain("OOS");
  expect(output.textContent).toContain("500");
  chart.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Home", bubbles: true }));
  expect(output.textContent).toContain("IS");
}));

const timezones = ["UTC", "America/New_York"];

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

it("reserves a legible mobile plot gutter and uses only endpoint dates on both panes", () => withDom((document) => {
  const host = document.getElementById("host");
  Object.defineProperty(host, "clientWidth", { value: 320 });
  const run = sampleRun("IS");
  run.balance.samples[0].balance = 1000000;
  run.balance.samples[1].balance = 900000;
  run.balance.samples[1].drawdown = -1000000;
  renderRunChart(host, run);
  for (const chart of host.querySelectorAll("svg.result-chart")) {
    expect(Number(chart.dataset.plotLeft)).toBeGreaterThanOrEqual(99);
    expect(chart.querySelectorAll('[data-axis-label="date"]')).toHaveLength(2);
  }
  const css = readFileSync(`${process.cwd()}/report/final-results/page.css`, "utf8");
  const mainAxis = css.match(/\.chart-stack \.chart-tick\s*\{([^}]*)\}/)?.[1];
  expect(mainAxis).toMatch(/font:\s*13px\//);
  expect(css).toMatch(/\.mini-chart\s*\{[^}]*min-height:\s*58px/);
  expect(css.slice(css.lastIndexOf("@media (max-width: 480px)"))).not.toMatch(/\.chart-stack \.chart-tick\s*\{[^}]*font-size:/);
}));

describe("historical reported-calendar chart selection", () => {
  for (const timezone of timezones) {
    it(`keeps pointer and touch selection stable in ${timezone}`, () => withDom((document, window) => {
      const previousTimezone = process.env.TZ;
      try {
        process.env.TZ = timezone;
        const host = document.getElementById("host");
        const run = {
          label: "OOS histórico",
          balance: { available: true, samples: [
            { time_utc: "2024-01-01 00:00:00", balance: 100, drawdown: 0 },
            { time_utc: "2024-01-01 00:00:01", balance: 101, drawdown: -1 },
            { time_utc: "2024-01-01 00:00:02", balance: 102, drawdown: -2 },
          ] },
        };
        renderRunChart(host, run, {
          reportedCalendar: true,
          currencyLabel: "divisa no declarada",
          clockLabel: "reloj original; huso horario desconocido",
          dateFormatter: (value) => value.slice(0, 10),
        });
        const chart = host.querySelector("svg");
        Object.defineProperty(chart, "getBoundingClientRect", { value: () => ({ left: 10, width: 700 }) });
        const left = Number(chart.dataset.plotLeft);
        const right = Number(chart.dataset.plotRight);
        const xFor = (index) => 10 + left + (index / 2) * (700 - left - right);
        const dispatch = (type, { clientX, touches, changedTouches, pointerType } = {}) => {
          const event = new window.Event(type, { bubbles: true });
          if (clientX !== undefined) Object.defineProperty(event, "clientX", { value: clientX });
          if (touches !== undefined) Object.defineProperty(event, "touches", { value: touches });
          if (changedTouches !== undefined) Object.defineProperty(event, "changedTouches", { value: changedTouches });
          if (pointerType !== undefined) Object.defineProperty(event, "pointerType", { value: pointerType });
          chart.dispatchEvent(event);
        };
        const output = host.querySelector("output");
        const expectSample = (rawTime, balance) => {
          expect(output.dataset.sampleTime).toBe(rawTime);
          expect(output.textContent).toContain(rawTime.slice(0, 10));
          expect(output.textContent).toContain(String(balance));
        };

        dispatch("pointermove", { clientX: xFor(1), pointerType: "mouse" });
        expectSample("2024-01-01 00:00:01", 101);

        dispatch("touchstart", {
          touches: [{ clientX: xFor(1) }],
          changedTouches: [],
          clientX: 999,
          pointerType: "touch",
        });
        expectSample("2024-01-01 00:00:01", 101);

        dispatch("touchmove", {
          touches: [],
          changedTouches: [{ clientX: xFor(2) }],
          clientX: 999,
          pointerType: "touch",
        });
        expectSample("2024-01-01 00:00:02", 102);
      } finally {
        if (previousTimezone === undefined) delete process.env.TZ;
        else process.env.TZ = previousTimezone;
      }
    }));
  }
});

it("renders a series longer than the engine's argument limit without a RangeError", () => withDom((document) => {
  const host = document.getElementById("host");
  const start = Date.UTC(2020, 0, 1);
  const samples = Array.from({ length: 300_000 }, (_, index) => ({ time_utc: new Date(start + index * 60_000).toISOString(), balance: 100 + (index % 7), drawdown: -(index % 5) }));
  expect(() => renderMiniChart(host, { label: "IS", capital: { initial: 100 }, balance: { available: true, samples } })).not.toThrow();
  expect(host.querySelector("svg.result-chart")).not.toBeNull();
}), 60_000);
