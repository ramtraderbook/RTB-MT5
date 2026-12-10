import { formatSpanishDate, formatSpanishNumber as formatNumber } from './format.mjs';
import * as vendor from './vendor-lightweight-charts.mjs';
import { buildSample, longestStagnation, stagnationPeriods, parseLedgerTime, linearRegression } from './trade-ledger.mjs';

const formatSpanishNumber = (...args) => formatNumber(...args).replace(/^-0(?=,0+$|$)/, '0');

// A pane primitive keeps bands aligned with the chart while it is scrolled or resized.
function band(chart, range, color, label, ink, font, bottom) {
  return { paneViews: () => [{ zOrder: () => 'bottom', renderer: () => ({ draw(target) {
    if (!range()) return;
    const [start, end] = range();
    const scale = chart.timeScale();
    const x1 = scale.timeToCoordinate(start), x2 = scale.timeToCoordinate(end);
    if (x1 == null || x2 == null) return;
    target.useMediaCoordinateSpace(({ context, mediaSize }) => {
      const left = Math.min(x1, x2), width = Math.max(2, Math.abs(x2 - x1));
      context.fillStyle = color; context.fillRect(left, 0, width, mediaSize.height);
      if (width > 45) { context.fillStyle = ink(); context.font = `11px ${font()}`; context.fillText(label, left + 6, mediaSize.height - bottom); }
    });
  } }) }] };
}

export function mountEquityChart(container, payload, { chartLib = vendor } = {}) {
  const doc = container.ownerDocument;
  const root = doc.createElement('section'); root.className = 'equity-chart';
  const header = doc.createElement('header'); header.className = 'equity-chart__header';
  const title = doc.createElement('div');
  const heading = doc.createElement('h2'); heading.textContent = 'Curva de capital'; title.append(heading);
  const context = doc.createElement('p'); context.className = 'equity-chart__context';
  context.textContent = [payload?.identity?.symbol, payload?.identity?.timeframe].filter(value => typeof value === 'string' && value.trim()).join(' · ') || 'Símbolo y período no disponibles';
  title.append(context); header.append(title);
  const captured = payload?.selected_model4_is?.snapshot?.evidence?.snapshot_created_at_utc;
  if (typeof captured === 'string' && Number.isFinite(parseLedgerTime(captured))) {
    const snapshot = doc.createElement('span'); snapshot.className = 'equity-chart__snapshot';
    snapshot.textContent = `Snapshot IS · ${formatSpanishDate(captured)}`; header.append(snapshot);
  }
  const summary = doc.createElement('div'); summary.className = 'equity-chart__summary'; header.append(summary); root.append(header);
  const controls = doc.createElement('div'); controls.className = 'equity-chart__controls equity-chart__controls--compact'; root.append(controls);
  const chartWrap = doc.createElement('div'); chartWrap.className = 'equity-chart__chart';
  const frame = doc.createElement('div'); frame.className = 'equity-chart__frame'; frame.tabIndex = 0; frame.setAttribute('role', 'region'); frame.setAttribute('aria-label', 'Curva de capital; use las flechas para explorar los puntos'); chartWrap.append(frame);
  const empty = doc.createElement('div'); empty.className = 'equity-chart__empty'; empty.hidden = true; chartWrap.append(empty);
  const announcement = doc.createElement('div'); announcement.className = 'equity-chart__announcement'; announcement.setAttribute('aria-live', 'polite'); chartWrap.append(announcement);
  const legend = doc.createElement('div'); legend.className = 'equity-chart__legend'; chartWrap.append(legend);
  const paneTitle = doc.createElement('div'); paneTitle.className = 'equity-chart__pane-title'; chartWrap.append(paneTitle);
  const pnlTitle = doc.createElement('div'); pnlTitle.className = 'equity-chart__pane-title equity-chart__pnl-title'; chartWrap.append(pnlTitle);
  const workspace = doc.createElement('div'); workspace.className = 'equity-chart__workspace';
  const panel = doc.createElement('aside'); panel.className = 'equity-chart__panel';
  const panelHeading = doc.createElement('h3'); panelHeading.textContent = 'Ventana de datos';
  const panelData = doc.createElement('div'); panelData.className = 'equity-chart__panel-data';
  const rangeHeading = doc.createElement('h3'); rangeHeading.textContent = 'Rango visible';
  const disclosure = doc.createElement('p'); disclosure.textContent = 'Derivado para visualización';
  const rangeData = doc.createElement('dl'); rangeData.className = 'equity-chart__range'; rangeData.textContent = 'No disponible';
  const stagnations = doc.createElement('div'); stagnations.className = 'equity-chart__stagnations';
  const rulerPanel = doc.createElement('div'); rulerPanel.className = 'equity-chart__ruler-panel';
  const rulerOverlay = doc.createElement('div'); rulerOverlay.className = 'equity-chart__ruler-overlay'; rulerOverlay.hidden = true; chartWrap.append(rulerOverlay);
  panel.append(panelHeading, panelData, rangeHeading, disclosure, rangeData, stagnations, rulerPanel);
  const rail = doc.createElement('nav'); rail.className = 'equity-chart__rail'; rail.setAttribute('aria-label', 'Herramientas del gráfico');
  const tool = (label, icon, title) => { const button = doc.createElement('button'); button.type = 'button'; button.textContent = icon; button.setAttribute('aria-label', label); button.title = title; rail.append(button); return button; };
  const move = tool('Mover', '✥', 'Mover · arrastra el eje para ajustar la escala'); move.setAttribute('aria-pressed', 'true');
  const auto = doc.createElement('button'); auto.type = 'button'; auto.className = 'equity-chart__auto'; auto.textContent = 'Auto'; auto.setAttribute('aria-label', 'Auto'); auto.title = 'Restaurar escala automática'; auto.hidden = true; chartWrap.append(auto);
  const ruler = tool('Regla', '⌁', 'Regla (R)'); ruler.setAttribute('aria-pressed', 'false');
  const reset = tool('Restablecer', '↺', 'Restablecer zoom'); reset.className = 'equity-chart__reset';
  const png = tool('PNG', '⇩', 'Exportar PNG');
  const fullscreen = tool('Pantalla completa', '⛶', 'Pantalla completa (F)');
  workspace.append(rail, chartWrap, panel); root.append(workspace);
  const foot = doc.createElement('div'); foot.className = 'equity-chart__foot';
  const balanceKey = doc.createElement('span'); balanceKey.className = 'equity-chart__balance-key'; balanceKey.textContent = 'Balance';
  const oos = doc.createElement('span'); oos.className = 'equity-chart__oos'; oos.textContent = 'OOS';
  const stagnantKey = doc.createElement('span'); stagnantKey.className = 'equity-chart__stagnant-key'; stagnantKey.textContent = 'Estancamiento';
  const trendKey = doc.createElement('span'); trendKey.className = 'equity-chart__trend-key'; trendKey.textContent = 'Tendencia';
  const clocks = [payload?.selected_model4_is?.trade_ledger?.clock, payload?.final_oos?.trade_ledger?.clock].filter(Boolean);
  const clockLabel = clocks.includes('broker_server_naive_unknown_offset')
    ? 'reloj del servidor del tester/bróker; desfase desconocido'
    : clocks.length && clocks.every(clock => clock === 'utc') ? 'UTC' : 'reloj no documentado';
  foot.append(`Balance realizado de operaciones cerradas, sin capital flotante · ${clockLabel} · `);
  const link = doc.createElement('a'); link.href = 'https://www.tradingview.com/'; link.target = '_blank'; link.rel = 'noopener noreferrer'; link.textContent = 'TradingView Lightweight Charts™'; foot.append(link, ' Copyright (c) 2026 TradingView, Inc.'); root.append(foot);
  const details = doc.createElement('div'); details.className = 'equity-chart__details'; root.append(details); container.append(root);
  const state = { sample: 'complete', direction: 'all', axis: 'time', drawdown: 'money', drawdownStyle: 'line', stagnation: 'off', trend: 'off', hwm: 'off' };
  const groups = [
    ['Muestra', 'sample', [['Completa', 'complete'], ['IS', 'is'], ['OOS', 'oos']]],
    ['Dirección', 'direction', [['Todas', 'all'], ['Largos', 'long'], ['Cortos', 'short']]],
    ['Eje X', 'axis', [['Tiempo', 'time'], ['N.º operación', 'index']]],
    ['Drawdown', 'drawdown', [['Dinero', 'money'], ['%', 'percent'], ['Off', 'off']]],
    ['Tipo DD', 'drawdownStyle', [['Línea', 'line'], ['Barras', 'bars']]],
    ['Estancamiento', 'stagnation', [['No', 'off'], ['Máximo', 'max'], ['Top 3', 'top3'], ['Top 5', 'top5'], ['Todos', 'all']]],
    ['Tendencia', 'trend', [['No', 'off'], ['Sí', 'on']]],
    ['Máx. histórico', 'hwm', [['No', 'off'], ['Sí', 'on']]],
  ];
  const listeners = [];
  const row = doc.createElement('div'); row.className = 'equity-chart__control-row'; controls.append(row);
  for (const [label, key, choices] of groups) {
    const group = doc.createElement('div'); group.className = 'equity-chart__group'; group.setAttribute('role', 'group'); group.setAttribute('aria-label', label);
    if (key === 'hwm') group.title = 'High-water mark: máximo balance alcanzado hasta cada punto (balance − drawdown). Derivado para visualización.';
    const title = doc.createElement('span'); title.textContent = label; group.append(title);
    const select = doc.createElement('select'); select.setAttribute('aria-label', label); select.dataset.key = key;
    for (const [text, value] of choices) { const option = doc.createElement('option'); option.textContent = text; option.value = value; select.append(option); }
    const handler = () => { const changed = state[key] !== select.value; state[key] = select.value; render(changed && ['sample', 'direction', 'axis'].includes(key)); };
    select.addEventListener('change', handler); listeners.push(() => select.removeEventListener('change', handler));
    group.append(select); row.append(group);
  }
  const token = (name, fallback) => doc.defaultView?.getComputedStyle(doc.documentElement).getPropertyValue(name).trim() || fallback;
  let balance, histogram = null, histogramStyle = null, pnl = null, ddMarkers = null, baselineLine = null, baselineValue = null, gridSeries = null, trend = null, hwm = null, oosRange = null, stagnationRanges = [], displayed = [], logicalTimes = [], rangeTrades = [], keyboardIndex = -1, currency = '', trendText = '';
  const chart = chartLib.createChart(frame, { height: 460, handleScale: { axisPressedMouseMove: { price: true, time: true }, axisDoubleClickReset: true }, leftPriceScale: { visible: true }, rightPriceScale: { visible: false }, timeScale: { fixLeftEdge: true, fixRightEdge: true }, layout: { background: { color: token('--surface', '#1a2b3e') }, textColor: token('--text', '#e3ebf3'), attributionLogo: false, panes: { separatorColor: token('--line', '#46505b'), separatorHoverColor: token('--line', '#46505b') } }, grid: { vertLines: { color: token('--grid', '#354658') }, horzLines: { color: token('--grid', '#354658') } }, crosshair: { vertLine: { color: token('--axis', '#aebccc'), labelBackgroundColor: token('--paper', '#142131') }, horzLine: { color: token('--axis', '#aebccc'), labelBackgroundColor: token('--paper', '#142131') } } });
  const updateRange = range => {
    if (!range || !displayed.length || !logicalTimes.length) { rangeData.textContent = 'No disponible'; return; }
    const from = logicalTimes[Math.max(0, Math.ceil(range.from))];
    const to = logicalTimes[Math.min(logicalTimes.length - 1, Math.floor(range.to))];
    if (from == null || to == null || from > to) { rangeData.textContent = 'No disponible'; return; }
    const at = time => displayed.filter(point => timeFor(point) <= time).at(-1);
    const first = at(from), last = at(to);
    if (!first || !last) { rangeData.textContent = 'No disponible'; return; }
    const trades = rangeTrades.filter(point => { const time = state.axis === 'index' ? point.index : Math.floor(parseLedgerTime(point.close_time) / 1000); return time >= from && time <= to; });
    const endpoint = (time, fallback) => {
      const matches = rangeTrades.filter(point => (state.axis === 'index' ? point.index : Math.floor(parseLedgerTime(point.close_time) / 1000)) === time);
      return matches.length === 1 && pnl ? matches[0].balance : fallback.balance;
    };
    const delta = endpoint(to, last) - endpoint(from, first);
    const net = trades.reduce((sum, point) => sum + point.net, 0);
    const signed = value => `${value > 0 ? '+' : ''}${money(value)}`;
    rangeData.replaceChildren();
    const timedTradesUnavailable = state.axis === 'time' && !pnl;
    for (const [label, value] of [['Δ balance', signed(delta)], ['P/L operaciones visibles', timedTradesUnavailable ? 'No disponible' : signed(net)], ['Operaciones', timedTradesUnavailable ? 'No disponible' : formatSpanishNumber(trades.length)], ['Ganadoras', timedTradesUnavailable ? 'No disponible' : formatSpanishNumber(trades.filter(point => point.net > 0).length)]]) {
      const row = doc.createElement('div'), term = doc.createElement('dt'), description = doc.createElement('dd'); term.textContent = label; description.textContent = value; row.append(term, description); rangeData.append(row);
    }
  };
  const axisFormat = (series, value) => { const range = series?.priceScale().getVisibleRange?.(); return formatSpanishNumber(value, range && range.to - range.from >= 100 ? 0 : 2, true); };
  balance = chart.addSeries(chartLib.AreaSeries, { priceScaleId: 'left', lineColor: token('--balance', '#00a8a8'), topColor: 'rgba(0,168,145,0.22)', bottomColor: 'rgba(0,168,145,0.01)', priceLineVisible: true, lastValueVisible: true, priceFormat: { type: 'custom', minMove: 0.01, formatter: value => formatSpanishNumber(value, 2, true), tickmarksFormatter: values => {
    const range = balance?.priceScale().getVisibleRange?.(), last = displayed.at(-1)?.balance;
    const span = values.length > 1 ? Math.max(...values) - Math.min(...values) : 0;
    return values.map(value => range && last != null && Math.abs(value - last) < (range.to - range.from) * 0.05 ? '' : formatSpanishNumber(value, span >= 100 ? 0 : 2, true));
  } } });
  balance.priceScale().applyOptions({ scaleMargins: { top: 0.22, bottom: 0.18 } });
  balance.attachPrimitive({ isOpeningTag: true, paneViews: () => [{ renderer: () => ({ draw(target) {
    if (baselineValue == null) return;
    const y = balance.priceToCoordinate(baselineValue); if (y == null) return;
    target.useMediaCoordinateSpace(({ context, mediaSize }) => {
      if (y < 0 || y > mediaSize.height) return;
      const label = `${formatSpanishNumber(baselineValue, Number.isInteger(baselineValue) ? 0 : 2, true)} · inicio`;
      context.font = `11px ${bandFont()}`; const width = context.measureText(label).width + 8;
      context.fillStyle = token('--axis', '#aebccc'); context.fillRect(0, y - 9, width, 18);
      context.fillStyle = token('--surface', '#1a2b3e'); context.fillText(label, 4, y + 4);
    });
  } }) }] });
  const negativeColors = () => {
    const negative = token('--red', '#da6f54');
    const hex = /^#([\da-f]{2})([\da-f]{2})([\da-f]{2})$/i.exec(negative);
    const fill = hex ? `rgba(${parseInt(hex[1], 16)},${parseInt(hex[2], 16)},${parseInt(hex[3], 16)},0.35)` : 'rgba(218,111,84,0.35)';
    return { negative, fill };
  };
  const currencyFor = phase => {
    const run = payload?.[phase === 'is' ? 'selected_model4_is' : 'final_oos'];
    for (const fact of [run?.currency, run?.snapshot?.context?.currency, run?.receipt_context?.currency]) if (fact?.status === 'available' && typeof fact.value === 'string' && fact.value.trim()) return fact.value.trim();
    return '';
  };
  const money = value => `${formatSpanishNumber(Math.abs(value) < 0.005 ? 0 : value, 2, true)}${currency ? ` ${currency}` : ''}`;
  const dateTime = value => new Intl.DateTimeFormat('es-ES', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'UTC' }).format(new Date(parseLedgerTime(value))).replace('.', '').replace(',', '');
  const describe = point => `${point.index === 0 ? 'Saldo inicial' : state.axis === 'index' ? `Operación #${point.index}` : dateTime(point.close_time)} · Balance: ${money(point.balance)} · Drawdown: ${money(point.drawdown)}${point.drawdownPercent == null ? '' : ` (${formatSpanishNumber(point.drawdownPercent, 2)}%)`}${trendText}`;
  const bandInk = () => token('--heading', '#f1f4f8');
  const bandFont = () => doc.defaultView?.getComputedStyle(container).fontFamily || 'sans-serif';
  balance.attachPrimitive(band(chart, () => oosRange, 'rgba(156,114,222,0.12)', 'OOS', bandInk, bandFont, 8));
  balance.attachPrimitive({ isPhaseDivider: true, paneViews: () => [{ renderer: () => ({ draw(target) {
    if (!oosRange) return;
    const x = chart.timeScale().timeToCoordinate(oosRange[0]);
    if (x == null) return;
    target.useMediaCoordinateSpace(({ context, mediaSize }) => {
      context.save(); context.strokeStyle = token('--comparison', '#9c72de'); context.fillStyle = bandInk();
      context.setLineDash([3, 3]); context.beginPath(); context.moveTo(x, 0); context.lineTo(x, mediaSize.height); context.stroke();
      context.font = `11px ${bandFont()}`; context.fillText('IS | OOS', x + 5, 14); context.restore();
    });
  } }) }] });
  balance.attachPrimitive({ paneViews: () => [{ zOrder: () => 'bottom', renderer: () => ({ draw(target) {
    const scale = chart.timeScale();
    target.useMediaCoordinateSpace(({ context, mediaSize }) => {
      const labels = [];
      for (const { start, end, days, maximum } of stagnationRanges) {
        const x1 = scale.timeToCoordinate(start), x2 = scale.timeToCoordinate(end);
        if (x1 == null || x2 == null) continue;
        const left = Math.min(x1, x2), width = Math.max(2, Math.abs(x2 - x1));
        if (Math.max(x1, x2) < 0 || left > (mediaSize.width ?? Infinity)) continue;
        context.fillStyle = 'rgba(229,174,98,0.12)'; context.fillRect(left, 0, width, mediaSize.height);
        const short = `${formatSpanishNumber(Math.round(days))} d`;
        const label = maximum ? (width > 100 ? `Máx. ${formatSpanishNumber(Math.round(days))} días` : `Máx. ${short}`) : short;
        if (width >= 24) { context.fillStyle = bandInk(); context.font = `${maximum ? 'bold ' : ''}11px ${bandFont()}`; const labelWidth = context.measureText?.(label).width ?? 0; const x = Math.max(0, Math.min(left + 2, (mediaSize.width ?? Infinity) - labelWidth)); if (labels.some(([a, b]) => x < b + 4 && x + labelWidth + 4 > a)) continue; labels.push([x, x + labelWidth]); context.fillText(label, x, mediaSize.height - 23, mediaSize.width); }
      }
    });
  } }) }] });
  const timeFor = point => state.axis === 'index' ? point.index : Math.floor(parseLedgerTime(point.close_time) / 86400000) * 86400;
  const resizePanes = () => { const panes = chart.panes(); if (panes.length > 1) { panes[0].setStretchFactor(65); panes[1].setStretchFactor(panes.length > 2 ? 20 : 35); if (panes[2]) panes[2].setStretchFactor(15); } };
  const placePaneTitle = () => doc.defaultView?.requestAnimationFrame?.(() => {
    if (!root.isConnected) return;
    doc.defaultView.requestAnimationFrame(() => {
      if (!root.isConnected) return;
      const rect = chart.panes()[1]?.getHTMLElement?.()?.getBoundingClientRect();
      if (rect?.height > 0) paneTitle.style.top = `${rect.top - frame.getBoundingClientRect().top + 2}px`;
      const pnlRect = chart.panes()[histogram ? 2 : 1]?.getHTMLElement?.()?.getBoundingClientRect();
      if (pnlRect?.height > 0) pnlTitle.style.top = `${pnlRect.top - frame.getBoundingClientRect().top + 2}px`;
    });
  });
  const restoreAutoScale = () => { chart.panes().forEach((_, i) => { chart.priceScale('left', i).applyOptions({ autoScale: true }); chart.priceScale('right', i).applyOptions({ autoScale: true }); }); auto.hidden = true; };
  let axisDrag = null;
  const axisDown = event => { const rect = frame.getBoundingClientRect(), x = event.clientX - rect.left; if (event.button === 0 && x >= 0 && x <= (chart.priceScale('left', 0).width?.() ?? 0)) axisDrag = event.clientY; };
  const axisMove = event => { if (axisDrag != null && Math.abs(event.clientY - axisDrag) > 2) auto.hidden = false; };
  const axisUp = () => { axisDrag = null; };
  frame.addEventListener('pointerdown', axisDown); doc.addEventListener('pointermove', axisMove); doc.addEventListener('pointerup', axisUp); frame.addEventListener('dblclick', restoreAutoScale);
  listeners.push(() => { frame.removeEventListener('pointerdown', axisDown); doc.removeEventListener('pointermove', axisMove); doc.removeEventListener('pointerup', axisUp); frame.removeEventListener('dblclick', restoreAutoScale); });
  const resetZoom = () => { chart.timeScale().fitContent(); restoreAutoScale(); };
  const zoom = factor => { const scale = chart.timeScale(), range = scale.getVisibleLogicalRange?.(); if (range) { const mid = (range.from + range.to) / 2, half = (range.to - range.from) * factor; scale.setVisibleLogicalRange({ from: mid - half, to: mid + half }); } };
  reset.addEventListener('click', resetZoom); listeners.push(() => reset.removeEventListener('click', resetZoom));
  auto.addEventListener('click', restoreAutoScale); listeners.push(() => auto.removeEventListener('click', restoreAutoScale));
  let rulerActive = false, rulerStart = null, dragging = false;
  const clearRuler = () => { rulerStart = null; dragging = false; rulerOverlay.hidden = true; rulerOverlay.textContent = ''; rulerPanel.replaceChildren(); };
  const setRuler = active => { rulerActive = active; ruler.setAttribute('aria-pressed', String(active)); move.setAttribute('aria-pressed', String(!active)); chart.applyOptions({ handleScroll: !active }); if (!active) clearRuler(); };
  const rulerPoint = event => {
    const rect = frame.getBoundingClientRect();
    const time = chart.timeScale().coordinateToTime(event.clientX - rect.left - (chart.priceScale('left', 0).width?.() ?? 0));
    if (typeof time !== 'number' || !displayed.length) return null;
    return displayed.reduce((best, point) => Math.abs(timeFor(point) - time) < Math.abs(timeFor(best) - time) ? point : best);
  };
  const updateRuler = (point, event) => {
    if (!rulerStart || !point) return;
    const delta = point.balance - rulerStart.balance;
    const percent = rulerStart.balance === 0 ? 'No disponible' : `${formatSpanishNumber(delta / rulerStart.balance * 100, 2)} %`;
    const days = point.index === 0 || rulerStart.index === 0 ? 'duración no disponible' : `${formatSpanishNumber(Math.round(Math.abs(parseLedgerTime(point.close_time) - parseLedgerTime(rulerStart.close_time)) / 86400000))} días`;
    const count = Math.abs(point.index - rulerStart.index);
    const label = `Δ ${money(delta)} · Δ ${percent} · ${days} · ${formatSpanishNumber(count)} operaciones`;
    rulerPanel.textContent = `Regla · derivado para visualización · ${label}`; rulerOverlay.textContent = label; rulerOverlay.hidden = false; announcement.textContent = rulerPanel.textContent;
    const rect = chartWrap.getBoundingClientRect();
    rulerOverlay.style.left = `${Math.max(0, Math.min(event.clientX - rect.left, rect.width - 220))}px`;
    rulerOverlay.style.top = `${Math.max(0, event.clientY - rect.top - 35)}px`;
  };
  const pointerDown = event => { if (!rulerActive || event.button !== 0) return; rulerStart = rulerPoint(event); dragging = !!rulerStart; if (dragging) { event.preventDefault(); frame.setPointerCapture?.(event.pointerId); } };
  const pointerMove = event => { if (dragging) updateRuler(rulerPoint(event), event); };
  const pointerUp = event => { if (dragging) { updateRuler(rulerPoint(event), event); dragging = false; } };
  const toggleRuler = () => setRuler(!rulerActive);
  const activateMove = () => setRuler(false);
  const exportPng = () => { try { const link = doc.createElement('a'); link.download = 'curva-de-capital.png'; link.href = chart.takeScreenshot().toDataURL('image/png'); link.click(); } catch { announcement.textContent = 'Exportación PNG no disponible.'; } };
  const openFullscreen = async () => { try { if (doc.fullscreenElement === workspace) await doc.exitFullscreen(); else { if (!workspace.requestFullscreen) throw new Error('unavailable'); await workspace.requestFullscreen(); } } catch { announcement.textContent = 'Pantalla completa no disponible.'; } };
  const fullscreenChange = () => fullscreen.setAttribute('aria-pressed', String(doc.fullscreenElement === workspace));
  doc.addEventListener('fullscreenchange', fullscreenChange); listeners.push(() => doc.removeEventListener('fullscreenchange', fullscreenChange)); fullscreenChange();
  const visible = () => {
    if (!root.isConnected || root.closest('[hidden]')) return false;
    for (let node = root; node; node = node.parentElement) { const style = doc.defaultView.getComputedStyle(node); if (style.display === 'none' || style.visibility === 'hidden') return false; }
    return true;
  };
  const shortcuts = event => {
    if (!visible() || !root.contains(event.target) || event.target?.closest?.('input, select, textarea, [contenteditable="true"]') || event.ctrlKey || event.altKey || event.metaKey) return;
    const action = { r: toggleRuler, z: () => zoom(0.4), f: openFullscreen }[event.key.toLowerCase()];
    if (action) { event.preventDefault(); action(); }
  };
  doc.addEventListener('keydown', shortcuts); listeners.push(() => doc.removeEventListener('keydown', shortcuts));
  for (const [element, type, handler] of [[ruler, 'click', toggleRuler], [move, 'click', activateMove], [png, 'click', exportPng], [fullscreen, 'click', openFullscreen], [frame, 'pointerdown', pointerDown], [frame, 'pointermove', pointerMove], [frame, 'pointerup', pointerUp], [frame, 'pointercancel', pointerUp]]) { element.addEventListener(type, handler); listeners.push(() => element.removeEventListener(type, handler)); }
  function render(shouldFit = true, preserveRuler = false) {
    if (!preserveRuler) clearRuler();
    const visibleRange = shouldFit ? null : chart.timeScale().getVisibleLogicalRange?.();
    const sample = buildSample(payload, state.sample, state.direction);
    const percentButton = controls.querySelector('select[data-key="drawdown"] option[value="percent"]');
    percentButton.disabled = !sample.available || !!sample.balanceReason || sample.cumulative;
    percentButton.title = sample.available && sample.cumulative ? 'Porcentaje no disponible: falta el saldo inicial.' : '';
    if (percentButton.disabled && state.drawdown === 'percent') state.drawdown = 'money';
    for (const select of controls.querySelectorAll('select[data-key]')) select.value = state[select.dataset.key];
    chart.clearCrosshairPosition(); if (!preserveRuler) announcement.textContent = '';
    details.replaceChildren(); panelData.textContent = 'No disponible'; rangeData.textContent = 'No disponible'; logicalTimes = []; rangeTrades = []; summary.replaceChildren(); stagnations.replaceChildren(); keyboardIndex = -1; oosRange = null; stagnationRanges = []; oos.hidden = true; trendText = '';
    const currencies = state.sample === 'complete' ? [currencyFor('is'), currencyFor('oos')] : [currencyFor(state.sample)];
    currency = currencies.every(item => item && item === currencies[0]) ? currencies[0] : '';
    if (trend) { chart.removeSeries(trend); trend = null; }
    if (hwm) { chart.removeSeries(hwm); hwm = null; }
    if (pnl) { chart.removeSeries(pnl); pnl = null; }
    if (histogram && histogramStyle !== state.drawdownStyle) { chart.removeSeries(histogram); histogram = null; ddMarkers = null; }
    if (baselineLine) { if (balance.removePriceLine) balance.removePriceLine(baselineLine); else baselineLine.applyOptions({ lineVisible: false, axisLabelVisible: false }); baselineLine = null; }
    const currencyMismatch = state.sample === 'complete' && currencies[0] && currencies[1] && currencies[0] !== currencies[1];
    const noData = !sample.available || sample.balanceReason || currencyMismatch || !sample.points.length;
    frame.hidden = !!noData; empty.hidden = !noData; legend.hidden = !!noData; paneTitle.hidden = !!noData || state.drawdown === 'off'; pnlTitle.hidden = true;
    paneTitle.textContent = state.drawdown === 'percent' ? 'Drawdown (%)' : currency ? `Drawdown (${currency})` : 'Drawdown';
    legend.replaceChildren(balanceKey, oos);
    if (noData) {
      baselineValue = null;
      const title = doc.createElement('strong'); title.textContent = sample.available && !sample.balanceReason && !currencyMismatch ? 'Sin operaciones para esta dirección' : 'Curva no disponible';
      const reason = doc.createElement('span'); reason.textContent = currencyMismatch ? 'IS y OOS tienen monedas diferentes.' : sample.reason || sample.balanceReason || 'No hay cierres para mostrar.';
      empty.replaceChildren(title, reason);
      if (state.sample === 'complete') { const hint = doc.createElement('span'); hint.textContent = 'Selecciona IS u OOS'; empty.append(hint); }
      for (const label of ['Balance final', 'Resultado neto', 'Drawdown máx.', 'Estancamiento más largo', 'Operaciones']) { const item = doc.createElement('div'), labelNode = doc.createElement('span'), value = doc.createElement('strong'); labelNode.textContent = label; value.textContent = '—'; item.append(labelNode, value); summary.append(item); }
      displayed = []; balance.setData([]); gridSeries?.setData([]);
      if (histogram && state.drawdown === 'off') { chart.removeSeries(histogram); histogram = null; }
      else if (histogram) histogram.setData([]);
      return;
    }
    const daily = new Map(); let last = -Infinity;
    for (const point of sample.points) {
      const time = timeFor(point); if (time < last) continue;
      const prior = daily.get(time);
      daily.set(time, { ...point, dailyDrawdown: Math.min(prior?.dailyDrawdown ?? 0, point.drawdown), dailyDrawdownPercent: point.drawdownPercent == null ? null : Math.min(prior?.dailyDrawdownPercent ?? 0, point.drawdownPercent) }); last = time;
    }
    displayed = [...daily.values()];
    const baselineTime = state.axis === 'index' ? 0 : timeFor(displayed[0]) - 86400;
    const baseline = { index: 0, close_time: new Date(baselineTime * 1000).toISOString(), balance: sample.baseline, drawdown: 0, drawdownPercent: sample.cumulative || sample.baseline <= 0 ? null : 0, dailyDrawdown: 0, dailyDrawdownPercent: sample.cumulative || sample.baseline <= 0 ? null : 0 };
    displayed.unshift(baseline);
    const data = displayed.map(point => ({ time: timeFor(point), value: point.balance, ...(state.sample === 'complete' ? { lineColor: point.phase === 'oos' ? token('--comparison', '#9c72de') : token('--balance', '#00a8a8') } : {}) })); balance.setData(data);
    baselineValue = sample.cumulative ? null : sample.baseline;
    if (!sample.cumulative) baselineLine = balance.createPriceLine({ price: sample.baseline, title: 'inicio', color: token('--axis', '#aebccc'), lineWidth: 1, lineStyle: chartLib.LineStyle.Dashed, axisLabelVisible: false });
    const maxDrawdown = sample.points.reduce((minimum, point) => Math.min(minimum, point.drawdown), 0);
    const maxPercent = sample.cumulative ? null : sample.points.reduce((minimum, point) => Math.min(minimum, point.drawdownPercent ?? 0), 0);
    const longest = longestStagnation(sample.points, sample.baseline);
    const net = sample.cumulative ? sample.points.reduce((sum, point) => sum + point.net, 0) : displayed.at(-1).balance - sample.baseline;
    const kpis = [['Balance final', money(displayed.at(-1).balance)], ['Resultado neto', `${net > 0 ? '+' : ''}${money(net)}`, `equity-chart__net ${net > 0 ? 'sign-positive' : net < 0 ? 'sign-negative' : ''}`], ['Drawdown máx.', `${money(maxDrawdown)}${maxPercent == null ? '' : ` (${formatSpanishNumber(maxPercent, 2)}%)`}`, 'equity-chart__drawdown sign-negative'], ['Estancamiento más largo', longest ? `${formatSpanishNumber(Math.round(longest.days))} días` : 'No disponible'], ['Operaciones', formatSpanishNumber(sample.points.length)]];
    for (const [label, value, className] of kpis) { const item = doc.createElement('div'), title = doc.createElement('span'), number = doc.createElement('strong'); title.textContent = label; number.textContent = value; if (className) number.className = className; item.append(title, number); summary.append(item); }
    let drawdownMarker = [];
    if (state.drawdown === 'off') {
      if (histogram) { chart.removeSeries(histogram); histogram = null; ddMarkers = null; }
    } else {
      if (!histogram) {
        const { negative, fill } = negativeColors();
        histogramStyle = state.drawdownStyle;
        histogram = histogramStyle === 'bars'
          ? chart.addSeries(chartLib.HistogramSeries, { priceScaleId: 'left', color: negative, base: 0, priceLineVisible: false, lastValueVisible: false }, 1)
          : chart.addSeries(chartLib.BaselineSeries, { priceScaleId: 'left', baseValue: { type: 'price', price: 0 }, topFillColor1: 'rgba(0,0,0,0)', topFillColor2: 'rgba(0,0,0,0)', topLineColor: negative, bottomFillColor1: fill, bottomFillColor2: fill, bottomLineColor: negative, lineWidth: 2, priceLineVisible: false, lastValueVisible: false }, 1);
        chart.priceScale('left', 1).applyOptions({ visible: true });
        histogram.priceScale().applyOptions({ scaleMargins: { top: 0.22, bottom: 0.3 } });
        ddMarkers = chartLib.createSeriesMarkers?.(histogram, [], { autoScale: false });
        histogram.createPriceLine({ price: 0, color: token('--line', '#46505b'), lineWidth: 1, lineStyle: chartLib.LineStyle.Solid, axisLabelVisible: false, title: '' });
      }
      histogram.applyOptions({ priceFormat: { type: 'custom', minMove: state.drawdown === 'percent' ? 0.1 : 0.01, formatter: value => state.drawdown === 'percent' ? `${formatSpanishNumber(value, 1)} %` : axisFormat(histogram, value) } });
      histogram.setData(displayed.flatMap(point => {
        const value = state.drawdown === 'percent' ? point.dailyDrawdownPercent : point.dailyDrawdown;
        return value == null ? [] : [{ time: timeFor(point), value }];
      }));
      const ddPoints = displayed.flatMap(point => { const value = state.drawdown === 'percent' ? point.dailyDrawdownPercent : point.dailyDrawdown; return value == null ? [] : [{ time: timeFor(point), value }]; });
      const deepest = ddPoints.length ? ddPoints.reduce((a, b) => b.value < a.value ? b : a) : null;
      drawdownMarker = deepest && deepest.value < 0 ? [{ time: deepest.time, position: 'belowBar', shape: 'circle', color: negativeColors().negative, text: `Máx. ${formatSpanishNumber(deepest.value, state.drawdown === 'percent' ? 1 : 0)}` }] : [];
      resizePanes();
    }
    const pnlTimes = sample.points.map(point => state.axis === 'index' ? point.index : Math.floor(parseLedgerTime(point.close_time) / 1000));
    const pnlAvailable = pnlTimes.every((time, index) => index === 0 || time > pnlTimes[index - 1]);
    if (pnlAvailable) {
      pnl = chart.addSeries(chartLib.HistogramSeries, { priceScaleId: 'right', priceLineVisible: false, lastValueVisible: false }, histogram ? 2 : 1);
      chart.priceScale('right', histogram ? 2 : 1).applyOptions({ visible: true });
      pnl.setData(sample.points.map((point, index) => ({ time: pnlTimes[index], value: point.net, color: point.net >= 0 ? token('--green', '#32ba89') : token('--red', '#da6f54') })));
      pnlTitle.textContent = `P/L por operación${currency ? ` · ${currency}` : ''}`; pnlTitle.hidden = false;
      const label = doc.createElement('span'); label.textContent = 'P/L por operación'; details.append(label);
      resizePanes();
    } else { const note = doc.createElement('span'); note.textContent = 'P/L por operación disponible en eje N.º operación'; details.append(note); }
    if (!gridSeries) gridSeries = chart.addSeries(chartLib.LineSeries, { visible: false, priceScaleId: 'left', lastValueVisible: false, priceLineVisible: false });
    const grid = [];
    if (state.axis === 'time') for (let time = baselineTime; time <= data.at(-1).time; time += 86400) grid.push({ time });
    gridSeries.setData(grid);
    ddMarkers?.setMarkers(drawdownMarker);
    logicalTimes = [...new Set([...grid.map(point => point.time), ...data.map(point => point.time), ...(pnlAvailable ? pnlTimes : [])])].sort((a, b) => a - b);
    rangeTrades = sample.points;
    const oosPoints = displayed.filter(point => point.phase === 'oos');
    if (state.sample === 'complete' && oosPoints.length) { oosRange = [timeFor(oosPoints[0]), timeFor(oosPoints.at(-1))]; oos.hidden = false; }
    if (state.hwm === 'on') {
      hwm = chart.addSeries(chartLib.LineSeries, { title: 'Máx. histórico', priceScaleId: 'left', color: token('--axis', '#aebccc'), lineStyle: chartLib.LineStyle.Dashed, lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }, 0);
      hwm.setData(displayed.map(point => ({ time: timeFor(point), value: point.balance - point.drawdown })));
    }
    if (state.stagnation !== 'off') {
      const ranked = stagnationPeriods(sample.points, sample.baseline).sort((a, b) => b.days - a.days);
      const count = { max: 1, top3: 3, top5: 5, all: ranked.length }[state.stagnation];
      const selected = ranked.slice(0, count);
      const heading = doc.createElement('h3'); heading.textContent = 'Estancamientos';
      const note = doc.createElement('p'); note.textContent = 'derivado para visualización';
      stagnations.append(heading, note);
      const date = value => new Intl.DateTimeFormat('es-ES', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(new Date(parseLedgerTime(value))).replace('.', '');
      selected.forEach((interval, index) => {
        const start = timeFor(interval.start), end = timeFor(interval.end);
        stagnationRanges.push({ start, end, days: interval.days, maximum: index === 0 });
        const button = doc.createElement('button'); button.type = 'button';
        button.textContent = `${index + 1} · ${date(interval.start.close_time)} – ${date(interval.end.close_time)} · ${formatSpanishNumber(Math.round(interval.days))} días`;
        button.addEventListener('click', () => { const padding = state.axis === 'time' ? 86400 : 1; chart.timeScale().setVisibleRange(start < end ? { from: start, to: end } : { from: start - padding, to: end + padding }); });
        stagnations.append(button);
      });
      if (longest) {
        legend.append(stagnantKey);
        const fullDate = value => new Intl.DateTimeFormat('es-ES', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(new Date(parseLedgerTime(value))).replace('.', '');
        const p = doc.createElement('span'); p.textContent = `Estancamiento más largo: ${formatSpanishNumber(Math.round(longest.days))} días (${fullDate(longest.start.close_time)} → ${fullDate(longest.end.close_time)})`; details.append(p);
      } else { const p = doc.createElement('span'); p.textContent = 'Sin período de estancamiento disponible.'; details.append(p); }
    }
    if (state.trend === 'on') {
      const start = timeFor(displayed[0]);
      const coordinates = displayed.map(point => state.axis === 'index' ? point.index : (timeFor(point) - start) / (86400 * 30.4375));
      const fit = linearRegression(displayed.slice(1).map(point => point.balance), coordinates.slice(1));
      if (fit) {
        trend = chart.addSeries(chartLib.LineSeries, { priceScaleId: 'left', color: token('--axis', '#aebccc'), lineStyle: chartLib.LineStyle.Dashed, lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }, 0);
        trend.setData(data.map((point, index) => ({ time: point.time, value: fit.intercept + fit.slope * coordinates[index] })) );
        legend.append(trendKey);
        const slope = fit.slope;
        trendText = ` · Tendencia: ${slope == null ? 'No disponible' : `${slope >= 0 ? '+' : ''}${money(slope)}/${state.axis === 'index' ? 'operación' : 'mes'}`} · R² ${formatSpanishNumber(fit.rSquared, 2)}`;
        const trendDetail = doc.createElement('span'); trendDetail.textContent = trendText.slice(3); details.append(trendDetail);
      }
    }
    if (sample.cumulative) { const p = doc.createElement('span'); p.textContent = 'Saldo inicial no disponible: drawdown porcentual no disponible.'; details.append(p); }
    if (sample.reconstructed) { const p = doc.createElement('span'); p.textContent = 'Balance reconstruido a partir del resultado neto de la dirección seleccionada.'; details.append(p); }
    if (sample.fifoAssumed) { const p = doc.createElement('span'); p.textContent = 'La atribución de algunas operaciones supone FIFO.'; details.append(p); }
    if (sample.sharedServerClock) { const p = doc.createElement('span'); p.textContent = 'IS y OOS combinados sobre reloj del servidor del bróker; desfase UTC desconocido.'; details.append(p); }
    if (state.axis === 'time') { const p = doc.createElement('span'); p.textContent = 'Eje Tiempo: un punto por día (balance al último cierre; drawdown = peor del día)'; details.append(p); }
    const month = new Intl.DateTimeFormat('es', { month: 'short', year: 'numeric', timeZone: 'UTC' });
    const indexLabel = time => time === 0 ? 'Saldo inicial' : `#${time}`;
    chart.applyOptions({ timeScale: { fixLeftEdge: true, fixRightEdge: true, tickMarkFormatter: state.axis === 'index' ? time => time === 0 ? '' : indexLabel(time) : time => time === baselineTime ? '' : month.format(new Date(time * 1000)).replace('.', '') }, localization: { timeFormatter: state.axis === 'index' ? indexLabel : time => time === baselineTime ? 'Saldo inicial' : new Date(time * 1000).toISOString().slice(0, 10) } });
    updatePanel(displayed.at(-1));
    if (shouldFit) chart.timeScale().fitContent(); else if (visibleRange) chart.timeScale().setVisibleLogicalRange(visibleRange);
    updateRange(chart.timeScale().getVisibleLogicalRange?.());
    if (histogram || pnl) placePaneTitle();
  }
  function updatePanel(point, tradePoint = point) {
    if (!point) { panelData.textContent = 'No disponible'; return; }
    const baseline = displayed[0].balance;
    panelData.replaceChildren();
    const signed = value => `${value > 0 ? '+' : ''}${money(value)}`;
    const pointRows = [[point.index === 0 ? 'Punto' : 'Fecha', point.index === 0 ? 'Saldo inicial' : dateTime(point.close_time)], ['Balance', money(point.balance)], ['Δ vs inicio', signed(point.balance - baseline), point.balance - baseline], ['Drawdown', `${money(point.drawdown)}${point.drawdownPercent == null ? '' : ` (${formatSpanishNumber(point.drawdownPercent === 0 ? 0 : point.drawdownPercent, 2)} %)`}`], ['Dist. máx. histórico', money(-point.drawdown)]];
    const tradeRows = tradePoint?.index ? [['Cierre', dateTime(tradePoint.close_time)], ['Operación #', String(tradePoint.index)], ['P/L operación', signed(tradePoint.net), tradePoint.net], ['Balance tras la operación', money(tradePoint.balance)]] : [];
    for (const [heading, rows] of [['Punto del gráfico', pointRows], ['Operación', tradeRows]]) {
      const group = doc.createElement('section'); group.className = 'equity-chart__panel-group'; group.setAttribute('aria-label', heading);
      const title = doc.createElement('h4'); title.textContent = heading; group.append(title);
      if (!rows.length) { const unavailable = doc.createElement('p'); unavailable.textContent = 'No disponible'; group.append(unavailable); }
      for (const [label, value, sign] of rows) {
        const row = doc.createElement('div'), name = doc.createElement('span'), amount = doc.createElement('strong'); name.textContent = label; amount.textContent = value; if (sign > 0) amount.className = 'sign-positive'; else if (sign < 0) amount.className = 'sign-negative'; row.append(name, amount); group.append(row);
      }
      panelData.append(group);
    }
  }
  const crosshair = event => {
    let point, tradePoint;
    if (event.time == null) point = tradePoint = displayed.at(-1);
    else {
      const matches = rangeTrades.filter(item => (state.axis === 'index' ? item.index : Math.floor(parseLedgerTime(item.close_time) / 1000)) === event.time);
      tradePoint = matches.length === 1 && pnl ? matches[0] : null;
      const day = state.axis === 'time' && tradePoint ? timeFor(tradePoint) : event.time;
      point = displayed.find(item => timeFor(item) === day);
      if (!tradePoint) tradePoint = point;
    }
    updatePanel(point, tradePoint);
  };
  const onKey = event => {
    if (!visible() || frame.hidden || event.target?.closest?.('input, select, textarea, [contenteditable="true"]')) return;
    if (event.key === 'Escape') { clearRuler(); return; }
    if (event.key === 'Enter' && rulerActive && keyboardIndex >= 0) {
      const point = displayed[keyboardIndex];
      if (!rulerStart) { rulerStart = point; announcement.textContent = `Inicio de regla · ${describe(point)}`; }
      else { const rect = chartWrap.getBoundingClientRect(); updateRuler(point, { clientX: rect.left, clientY: rect.top }); rulerStart = null; }
      event.preventDefault(); return;
    }
    if (['+', '=', '-'].includes(event.key)) {
      zoom(event.key === '-' ? 0.6 : 0.4); event.preventDefault();
      return;
    }
    if (!['ArrowLeft', 'ArrowRight'].includes(event.key) || !displayed.length) return;
    event.preventDefault(); keyboardIndex = Math.max(0, Math.min(displayed.length - 1, keyboardIndex + (event.key === 'ArrowRight' ? 1 : -1)));
    const point = displayed[keyboardIndex];
    chart.setCrosshairPosition(point.balance, timeFor(point), balance);
    updatePanel(point); announcement.textContent = describe(point);
  };
  frame.addEventListener('keydown', onKey); chart.subscribeCrosshairMove(crosshair);
  chart.timeScale().subscribeVisibleLogicalRangeChange?.(updateRange);
  const Observer = doc.defaultView?.ResizeObserver || globalThis.ResizeObserver;
  const observer = Observer ? new Observer(entries => { const { width, height } = entries[0]?.contentRect || {}; if (width > 0 && height > 0) { chart.resize(width, height); resizePanes(); placePaneTitle(); } }) : null;
  const themeObserver = doc.defaultView?.MutationObserver ? new doc.defaultView.MutationObserver(() => {
    chart.applyOptions({ layout: { background: { color: token('--surface', '#1a2b3e') }, textColor: token('--text', '#e3ebf3'), panes: { separatorColor: token('--line', '#46505b'), separatorHoverColor: token('--line', '#46505b') } }, grid: { vertLines: { color: token('--grid', '#354658') }, horzLines: { color: token('--grid', '#354658') } }, crosshair: { vertLine: { color: token('--axis', '#aebccc'), labelBackgroundColor: token('--paper', '#142131') }, horzLine: { color: token('--axis', '#aebccc'), labelBackgroundColor: token('--paper', '#142131') } } });
    balance.applyOptions({ lineColor: token('--balance', '#00a8a8') });
    trend?.applyOptions({ color: token('--axis', '#aebccc') });
    hwm?.applyOptions({ color: token('--axis', '#aebccc') });
    const { negative, fill } = negativeColors();
    if (histogramStyle === 'bars') histogram?.applyOptions({ color: negative });
    else histogram?.applyOptions({ topLineColor: negative, bottomLineColor: negative, bottomFillColor1: fill, bottomFillColor2: fill });
    render(false, true);
  }) : null;
  themeObserver?.observe(doc.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  observer?.observe(frame); render();
  return { dispose() { themeObserver?.disconnect(); observer?.disconnect(); frame.removeEventListener('keydown', onKey); chart.unsubscribeCrosshairMove(crosshair); chart.timeScale().unsubscribeVisibleLogicalRangeChange?.(updateRange); listeners.forEach(remove => remove()); chart.remove(); root.remove(); } };
}
