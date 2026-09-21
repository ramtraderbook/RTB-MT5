import { formatSpanishDate, formatSpanishNumber, parseUtcTime } from "./format.mjs";
import { clampTooltip, selectCombinedSegment } from "./helpers.mjs";

const NS = "http://www.w3.org/2000/svg";
const DEFAULT_WIDTH = 700;
const HEIGHT = 230;
const DD_HEIGHT = 96;
const MINI_HEIGHT = 112;
const RIGHT = 18;

export function displayDomain(low, high, intervals = 4) {
  const span = high - low || Math.max(1, Math.abs(high) * 0.01);
  const rawStep = span / intervals;
  const magnitude = 10 ** Math.floor(Math.log10(rawStep));
  const step = [1, 2, 2.5, 5, 10].find((unit) => unit * magnitude >= rawStep) * magnitude;
  const minimum = Math.floor(low / step) * step;
  const maximum = Math.ceil(high / step) * step;
  const ticks = [];
  for (let value = minimum; value <= maximum + step / 100; value += step) ticks.push(value);
  if (ticks.length === 1) ticks.push(ticks[0] + step);
  return { low: ticks[0], high: ticks.at(-1), ticks };
}

function svg(name, attributes = {}) {
  const node = document.createElementNS(NS, name);
  Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, String(value)));
  return node;
}
const time = (sample) => parseUtcTime(sample.time_utc);
function text(chart, attributes, value) { const node = svg("text", attributes); node.textContent = value; chart.append(node); }
function markerVisible(marker, visible) { marker.hidden = !visible; marker.setAttribute("visibility", visible ? "visible" : "hidden"); }
function unavailable(container, reason) {
  if (!container) return;
  container.replaceChildren();
  const node = document.createElement("p"); node.className = "unavailable";
  node.textContent = reason && !/persisted|unavailable|bound backtest/.test(reason) ? reason : "No hay muestras de balance vinculadas para este gráfico."; container.append(node);
}
function readSamples(run) {
  return run?.balance?.available && Array.isArray(run.balance.samples) ? run.balance.samples : [];
}
function chartSvg(host, width, height, left, label, drawdown = false) {
  const chart = svg("svg", {
    viewBox: `0 0 ${width} ${height}`, preserveAspectRatio: "none", role: drawdown ? "presentation" : "img",
    "data-plot-left": left, "data-plot-right": RIGHT,
  });
  if (!drawdown) { chart.setAttribute("tabindex", "0"); chart.setAttribute("aria-label", label); }
  chart.classList.add("result-chart");
  if (drawdown) chart.classList.add("drawdown-chart");
  chart.setAttribute("height", String(height)); host.append(chart); return chart;
}
function axes(chart, width, height, left, ticks, y, start, end, x, drawdown) {
  for (const value of ticks) {
    chart.append(svg("line", { x1: left, x2: width - RIGHT, y1: y(value), y2: y(value), class: "chart-grid" }));
    text(chart, { x: left - 9, y: y(value) + 4, "text-anchor": "end", class: "chart-tick chart-y-tick", "data-axis-label": "y" }, formatSpanishNumber(value));
  }
  if (drawdown) return;
  const dates = width < 480 ? 2 : 4;
  for (let i = 0; i <= dates; i += 1) {
    const instant = start + (end - start) * i / dates;
    const date = new Date(instant).toISOString();
    chart.append(svg("line", { x1: x(instant), x2: x(instant), y1: height - 27, y2: height - 22, class: "chart-axis" }));
    text(chart, { x: x(instant), y: height - 6, "text-anchor": i === 0 ? "start" : i === dates ? "end" : "middle", class: "chart-tick", "data-axis-label": "date" }, formatSpanishDate(date));
  }
}
function linePath(samples, x, y, field) {
  return samples.map((sample, i) => `${i ? "L" : "M"}${x(time(sample)).toFixed(2)} ${y(sample[field]).toFixed(2)}`).join(" ");
}
function seriesPath(chart, samples, x, y, field, bottom, classes) {
  const line = linePath(samples, x, y, field);
  chart.append(svg("path", { d: `${line} L${x(time(samples.at(-1)))} ${bottom} L${x(time(samples[0]))} ${bottom} Z`, class: `chart-area ${field === "drawdown" ? "drawdown-area" : "balance-area"} ${classes}` }));
  chart.append(svg("path", { d: line, class: `${field === "balance" ? "balance-path" : "drawdown-path"} ${classes}` }));
}
function tooltip(host) {
  const node = document.createElement("output"); node.className = "chart-tooltip"; node.hidden = true; node.setAttribute("aria-live", "polite"); host.append(node); return node;
}
function inspection(chart, host, output, segments, x, balanceY, ddY, balanceMarker, ddMarker, start, end, width, left, mini) {
  const ordered = segments.flatMap((segment) => segment.samples.map((point) => ({ segment, point }))).sort((a, b) => time(a.point) - time(b.point));
  let position = -1;
  const update = (selection) => {
    markerVisible(balanceMarker, !!selection); if (ddMarker) markerVisible(ddMarker, !!selection);
    output.hidden = !selection; if (!selection) return;
    const { point, segment } = selection;
    balanceMarker.classList.toggle("oos-marker", segment.phase === "oos");
    if (ddMarker) ddMarker.classList.toggle("oos-marker", segment.phase === "oos");
    position = ordered.findIndex((entry) => entry.point === point && entry.segment === segment);
    balanceMarker.setAttribute("cx", x(time(point))); balanceMarker.setAttribute("cy", balanceY(point.balance));
    if (ddMarker) { ddMarker.setAttribute("cx", x(time(point))); ddMarker.setAttribute("cy", ddY(point.drawdown)); }
    output.dataset.sampleTime = point.time_utc;
    output.textContent = `${segment.label} · ${formatSpanishDate(point.time_utc)} · ${point.time_utc} UTC · Balance realizado: ${formatSpanishNumber(point.balance)} USD${mini ? "" : ` · Drawdown monetario: ${formatSpanishNumber(point.drawdown)} USD`}`;
    const box = host.getBoundingClientRect();
    const preferred = x(time(point)) / width * box.width + 12;
    output.style.left = `${clampTooltip(preferred, Math.min(260, box.width), box.width)}px`; output.style.top = "8px";
  };
  const pointer = (event) => {
    const clientX = event.touches?.[0]?.clientX ?? event.changedTouches?.[0]?.clientX ?? event.clientX;
    const box = chart.getBoundingClientRect();
    const viewX = (clientX - box.left) * width / box.width;
    if (viewX < left || viewX > width - RIGHT) { update(null); return; }
    const instant = start + (end - start) * (viewX - left) / (width - left - RIGHT);
    update(selectCombinedSegment(segments, instant));
  };
  chart.addEventListener("pointermove", pointer); chart.addEventListener("pointerdown", pointer);
  chart.addEventListener("touchstart", pointer, { passive: true });
  chart.addEventListener("pointerleave", (event) => {
    // Touch pointers leave on release; the tapped sample remains selected.
    if (event.pointerType !== "touch") update(null);
  });
  chart.addEventListener("blur", () => update(null));
  chart.addEventListener("keydown", (event) => {
    if (event.key === "Escape") { update(null); return; }
    if (event.key === "Home") position = 0;
    else if (event.key === "End") position = ordered.length - 1;
    else if (event.key === "ArrowRight") position = Math.min(ordered.length - 1, position + 1);
    else if (event.key === "ArrowLeft") position = Math.max(0, position - 1);
    else return;
    event.preventDefault(); update(ordered[position]);
  });
  update(null);
}
function watchSize(container, render, width) {
  container._chartObserver?.disconnect();
  if (typeof ResizeObserver === "undefined") return;
  const observer = new ResizeObserver(() => {
    if (!container.isConnected) { observer.disconnect(); return; }
    if (container.clientWidth > 0 && Math.abs(container.clientWidth - width) > 1) { observer.disconnect(); render(); }
  });
  container._chartObserver = observer; observer.observe(container);
}
function render(container, runs, { mini = false, combined = false, phase = "is" } = {}) {
  if (!container) return null;
  const segments = runs.map((run, index) => ({ run, phase: combined ? (index ? "oos" : "is") : phase, label: run?.label || "Ejecución registrada", samples: readSamples(run) }));
  if (segments.some((segment) => !segment.samples.length)) {
    unavailable(container, combined ? "La comparación requiere ambas series persistidas; no se fabrica una curva combinada." : runs[0]?.balance?.unavailable_reason); return null;
  }
  container.innerHTML = ""; container.classList.toggle("chart-stack", !mini);
  const width = container.clientWidth || DEFAULT_WIDTH;
  const left = mini ? 12 : width < 480 ? 68 : 104;
  const height = mini ? MINI_HEIGHT : HEIGHT;
  const all = segments.flatMap((segment) => segment.samples);
  const start = Math.min(...all.map(time)); const end = Math.max(...all.map(time));
  const x = (instant) => left + ((instant - start) / Math.max(1, end - start)) * (width - left - RIGHT);
  const values = all.map((point) => point.balance).concat(runs.map((run) => run.capital?.initial).filter(Number.isFinite));
  const balanceDomain = displayDomain(Math.min(...values), Math.max(...values));
  const { low, high } = balanceDomain;
  const y = (value) => 16 + (high - value) / (high - low) * (height - 44);
  const ddDomain = displayDomain(Math.min(...all.map((point) => point.drawdown), -1), 0, 2);
  const minDD = ddDomain.low;
  const ddY = (value) => 14 + -value / (Math.abs(minDD) || 1) * (DD_HEIGHT - 29);
  const balanceHost = document.createElement("div"); balanceHost.className = "balance-panel"; container.append(balanceHost);
  const balanceChart = chartSvg(balanceHost, width, height, left, `${segments.map((s) => s.label).join(" y ")}: ${mini ? "mini curva de balance realizado" : "balance realizado; control de inspección sincroniza el drawdown"}`);
  if (mini) balanceChart.classList.add("mini-chart");
  let drawdownChart = null;
  if (!mini) {
    const host = document.createElement("div"); host.className = "drawdown-panel";
    const label = document.createElement("p"); label.className = "drawdown-label"; label.textContent = "Drawdown monetario · USD · propio de cada ejecución"; host.append(label); container.append(host);
    drawdownChart = chartSvg(host, width, DD_HEIGHT, left, "", true);
    axes(balanceChart, width, height, left, balanceDomain.ticks, y, start, end, x, false);
    axes(drawdownChart, width, DD_HEIGHT, left, ddDomain.ticks, ddY, start, end, x, true);
  }
  segments.forEach(({ samples, run, phase: segmentPhase }) => {
    const classes = segmentPhase === "oos" ? "oos-path" : "is-path";
    if (Number.isFinite(run.capital?.initial)) balanceChart.append(svg("line", { x1: x(time(samples[0])), x2: x(time(samples.at(-1))), y1: y(run.capital.initial), y2: y(run.capital.initial), class: "capital-baseline" }));
    seriesPath(balanceChart, samples, x, y, "balance", height - 28, classes);
    if (drawdownChart) seriesPath(drawdownChart, samples, x, ddY, "drawdown", ddY(0), classes);
  });
  if (combined) {
    const reset = x(time(segments[1].samples[0]));
    balanceChart.append(svg("line", { x1: reset, x2: reset, y1: 13, y2: height - 28, class: "reset-marker" }));
  }
  if (mini) {
    text(balanceChart, { x: left, y: height - 5, class: "chart-tick", "data-axis-label": "date" }, formatSpanishDate(new Date(start).toISOString()));
    text(balanceChart, { x: width - RIGHT, y: height - 5, "text-anchor": "end", class: "chart-tick", "data-axis-label": "date" }, formatSpanishDate(new Date(end).toISOString()));
  }
  const balanceMarker = svg("circle", { r: 4.5, class: "chart-marker" }); balanceChart.append(balanceMarker);
  const ddMarker = drawdownChart ? svg("circle", { r: 4, class: "chart-marker drawdown-marker" }) : null; if (ddMarker) drawdownChart.append(ddMarker);
  const output = tooltip(container);
  inspection(balanceChart, container, output, segments, x, y, ddY, balanceMarker, ddMarker, start, end, width, left, mini);
  watchSize(container, () => render(container, runs, { mini, combined, phase }), width);
  return { chart: balanceChart, balanceChart, drawdownChart, tooltip: output };
}
export function renderRunChart(container, run, options = {}) { return render(container, [run], options); }
export function renderMiniChart(container, run, options = {}) { return render(container, [run], { ...options, mini: true }); }
export function renderCombinedChart(container, selected, final) { return render(container, [selected, final], { combined: true }); }
