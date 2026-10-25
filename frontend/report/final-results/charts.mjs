import { formatSpanishDate, formatSpanishNumber, parseUtcTime } from "./format.mjs";
import { clampTooltip, selectCombinedSegment } from "./helpers.mjs";

const NS = "http://www.w3.org/2000/svg";
const DEFAULT_WIDTH = 700;
const HEIGHT = 300;
const DD_HEIGHT = 150;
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
const reportedCalendarInstant = (value) => {
  if (typeof value !== "string") return Number.NaN;
  const match = value.match(/^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?)?/);
  if (!match) return Number.NaN;
  // This is a deterministic wall-clock surrogate for layout only. It is not an
  // instant claim and never changes the persisted timestamp or its disclosure.
  return Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]), Number(match[4] || 0), Number(match[5] || 0), Number(match[6] || 0), Number((match[7] || "0").padEnd(3, "0")));
};
const time = (sample, reportedCalendar) => reportedCalendar ? reportedCalendarInstant(sample.time_utc) : parseUtcTime(sample.time_utc);
const reportedCalendarDate = (value) => {
  const match = typeof value === "string" && value.match(/^(\d{4}-\d{2}-\d{2})/);
  return match ? match[1].split("-").reverse().join("/") : formatSpanishDate(value);
};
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
    viewBox: `0 0 ${width} ${height}`, preserveAspectRatio: "none", role: "img",
    "data-plot-left": left, "data-plot-right": RIGHT,
  });
  chart.setAttribute("tabindex", "0"); chart.setAttribute("aria-label", label);
  chart.classList.add("result-chart");
  if (drawdown) chart.classList.add("drawdown-chart");
  chart.setAttribute("height", String(height)); host.append(chart); return chart;
}
function axes(chart, width, height, left, ticks, y, start, end, x, drawdown, dateFormatter) {
  for (const value of ticks) {
    chart.append(svg("line", { x1: left, x2: width - RIGHT, y1: y(value), y2: y(value), class: "chart-grid" }));
    text(chart, { x: left - 9, y: y(value) + 4, "text-anchor": "end", class: "chart-tick chart-y-tick", "data-axis-label": "y" }, formatSpanishNumber(value));
  }
  const dates = width < 480 ? 1 : drawdown ? 2 : 4;
  for (let i = 0; i <= dates; i += 1) {
    const instant = start + (end - start) * i / dates;
    const date = new Date(instant).toISOString();
    chart.append(svg("line", { x1: x(instant), x2: x(instant), y1: height - 27, y2: height - 22, class: "chart-axis" }));
    text(chart, { x: x(instant), y: height - 6, "text-anchor": i === 0 ? "start" : i === dates ? "end" : "middle", class: "chart-tick", "data-axis-label": "date" }, dateFormatter(date));
  }
}
function linePath(samples, x, y, field, timeValue) {
  return samples.map((sample, i) => `${i ? "L" : "M"}${x(timeValue(sample)).toFixed(2)} ${y(sample[field]).toFixed(2)}`).join(" ");
}
function seriesPath(chart, samples, x, y, field, bottom, classes, timeValue) {
  const line = linePath(samples, x, y, field, timeValue);
  chart.append(svg("path", { d: `${line} L${x(timeValue(samples.at(-1)))} ${bottom} L${x(timeValue(samples[0]))} ${bottom} Z`, class: `chart-area ${field === "drawdown" ? "drawdown-area" : "balance-area"} ${classes}` }));
  chart.append(svg("path", { d: line, class: `${field === "balance" ? "balance-path" : "drawdown-path"} ${classes}` }));
}
function tooltip(host) {
  const node = document.createElement("output"); node.className = "chart-tooltip"; node.hidden = true; node.setAttribute("aria-live", "polite"); host.append(node); return node;
}
function inspection(charts, host, output, segments, x, balanceY, ddY, balanceMarker, ddMarker, crosshairs, start, end, width, left, mini, currencyLabel, clockLabel, dateFormatter, timeValue) {
  const ordered = segments.flatMap((segment) => segment.samples.map((point) => ({ segment, point }))).sort((a, b) => timeValue(a.point) - timeValue(b.point));
  let position = -1;
  let selectedSegment = null;
  let handledTouchPointerDown = false;
  const update = (selection) => {
    markerVisible(balanceMarker, !!selection); if (ddMarker) markerVisible(ddMarker, !!selection);
    crosshairs.forEach((line) => markerVisible(line, !!selection));
    output.hidden = !selection; if (!selection) { selectedSegment = null; return; }
    const { point, segment } = selection;
    selectedSegment = segment;
    balanceMarker.classList.toggle("oos-marker", segment.phase === "oos");
    if (ddMarker) ddMarker.classList.toggle("oos-marker", segment.phase === "oos");
    position = ordered.findIndex((entry) => entry.point === point && entry.segment === segment);
    const selectedX = x(timeValue(point));
    crosshairs.forEach((line) => { line.setAttribute("x1", selectedX); line.setAttribute("x2", selectedX); });
    balanceMarker.setAttribute("cx", selectedX); balanceMarker.setAttribute("cy", balanceY(point.balance));
    if (ddMarker) { ddMarker.setAttribute("cx", x(timeValue(point))); ddMarker.setAttribute("cy", ddY(point.drawdown)); }
    output.dataset.sampleTime = point.time_utc;
    output.textContent = `${segment.label} · ${dateFormatter(point.time_utc)} · ${point.time_utc} ${clockLabel} · Balance realizado: ${formatSpanishNumber(point.balance)} ${currencyLabel}${mini ? "" : ` · Drawdown monetario: ${formatSpanishNumber(point.drawdown)} ${currencyLabel}`}`;
    if (mini) {
      const box = host.getBoundingClientRect();
      const preferred = selectedX / width * box.width + 12;
      output.style.left = `${clampTooltip(preferred, Math.min(260, box.width), box.width)}px`;
      output.style.top = "8px";
    }
  };
  const pointer = (event) => {
    const clientX = event.touches?.[0]?.clientX ?? event.changedTouches?.[0]?.clientX ?? event.clientX;
    const box = event.currentTarget.getBoundingClientRect();
    const viewX = (clientX - box.left) * width / box.width;
    if (viewX < left || viewX > width - RIGHT) { update(null); return; }
    const instant = start + (end - start) * (viewX - left) / (width - left - RIGHT);
    update(selectCombinedSegment(segments, instant, timeValue,
      event.type === "pointerdown" || event.type === "touchstart" ? selectedSegment : null));
  };
  charts.forEach((chart) => {
    chart.addEventListener("pointermove", pointer);
    chart.addEventListener("pointerdown", (event) => {
      handledTouchPointerDown = event.pointerType === "touch";
      pointer(event);
    });
    chart.addEventListener("touchstart", (event) => {
      // One gesture emits both pointerdown and touchstart on modern browsers.
      if (handledTouchPointerDown) { handledTouchPointerDown = false; return; }
      pointer(event); // Touch-only fallback still works without Pointer Events.
    }, { passive: true });
    chart.addEventListener("touchmove", pointer, { passive: true });
    chart.addEventListener("touchend", () => { handledTouchPointerDown = false; });
    chart.addEventListener("pointerup", () => { handledTouchPointerDown = false; });
    chart.addEventListener("pointercancel", () => { handledTouchPointerDown = false; });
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
function render(container, runs, { mini = false, combined = false, phase = "is", currencyLabel = "divisa no documentada", clockLabel = "reloj no documentado", dateFormatter = reportedCalendarDate, reportedCalendar = true } = {}) {
  if (!container) return null;
  const timeValue = (sample) => time(sample, reportedCalendar);
  const segments = runs.map((run, index) => ({ run, phase: combined ? (index ? "oos" : "is") : phase, label: run?.label || "Ejecución registrada", samples: readSamples(run) }));
  const isDerived = (run) => run?.capital?.derived === true || run?.capital?.source === "first_recorded_curve_sample";
  const baselineLabel = runs.some(isDerived)
    ? runs.every(isDerived)
      ? "primer balance conservado (derivado)"
      : "capital inicial y primer balance conservado (derivado), según cada ejecución"
    : "capital inicial";
  if (segments.some((segment) => !segment.samples.length)) {
    unavailable(container, combined ? "La comparación requiere ambas series persistidas; no se fabrica una curva combinada." : runs[0]?.balance?.unavailable_reason); return null;
  }
  container.innerHTML = ""; container.classList.toggle("chart-stack", !mini);
  const width = container.clientWidth || DEFAULT_WIDTH;
  const height = mini ? MINI_HEIGHT : width < 480 ? 250 : HEIGHT;
  const ddHeight = width < 480 ? 132 : DD_HEIGHT;
  const all = segments.flatMap((segment) => segment.samples);
  const start = Math.min(...all.map(timeValue)); const end = Math.max(...all.map(timeValue));
  const values = all.map((point) => point.balance).concat(runs.map((run) => run.capital?.initial).filter(Number.isFinite));
  const balanceDomain = displayDomain(Math.min(...values), Math.max(...values));
  const { high, low } = balanceDomain;
  const ddDomain = displayDomain(Math.min(...all.map((point) => point.drawdown), -1), 0, 2);
  // Both panes share an axis gutter sized for the longest actual monetary tick.
  const tickLabels = [...balanceDomain.ticks, ...ddDomain.ticks].map(formatSpanishNumber);
  const left = mini ? 12 : Math.max(70, Math.min(width * .42, Math.max(...tickLabels.map((label) => label.length)) * 8 + 19));
  const x = (instant) => left + ((instant - start) / Math.max(1, end - start)) * (width - left - RIGHT);
  const y = (value) => 19 + (high - value) / (high - low) * (height - 51);
  const minDD = ddDomain.low;
  const ddY = (value) => 17 + -value / (Math.abs(minDD) || 1) * (ddHeight - 42);
  const balanceHost = document.createElement("div"); balanceHost.className = "balance-panel"; container.append(balanceHost);
  if (!mini) {
    const title = document.createElement("p"); title.className = "chart-pane-title";
    title.textContent = `Balance realizado · ${currencyLabel} · línea fina continua: ${baselineLabel}${combined ? " · barra vertical: inicio OOS" : ""}`; balanceHost.append(title);
  }
  const balanceChart = chartSvg(balanceHost, width, height, left, `${segments.map((s) => s.label).join(" y ")}: ${mini ? "mini curva de balance realizado" : "balance realizado; flechas para inspeccionar muestras, inicio y fin para saltar"}; ${currencyLabel}; ${clockLabel}; línea fina continua: ${baselineLabel}${combined ? "; barra vertical: inicio OOS" : ""}`);
  if (mini) balanceChart.classList.add("mini-chart");
  let drawdownChart = null;
  if (!mini) {
    const host = document.createElement("div"); host.className = "drawdown-panel";
    const label = document.createElement("p"); label.className = "chart-pane-title drawdown-label"; label.textContent = `Drawdown monetario · ${currencyLabel} · cero: línea fina continua · propio de cada ejecución`; host.append(label); container.append(host);
    drawdownChart = chartSvg(host, width, ddHeight, left, `Drawdown monetario; ${currencyLabel}; ${clockLabel}; flechas para inspeccionar las mismas muestras`, true);
    axes(balanceChart, width, height, left, balanceDomain.ticks, y, start, end, x, false, dateFormatter);
    axes(drawdownChart, width, ddHeight, left, ddDomain.ticks, ddY, start, end, x, true, dateFormatter);
    drawdownChart.append(svg("line", { x1: left, x2: width - RIGHT, y1: ddY(0), y2: ddY(0), class: "drawdown-zero" }));
  }
  segments.forEach(({ samples, run, phase: segmentPhase }) => {
    const classes = segmentPhase === "oos" ? "oos-path" : "is-path";
    if (Number.isFinite(run.capital?.initial)) balanceChart.append(svg("line", { x1: x(timeValue(samples[0])), x2: x(timeValue(samples.at(-1))), y1: y(run.capital.initial), y2: y(run.capital.initial), class: "capital-baseline" }));
    seriesPath(balanceChart, samples, x, y, "balance", height - 28, classes, timeValue);
    if (drawdownChart) seriesPath(drawdownChart, samples, x, ddY, "drawdown", ddY(0), classes, timeValue);
  });
  if (combined) {
    const reset = x(timeValue(segments[1].samples[0]));
    balanceChart.append(svg("line", { x1: reset, x2: reset, y1: 13, y2: height - 28, class: "reset-marker" }));
    // Direct label: the solid bar is the OOS start, never a capital transfer.
    const flip = reset > width * 0.75;
    text(balanceChart, { x: flip ? reset - 5 : reset + 5, y: 12, class: "reset-label", "text-anchor": flip ? "end" : "start" }, "Inicio OOS");
  }
  if (mini) {
    text(balanceChart, { x: left, y: height - 5, class: "chart-tick", "data-axis-label": "date" }, dateFormatter(new Date(start).toISOString()));
    text(balanceChart, { x: width - RIGHT, y: height - 5, "text-anchor": "end", class: "chart-tick", "data-axis-label": "date" }, dateFormatter(new Date(end).toISOString()));
  }
  const crosshairs = mini ? [] : [balanceChart, drawdownChart].map((chart, index) => {
    const line = svg("line", { y1: 17, y2: (index ? ddHeight : height) - (index ? 25 : 32), class: "chart-crosshair" });
    chart.append(line); return line;
  });
  const balanceMarker = svg("circle", { r: 5, class: "chart-marker" }); balanceChart.append(balanceMarker);
  const ddMarker = drawdownChart ? svg("circle", { r: 5, class: "chart-marker drawdown-marker" }) : null; if (ddMarker) drawdownChart.append(ddMarker);
  const output = tooltip(container);
  if (!mini) output.classList.add("chart-readout");
  inspection([balanceChart, ...(drawdownChart ? [drawdownChart] : [])], container, output, segments, x, y, ddY, balanceMarker, ddMarker, crosshairs, start, end, width, left, mini, currencyLabel, clockLabel, dateFormatter, timeValue);
  watchSize(container, () => render(container, runs, { mini, combined, phase, currencyLabel, clockLabel, dateFormatter, reportedCalendar }), width);
  return { chart: balanceChart, balanceChart, drawdownChart, tooltip: output };
}
export function renderRunChart(container, run, options = {}) { return render(container, [run], options); }
export function renderMiniChart(container, run, options = {}) { return render(container, [run], { ...options, mini: true }); }
export function renderCombinedChart(container, selected, final, options = {}) { return render(container, [selected, final], { ...options, combined: true }); }
export { reportedCalendarDate, reportedCalendarInstant };
