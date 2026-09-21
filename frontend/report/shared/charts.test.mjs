import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { JSDOM } from "jsdom";

function chartWindow() {
  const dom = new JSDOM("<div id='host'></div>", { pretendToBeVisual: true, runScripts: "outside-only" });
  dom.window.RTBFormat = {
    DASH: "—",
    html(tag, className, parent) { const node = dom.window.document.createElement(tag); if (className) node.className = className; if (parent) parent.append(node); return node; },
    svg(tag, attributes, parent) { const node = dom.window.document.createElementNS("http://www.w3.org/2000/svg", tag); Object.entries(attributes || {}).forEach(([key, value]) => node.setAttribute(key, value)); if (parent) parent.append(node); return node; },
    isoDate(value) { return new Date(value).toISOString().slice(0, 10); },
    nf(value) { return String(value); },
    sgn(value) { return String(value); },
    label(value) { return value; },
    months() { return ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]; },
  };
  dom.window.eval(readFileSync(`${process.cwd()}/report/shared/charts.js`, "utf8"));
  return dom.window;
}

describe("shared chart interaction", () => {
  it("selects the nearest persisted point only after pointer inspection", () => {
    const window = chartWindow();
    const chart = window.RTBCharts.timeSeries("host", [
      { t: Date.UTC(2024, 0, 1), v: 100 },
      { t: Date.UTC(2024, 0, 3), v: 125 },
    ], { name: "Balance realizado" });
    const tooltip = window.document.querySelector(".tip");
    expect(tooltip.classList.contains("on")).toBe(false);
    chart.svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 900, height: 330 });
    const target = [...chart.svg.querySelectorAll("rect")].at(-1);
    target.dispatchEvent(new window.MouseEvent("pointermove", { clientX: 890, clientY: 30, bubbles: true }));
    expect(tooltip.classList.contains("on")).toBe(true);
    expect(tooltip.textContent).toContain("2024-01-03");
    target.dispatchEvent(new window.MouseEvent("pointerleave", { bubbles: true }));
    expect(tooltip.classList.contains("on")).toBe(false);
  });
});
