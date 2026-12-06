import { formatSpanishDate, formatSpanishNumber, parseUtcTime } from "./format.mjs";
import { clampTooltip, maxOf, minOf, selectCombinedSegment } from "./helpers.mjs";

const NS = "http://www.w3.org/2000/svg";
const DEFAULT_WIDTH = 700;
const MINI_HEIGHT = 112;
const MINI_LEFT = 12;
const RIGHT = 18;

// Lightweight Charts renders the run and combined charts. The module never imports the
// vendored library: `page.js` hands over its exports once through `configureCharts()`, so
// unit tests can inject a recording fake (jsdom has no canvas) and an unconfigured page
// degrades to the readout and data summary instead of throwing.
let factory = null;
export function configureCharts(api) {
  factory = api && typeof api.createChart === "function" && api.AreaSeries && api.LineStyle ? api : null;
}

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
const excludedSamplesNote = (excluded, surfaces) => excluded
  ? `${excluded} ${excluded === 1 ? "muestra persistida sin fecha legible excluida" : "muestras persistidas sin fecha legible excluidas"} ${surfaces.map((surface) => `del ${surface}`).join(" y ")}` : "";
const isDerived = (run) => run?.capital?.derived === true || run?.capital?.source === "first_recorded_curve_sample";
function baselineLabelFor(runs) {
  return runs.some(isDerived)
    ? runs.every(isDerived)
      ? "primer balance conservado (derivado)"
      : "capital inicial y primer balance conservado (derivado), según cada ejecución"
    : "capital inicial";
}
const measure = (value, currencyLabel) => Number.isFinite(value) ? `${formatSpanishNumber(value)} ${currencyLabel}` : "no disponible";

/* ------------------------------------------------------------------ */
/* Mini chart: catalogue cards keep the dependency-free SVG rendering. */
/* ------------------------------------------------------------------ */

function chartSvg(host, width, height, left, label) {
  const chart = svg("svg", {
    viewBox: `0 0 ${width} ${height}`, preserveAspectRatio: "none", role: "img",
    "data-plot-left": left, "data-plot-right": RIGHT,
  });
  chart.setAttribute("tabindex", "0"); chart.setAttribute("aria-label", label);
  chart.classList.add("result-chart");
  chart.setAttribute("height", String(height)); host.append(chart); return chart;
}
function linePath(samples, x, y, field, timeValue) {
  return samples.map((sample, i) => `${i ? "L" : "M"}${x(timeValue(sample)).toFixed(2)} ${y(sample[field]).toFixed(2)}`).join(" ");
}
function seriesPath(chart, samples, x, y, bottom, classes, timeValue) {
  const line = linePath(samples, x, y, "balance", timeValue);
  chart.append(svg("path", { d: `${line} L${x(timeValue(samples.at(-1)))} ${bottom} L${x(timeValue(samples[0]))} ${bottom} Z`, class: `chart-area balance-area ${classes}` }));
  chart.append(svg("path", { d: line, class: `balance-path ${classes}` }));
}
function miniTooltip(host) {
  const node = document.createElement("output"); node.className = "chart-tooltip"; node.hidden = true; node.setAttribute("aria-live", "polite"); host.append(node); return node;
}
function miniInspection(chart, host, output, segment, x, balanceY, balanceMarker, start, end, width, currencyLabel, clockLabel, dateFormatter, timeValue) {
  const ordered = segment.samples.map((point) => ({ segment, point })).sort((a, b) => timeValue(a.point) - timeValue(b.point));
  const segments = [segment];
  let position = -1;
  let selectedSegment = null;
  let handledTouchPointerDown = false;
  const update = (selection) => {
    markerVisible(balanceMarker, !!selection);
    output.hidden = !selection; if (!selection) { selectedSegment = null; return; }
    const { point } = selection;
    selectedSegment = selection.segment;
    balanceMarker.classList.toggle("oos-marker", segment.phase === "oos");
    position = ordered.findIndex((entry) => entry.point === point);
    const selectedX = x(timeValue(point));
    balanceMarker.setAttribute("cx", selectedX); balanceMarker.setAttribute("cy", balanceY(point.balance));
    output.dataset.sampleTime = point.time_utc;
    output.textContent = `${segment.label} · ${dateFormatter(point.time_utc)} · ${point.time_utc} ${clockLabel} · Balance realizado: ${formatSpanishNumber(point.balance)} ${currencyLabel}`;
    const box = host.getBoundingClientRect();
    const preferred = selectedX / width * box.width + 12;
    output.style.left = `${clampTooltip(preferred, Math.min(260, box.width), box.width)}px`;
    output.style.top = "8px";
  };
  const pointer = (event) => {
    const clientX = event.touches?.[0]?.clientX ?? event.changedTouches?.[0]?.clientX ?? event.clientX;
    const box = event.currentTarget.getBoundingClientRect();
    const viewX = (clientX - box.left) * width / box.width;
    if (viewX < MINI_LEFT || viewX > width - RIGHT) { update(null); return; }
    const instant = start + (end - start) * (viewX - MINI_LEFT) / (width - MINI_LEFT - RIGHT);
    update(selectCombinedSegment(segments, instant, timeValue,
      event.type === "pointerdown" || event.type === "touchstart" ? selectedSegment : null));
  };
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
function render(container, run, { phase = "is", currencyLabel = "divisa no documentada", clockLabel = "reloj no documentado", dateFormatter = reportedCalendarDate, reportedCalendar = true } = {}) {
  if (!container) return null;
  container._chartDispose?.();
  container._chartObserver?.disconnect();
  container._chartObserver = null;
  const timeValue = (sample) => time(sample, reportedCalendar);
  const segment = { run, phase, label: run?.label || "Ejecución registrada", samples: readSamples(run) };
  const baselineLabel = baselineLabelFor([run]);
  if (!segment.samples.length) { unavailable(container, run?.balance?.unavailable_reason); return null; }
  const allSamples = segment.samples;
  const datedSamples = allSamples.filter((sample) => Number.isFinite(timeValue(sample)));
  segment.samples = datedSamples.filter((sample) => Number.isFinite(sample.balance));
  const excludedBalances = datedSamples.length - segment.samples.length;
  const balanceNote = excludedBalances === 1 ? "1 muestra persistida sin balance legible excluida del dibujo"
    : excludedBalances ? `${excludedBalances} muestras persistidas sin balance legible excluidas del dibujo` : "";
  const excludedNote = [excludedSamplesNote(allSamples.length - datedSamples.length, ["dibujo"]), balanceNote].filter(Boolean).join("; ");
  if (!segment.samples.length) { unavailable(container, `${excludedNote}.`); return null; }
  container.innerHTML = ""; container.classList.remove("chart-stack");
  const width = container.clientWidth || DEFAULT_WIDTH;
  const height = MINI_HEIGHT;
  const times = segment.samples.map(timeValue); const start = minOf(times); const end = maxOf(times);
  const values = segment.samples.map((point) => point.balance).concat([run.capital?.initial].filter(Number.isFinite));
  const { high, low } = displayDomain(minOf(values), maxOf(values));
  const x = (instant) => MINI_LEFT + ((instant - start) / Math.max(1, end - start)) * (width - MINI_LEFT - RIGHT);
  const y = (value) => 19 + (high - value) / (high - low) * (height - 51);
  const balanceHost = document.createElement("div"); balanceHost.className = "balance-panel"; container.append(balanceHost);
  const chart = chartSvg(balanceHost, width, height, MINI_LEFT, `${segment.label}: mini curva de balance realizado; ${currencyLabel}; ${clockLabel}; línea fina continua: ${baselineLabel}${excludedNote ? `; ${excludedNote}` : ""}`);
  chart.classList.add("mini-chart");
  const classes = phase === "oos" ? "oos-path" : "is-path";
  if (Number.isFinite(run.capital?.initial)) chart.append(svg("line", { x1: x(timeValue(segment.samples[0])), x2: x(timeValue(segment.samples.at(-1))), y1: y(run.capital.initial), y2: y(run.capital.initial), class: "capital-baseline" }));
  seriesPath(chart, segment.samples, x, y, height - 28, classes, timeValue);
  text(chart, { x: MINI_LEFT, y: height - 5, class: "chart-tick", "data-axis-label": "date" }, dateFormatter(new Date(start).toISOString()));
  text(chart, { x: width - RIGHT, y: height - 5, "text-anchor": "end", class: "chart-tick", "data-axis-label": "date" }, dateFormatter(new Date(end).toISOString()));
  const balanceMarker = svg("circle", { r: 5, class: "chart-marker" }); chart.append(balanceMarker);
  if (excludedNote) {
    const note = element("p", "chart-axis-note");
    note.textContent = `${excludedNote}.`;
    container.append(note);
  }
  const output = miniTooltip(container);
  miniInspection(chart, container, output, segment, x, y, balanceMarker, start, end, width, currencyLabel, clockLabel, dateFormatter, timeValue);
  watchSize(container, () => render(container, run, { phase, currencyLabel, clockLabel, dateFormatter, reportedCalendar }), width);
  return { chart, balanceChart: chart, drawdownChart: null, tooltip: output };
}

/* ------------------------------------------------------------------ */
/* Run and combined charts on Lightweight Charts.                      */
/* ------------------------------------------------------------------ */

const TOKENS = {
  balance: "--balance", comparison: "--comparison", drawdown: "--drawdown", axis: "--axis", heading: "--heading",
  grid: "--grid", muted: "--muted", text: "--text", paper: "--paper",
};
const PLAIN_HEX = /^#(?:[\da-f]{3,4}|[\da-f]{6}|[\da-f]{8})$/i;
const HEIGHTS = { regular: { balance: 320, drawdown: 150 }, compact: { balance: 240, drawdown: 120 } };
const COMPACT_BELOW = 480;
// Time axis (28) + pane separator (1) + the frame's own 1 px borders (2), measured in Chromium.
const FRAME_CHROME = 31;
// The first sample is only an opening when the capital is documented; the wording follows isDerived.
const axisPositions = (runs) => runs.some(isDerived)
  ? runs.every(isDerived) ? "el primer balance conservado y cada operación cerrada" : "el primer balance conservado de cada ejecución y cada operación cerrada"
  : "la apertura y cada operación cerrada";

// Only plain hex literals feed the canvas: a token that is a color-mix() or var() chain
// is left out so the library keeps its own default instead of failing to parse it.
function readColors(doc) {
  const style = doc.defaultView?.getComputedStyle?.(doc.documentElement);
  const colors = {};
  if (!style) return colors;
  for (const [role, name] of Object.entries(TOKENS)) {
    const value = style.getPropertyValue(name).trim();
    if (PLAIN_HEX.test(value)) colors[role] = value;
  }
  return colors;
}
function withAlpha(hex, alpha) {
  const digits = hex.slice(1);
  const full = digits.length <= 4 ? [...digits].map((digit) => digit + digit).join("") : digits;
  const [r, g, b] = [0, 2, 4].map((index) => parseInt(full.slice(index, index + 2), 16));
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}
const compact = (object) => Object.fromEntries(Object.entries(object).filter(([, value]) => value !== undefined));

function themeOptions(colors, fontFamily, LineStyle) {
  const line = compact({ color: colors.grid });
  const crosshair = compact({ color: colors.heading, labelBackgroundColor: colors.axis, style: LineStyle.Solid });
  return {
    layout: compact({
      background: colors.paper ? { type: "solid", color: colors.paper } : undefined,
      textColor: colors.text, fontFamily: fontFamily || undefined, fontSize: 12,
      panes: compact({ separatorColor: colors.axis, separatorHoverColor: colors.heading }),
    }),
    grid: { vertLines: line, horzLines: line },
    crosshair: { vertLine: crosshair, horzLine: crosshair },
    rightPriceScale: compact({ borderColor: colors.grid }),
    timeScale: compact({ borderColor: colors.grid }),
  };
}
function seriesColors(role, phase, colors, LineStyle) {
  const color = role === "drawdown" ? colors.drawdown : phase === "oos" ? colors.comparison : colors.balance;
  return compact({
    lineColor: color,
    topColor: color && withAlpha(color, role === "drawdown" ? 0.2 : 0.18),
    bottomColor: color && withAlpha(color, 0.02),
    lineStyle: phase === "oos" ? LineStyle.Dashed : LineStyle.Solid,
    crosshairMarkerBackgroundColor: color,
    crosshairMarkerBorderColor: colors.paper,
  });
}
// Axis range only: the extra values widen what the scale shows and are never plotted.
const rangeIncluding = (values) => (original) => {
  const info = original();
  // A pane with nothing in view reports no range; there is nothing to widen then.
  if (!info?.priceRange) return info;
  return { ...info, priceRange: { minValue: Math.min(info.priceRange.minValue, ...values), maxValue: Math.max(info.priceRange.maxValue, ...values) } };
};

// Vertical reference for the OOS start, drawn as a series primitive so it follows pan
// and zoom. It takes its color from the same token as the marker and is re-colored on a
// theme change.
class BoundaryLine {
  constructor(position, color) {
    this.position = position; this.color = color; this.chart = null; this.request = null;
    this.views = [{ renderer: () => ({ draw: (target) => this.draw(target) }) }];
  }
  attached({ chart, requestUpdate }) { this.chart = chart; this.request = requestUpdate; }
  detached() { this.chart = null; this.request = null; }
  paneViews() { return this.views; }
  updateAllViews() {}
  setColor(color) { this.color = color; this.request?.(); }
  draw(target) {
    if (!this.chart || !this.color) return;
    const x = this.chart.timeScale().timeToCoordinate(this.position);
    if (x === null || x === undefined) return;
    target.useMediaCoordinateSpace(({ context, mediaSize }) => {
      context.save();
      context.strokeStyle = this.color; context.globalAlpha = 0.75; context.lineWidth = 2;
      context.beginPath(); context.moveTo(x, 0); context.lineTo(x, mediaSize.height); context.stroke();
      context.restore();
    });
  }
}

function element(name, className, attributes = {}) {
  const node = document.createElement(name);
  if (className) node.className = className;
  Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, String(value)));
  return node;
}

// The horizontal coordinate is the sample's ORDINAL, never its calendar time: each sample
// owns one position, so no sample is collapsed or dropped and an IS to OOS gap is not
// stretched or hidden. The ordering is explicit and total: timestamp, then phase (IS
// before OOS), then the sample's own order in its run, so overlapping windows and repeated
// timestamps never collide. Samples whose timestamp cannot be parsed have no place in a
// chronological order and stay out of the drawing (as before).
function buildSegments(runs, combined, phase, timeValue) {
  const segments = runs.map((run, index) => {
    const segment = { run, index, phase: combined ? (index ? "oos" : "is") : phase, label: run?.label || "Ejecución registrada", samples: readSamples(run), entries: [] };
    segment.entries = segment.samples.map((point, order) => ({ segment, point, order, ms: timeValue(point) }))
      .filter((entry) => Number.isFinite(entry.ms));
    return segment;
  });
  const ordered = segments.flatMap((segment) => segment.entries)
    .sort((a, b) => a.ms - b.ms || a.segment.index - b.segment.index || a.order - b.order);
  ordered.forEach((entry, index) => { entry.ordinal = index + 1; });
  segments.forEach((segment) => segment.entries.sort((a, b) => a.ordinal - b.ordinal));
  return { segments, ordered, byOrdinal: new Map(ordered.map((entry) => [entry.ordinal, entry])) };
}
const seriesData = (segment, field) => segment.entries.map((entry) => Number.isFinite(entry.point[field]) ? { time: entry.ordinal, value: entry.point[field] } : { time: entry.ordinal });

function renderLightweight(container, runs, { combined = false, phase = "is", currencyLabel = "divisa no documentada", clockLabel = "reloj no documentado", dateFormatter = reportedCalendarDate, reportedCalendar = true } = {}) {
  if (!container) return null;
  container._chartDispose?.();
  container._chartObserver?.disconnect();
  const timeValue = (sample) => time(sample, reportedCalendar);
  const { segments, ordered, byOrdinal } = buildSegments(runs, combined, phase, timeValue);
  if (segments.some((segment) => !segment.samples.length)) {
    unavailable(container, combined ? "La comparación requiere ambas series persistidas; no se fabrica una curva combinada." : runs[0]?.balance?.unavailable_reason); return null;
  }
  if (segments.some((segment) => !segment.entries.length)) { unavailable(container); return null; }
  const baselineLabel = baselineLabelFor(runs);
  const doc = container.ownerDocument;
  // Only drawn samples (a readable date) are counted; the rest are declared, never dated.
  const total = segments.reduce((sum, segment) => sum + segment.entries.length, 0);
  const excluded = segments.reduce((sum, segment) => sum + segment.samples.length - segment.entries.length, 0);
  const excludedNote = excludedSamplesNote(excluded, ["dibujo", "resumen"]);

  container.replaceChildren(); container.classList.add("chart-stack");
  const heading = element("div", "chart-heading");
  const titles = element("div", "chart-pane-titles");
  const balanceTitle = element("p", "chart-pane-title");
  balanceTitle.textContent = `Balance realizado · ${currencyLabel} · línea fina continua: ${baselineLabel}${combined ? " · barra vertical: inicio OOS" : ""}`;
  const drawdownTitle = element("p", "chart-pane-title drawdown-label");
  drawdownTitle.textContent = `Drawdown monetario · ${currencyLabel} · cero: línea fina continua · propio de cada ejecución`;
  // Plain text: the library spaces points by position, so the axis must say so.
  const axisNote = element("p", "chart-axis-note");
  axisNote.textContent = `Eje horizontal: una posición por muestra registrada: ${axisPositions(runs)}; no es proporcional al tiempo calendario.${excludedNote ? ` ${excludedNote}.` : ""}`;
  const guide = element("details", "chart-reading-guide");
  const guideLabel = element("summary");
  guideLabel.textContent = "Cómo leer el gráfico";
  guide.append(guideLabel, balanceTitle, drawdownTitle);
  titles.append(guide);
  // Missing evidence is a warning, not optional reading guidance.
  (excludedNote ? titles : guide).append(axisNote);
  const reset = element("button", "chart-reset", { type: "button" });
  reset.textContent = "Restablecer zoom";
  heading.append(titles, reset);
  const frame = element("div", "chart-frame", {
    role: "img", tabindex: 0, "data-phase": segments.map((segment) => segment.phase).join(" "),
    "aria-label": `${segments.map((segment) => segment.label).join(" y ")}: balance realizado; flechas para inspeccionar muestras, inicio y fin para saltar; ${segments.map((segment) => segment.phase.toUpperCase()).join(" y ")}; ${currencyLabel}; ${clockLabel}; línea fina continua: ${baselineLabel}${combined ? "; barra vertical: inicio OOS" : ""}; eje horizontal: una posición por muestra registrada (${axisPositions(runs)}), no proporcional al tiempo calendario; ${total} muestras${excludedNote ? `; ${excludedNote}` : ""}`,
  });
  const tip = element("div", "chart-floating-tip", { "aria-hidden": "true" }); tip.hidden = true;
  const output = element("output", "chart-tooltip chart-readout", { "aria-live": "polite" }); output.hidden = true;
  const summary = element("p", "visually-hidden chart-data-summary");
  summary.textContent = segments.map((segment) => {
    const first = segment.entries[0].point; const last = segment.entries.at(-1).point;
    const deepest = minOf(segment.entries.map((entry) => entry.point.drawdown).filter(Number.isFinite));
    return `${segment.label}: primera muestra ${dateFormatter(first.time_utc)}, última muestra ${dateFormatter(last.time_utc)}; último balance conservado ${measure(last.balance, currencyLabel)}; drawdown monetario más profundo entre las muestras ${Number.isFinite(deepest) ? measure(deepest, currencyLabel) : "no disponible"}.`;
  }).join(" ") + (excludedNote ? ` ${excludedNote}.` : "");
  // The library's license asks for its notice plus a link to tradingview.com; the notice
  // keeps the wording of the vendored file's header, only the lead-in is Spanish.
  const attribution = element("p", "chart-attribution");
  const attributionLink = element("a", "", { href: "https://www.tradingview.com/", target: "_blank", rel: "noopener noreferrer" });
  attributionLink.textContent = "TradingView Lightweight Charts™";
  attribution.append("Inspeccione con puntero, toque o teclado · ", clockLabel, ". Balance realizado, no equity flotante. · Gráficos: ", attributionLink, " Copyright (c) 2026 TradingView, Inc.");
  container.append(heading, frame, output, attribution, summary);

  const state = { chart: null, series: [], lines: [], markers: null, markerTime: null, boundaries: [], observer: null };
  // The chart's "time" is the ordinal; both labels map it back to that sample's real timestamp.
  // HH:MM is read from the sample's own timestamp text, the same reading the readout prints; no timezone conversion.
  const clockMinutes = (value) => { const match = typeof value === "string" && value.match(/^\d{4}-\d{2}-\d{2}[ T](\d{2}):(\d{2})/); return match ? `${match[1]}:${match[2]}` : ""; };
  const tickLabel = (value) => {
    const entry = byOrdinal.get(value);
    if (!entry) return "";
    const stamp = entry.point.time_utc;
    const date = dateFormatter(stamp);
    const minutes = clockMinutes(stamp);
    const narrow = frame.clientWidth > 0 && frame.clientWidth < 480;
    return minutes && !narrow ? `${date} ${minutes}` : date;
  };
  const crosshairLabel = (value) => { const entry = byOrdinal.get(value); return entry ? `${dateFormatter(entry.point.time_utc)} · ${entry.point.time_utc} ${clockLabel}` : ""; };
  const colorsNow = () => readColors(doc);
  const markerColor = (colors) => colors.heading ?? colors.text ?? colors.axis;
  const markerList = (colors) => markerColor(colors) && state.markerTime !== null
    ? [{ time: state.markerTime, position: "aboveBar", shape: "arrowDown", color: markerColor(colors), text: "Inicio OOS" }] : [];
  const fontFamily = doc.defaultView?.getComputedStyle?.(container)?.fontFamily;

  function compose() {
    const { LineStyle, AreaSeries } = factory;
    const colors = colorsNow();
    const theme = themeOptions(colors, fontFamily, LineStyle);
    const chart = factory.createChart(frame, {
      autoSize: true,
      ...theme,
      // The library's logo injects a <style> element that the page's style-src policy
      // blocks, so attribution is a plain link under the chart instead (see below).
      layout: { ...theme.layout, attributionLogo: false },
      timeScale: { ...theme.timeScale, timeVisible: false, secondsVisible: false, fixLeftEdge: true, fixRightEdge: true, rightOffset: 0, tickMarkMaxCharacterLength: 16, tickMarkFormatter: (value) => tickLabel(value) },
      localization: { locale: "es-ES", priceFormatter: (value) => formatSpanishNumber(value), timeFormatter: (value) => crosshairLabel(value) },
      handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: true, axisDoubleClickReset: true },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      kineticScroll: { mouse: false, touch: false },
    });
    state.chart = chart;
    const base = { priceLineVisible: false, lastValueVisible: false, lineWidth: 3, crosshairMarkerRadius: 5, priceFormat: { type: "custom", minMove: 0.01, formatter: (value) => formatSpanishNumber(value) } };
    const addSeries = (segment, role, paneIndex, extra) => {
      const entry = { segment, role, build: (palette) => seriesColors(role, segment.phase, palette, LineStyle) };
      entry.series = chart.addSeries(AreaSeries, { ...base, ...extra, ...entry.build(colors) }, paneIndex);
      entry.series.setData(seriesData(segment, role));
      state.series.push(entry);
      return entry;
    };
    segments.forEach((segment, index) => {
      const capital = segment.run.capital?.initial;
      const entry = addSeries(segment, "balance", 0, { autoscaleInfoProvider: Number.isFinite(capital) ? rangeIncluding([capital]) : undefined });
      if (Number.isFinite(capital)) {
        // Two phases that share a capital draw one label; the second line stays as the reference.
        const repeated = index > 0 && capital === segments[0].run.capital?.initial && isDerived(segment.run) === isDerived(segments[0].run);
        const line = entry.series.createPriceLine(compact({ price: capital, color: colors.axis, lineWidth: 1, lineStyle: LineStyle.Solid, axisLabelVisible: !repeated, title: repeated ? "" : isDerived(segment.run) ? "Primer balance conservado (derivado)" : "Capital inicial" }));
        state.lines.push(line);
      }
    });
    segments.forEach((segment, index) => {
      const entry = addSeries(segment, "drawdown", 1, { invertFilledArea: true, lineWidth: 2, autoscaleInfoProvider: rangeIncluding([-1, 0]) });
      if (!index) state.lines.push(entry.series.createPriceLine(compact({ price: 0, color: colors.axis, lineWidth: 1, lineStyle: LineStyle.Solid, axisLabelVisible: false, title: "" })));
    });
    // Zero is the top of the drawdown pane, so it should sit at the top edge, not under the default margin.
    chart.priceScale("right", 1).applyOptions({ scaleMargins: { top: 0.04, bottom: 0.08 } });
    if (combined) {
      const oosEntries = state.series.filter((entry) => entry.segment === segments[1]);
      state.markerTime = segments[1].entries[0].ordinal;
      const balanceEntry = oosEntries.find((entry) => entry.role === "balance");
      if (factory.createSeriesMarkers) state.markers = factory.createSeriesMarkers(balanceEntry.series, markerList(colors));
      oosEntries.forEach((entry) => {
        const boundary = new BoundaryLine(state.markerTime, markerColor(colors));
        entry.series.attachPrimitive(boundary);
        state.boundaries.push(boundary);
      });
    }
    chart.timeScale().fitContent();
    return chart;
  }

  let mode = null;
  function applyHeights(force = false) {
    const width = frame.clientWidth || container.clientWidth;
    const next = width > 0 && width < COMPACT_BELOW ? "compact" : "regular";
    if (!force && next === mode) return;
    mode = next;
    const heights = HEIGHTS[next];
    frame.style.setProperty("--chart-height", `${heights.balance + heights.drawdown + FRAME_CHROME}px`);
    // Stretch factors, not setHeight(): they are relative weights, so the 320:150 split holds
    // whatever the frame measures when the call happens (setHeight before the first layout
    // pass measured as an even split in a real browser).
    const panes = state.chart.panes();
    panes[0]?.setStretchFactor(heights.balance); panes[1]?.setStretchFactor(heights.drawdown);
  }

  let chart = null;
  try {
    if (factory) {
      chart = compose();
      applyHeights(true);
    }
  } catch {
    // A canvas-less or failing environment must still leave the data readable.
    try { state.chart?.remove(); } catch { /* the partial chart is discarded either way */ }
    chart = null; frame.replaceChildren(); frame.style.removeProperty("--chart-height");
    Object.assign(state, { chart: null, series: [], lines: [], markers: null, markerTime: null, boundaries: [] });
  }
  frame.append(tip);
  if (!chart) {
    const fallback = element("p", "unavailable chart-fallback");
    fallback.textContent = "Gráfico interactivo no disponible; se conservan la lectura por teclado y el resumen de datos.";
    container.insertBefore(fallback, frame);
    frame.dataset.chart = "unavailable"; reset.disabled = true;
  }

  // Inspection: one selection model for the crosshair, the click and the keyboard.
  let position = -1;
  let lastPointerType = "mouse";
  let pristine = true;
  const hide = () => { output.hidden = true; tip.hidden = true; };
  const placeTip = (point, entry) => {
    let x = point?.x; let y = point?.y;
    if (!Number.isFinite(x) || !Number.isFinite(y)) {
      const own = state.series.find((candidate) => candidate.segment === entry.segment && candidate.role === "balance");
      x = chart?.timeScale().timeToCoordinate(entry.ordinal); y = own?.series.priceToCoordinate?.(entry.point.balance);
    }
    const width = frame.clientWidth || container.clientWidth || DEFAULT_WIDTH;
    tip.style.setProperty("--tip-x", `${clampTooltip((Number.isFinite(x) ? x : 0) + 14, Math.min(220, width), width)}px`);
    tip.style.setProperty("--tip-y", `${Math.max(0, (Number.isFinite(y) ? y : 0) - 8)}px`);
  };
  const update = (entry, point = null) => {
    if (!entry) { hide(); return; }
    position = ordered.indexOf(entry);
    const { point: sample, segment } = entry;
    output.dataset.sampleTime = sample.time_utc;
    output.textContent = `${segment.label} · ${dateFormatter(sample.time_utc)} · ${sample.time_utc} ${clockLabel} · Balance realizado: ${measure(sample.balance, currencyLabel)} · Drawdown monetario: ${measure(sample.drawdown, currencyLabel)}`;
    output.hidden = false;
    tip.replaceChildren(...[segment.label, dateFormatter(sample.time_utc), `Balance realizado: ${measure(sample.balance, currencyLabel)}`, `Drawdown monetario: ${measure(sample.drawdown, currencyLabel)}`].map((line) => {
      const row = element("span"); row.textContent = line; return row;
    }));
    tip.hidden = !chart; if (chart) placeTip(point, entry);
  };
  const moveCrosshairTo = (entry) => {
    const own = state.series.find((candidate) => candidate.segment === entry.segment && candidate.role === "balance");
    if (chart && own && Number.isFinite(entry.point.balance)) chart.setCrosshairPosition(entry.point.balance, entry.ordinal, own.series);
  };
  if (chart) {
    chart.subscribeCrosshairMove((param) => {
      if (typeof param.time !== "number") {
        // A touch selection survives the finger lifting, as it did on the SVG chart.
        if (lastPointerType !== "touch") hide();
        return;
      }
      update(byOrdinal.get(param.time) ?? null, param.point);
    });
    chart.subscribeClick((param) => {
      const entry = typeof param.time === "number" ? byOrdinal.get(param.time) : null;
      if (entry) update(entry, param.point);
    });
    // The first layout pass settles the real width; until the reader zooms or pans, keep fitting.
    chart.timeScale().subscribeSizeChange(() => { applyHeights(); if (pristine) chart.timeScale().fitContent(); });
    frame.addEventListener("wheel", () => { pristine = false; }, { passive: true });
    reset.addEventListener("click", () => {
      pristine = true;
      chart.timeScale().fitContent();
      state.series.forEach((entry) => entry.series.priceScale().applyOptions({ autoScale: true }));
    });
  }
  frame.addEventListener("pointerdown", (event) => { lastPointerType = event.pointerType || "mouse"; pristine = false; }, true);
  frame.addEventListener("blur", () => { chart?.clearCrosshairPosition(); hide(); });
  frame.addEventListener("keydown", (event) => {
    if (event.key === "Escape") { chart?.clearCrosshairPosition(); hide(); return; }
    let next;
    if (event.key === "Home") next = 0;
    else if (event.key === "End") next = ordered.length - 1;
    else if (event.key === "ArrowRight") next = Math.min(ordered.length - 1, position + 1);
    else if (event.key === "ArrowLeft") next = Math.max(0, position - 1);
    else return;
    event.preventDefault();
    update(ordered[next]); moveCrosshairTo(ordered[next]);
  });

  // Theme: re-apply colors when html[data-theme] flips; the data is never set again.
  const dispose = () => {
    state.observer?.disconnect(); state.observer = null;
    try { state.chart?.remove(); } catch { /* already gone */ }
    if (container._chartDispose === dispose) container._chartDispose = null;
  };
  if (chart) {
    const Observer = doc.defaultView?.MutationObserver;
    const applyTheme = () => {
      const colors = colorsNow();
      chart.applyOptions(themeOptions(colors, fontFamily, factory.LineStyle));
      state.series.forEach((entry) => entry.series.applyOptions(entry.build(colors)));
      state.lines.forEach((line) => line.applyOptions(compact({ color: colors.axis })));
      state.markers?.setMarkers(markerList(colors));
      state.boundaries.forEach((boundary) => boundary.setColor(markerColor(colors)));
    };
    if (Observer) {
      state.observer = new Observer(() => { if (!container.isConnected) { dispose(); return; } applyTheme(); });
      state.observer.observe(doc.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    }
    container._chartDispose = dispose;
  }
  return { chart, frame, tooltip: output, reset };
}

// Releases every live chart under `root` (and `root` itself) before the host's markup is replaced.
export function disposeCharts(root) {
  if (!root) return;
  const hosts = [root, ...(root.querySelectorAll ? root.querySelectorAll("*") : [])];
  hosts.forEach((element) => { if (typeof element._chartDispose === "function") element._chartDispose(); });
}

export function renderRunChart(container, run, options = {}) { return renderLightweight(container, [run], options); }
export function renderMiniChart(container, run, options = {}) { return render(container, run, options); }
export function renderCombinedChart(container, selected, final, options = {}) { return renderLightweight(container, [selected, final], { ...options, combined: true }); }
export { reportedCalendarDate, reportedCalendarInstant };
