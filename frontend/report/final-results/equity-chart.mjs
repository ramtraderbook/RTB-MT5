import { formatSpanishDate, formatSpanishNumber } from './format.mjs';
import * as vendor from './vendor-lightweight-charts.mjs';
import { buildSample, longestStagnation, parseLedgerTime, linearRegression } from './trade-ledger.mjs';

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
  const heading = doc.createElement('h2'); heading.textContent = 'Curva de capital'; header.append(heading);
  const summary = doc.createElement('div'); summary.className = 'equity-chart__summary'; header.append(summary); root.append(header);
  const controls = doc.createElement('div'); controls.className = 'equity-chart__controls equity-chart__controls--compact'; root.append(controls);
  const chartWrap = doc.createElement('div'); chartWrap.className = 'equity-chart__chart';
  const frame = doc.createElement('div'); frame.className = 'equity-chart__frame'; frame.tabIndex = 0; frame.setAttribute('role', 'region'); frame.setAttribute('aria-label', 'Curva de capital; use las flechas para explorar los puntos'); chartWrap.append(frame);
  const empty = doc.createElement('div'); empty.className = 'equity-chart__empty'; empty.hidden = true; chartWrap.append(empty);
  const tooltip = doc.createElement('div'); tooltip.className = 'equity-chart__tooltip'; chartWrap.append(tooltip);
  const announcement = doc.createElement('div'); announcement.className = 'equity-chart__announcement'; announcement.setAttribute('aria-live', 'polite'); chartWrap.append(announcement);
  const legend = doc.createElement('div'); legend.className = 'equity-chart__legend'; chartWrap.append(legend);
  const paneTitle = doc.createElement('div'); paneTitle.className = 'equity-chart__pane-title'; chartWrap.append(paneTitle); root.append(chartWrap);
  const foot = doc.createElement('div'); foot.className = 'equity-chart__foot';
  const balanceKey = doc.createElement('span'); balanceKey.className = 'equity-chart__balance-key'; balanceKey.textContent = 'Balance';
  const oos = doc.createElement('span'); oos.className = 'equity-chart__oos'; oos.textContent = 'OOS';
  const stagnantKey = doc.createElement('span'); stagnantKey.className = 'equity-chart__stagnant-key'; stagnantKey.textContent = 'Estancamiento';
  const trendKey = doc.createElement('span'); trendKey.className = 'equity-chart__trend-key'; trendKey.textContent = 'Tendencia';
  foot.append('Balance realizado de operaciones cerradas, sin capital flotante · Hora registrada por el tester/bróker · ');
  const link = doc.createElement('a'); link.href = 'https://www.tradingview.com/'; link.target = '_blank'; link.rel = 'noopener noreferrer'; link.textContent = 'TradingView Lightweight Charts™'; foot.append(link, ' Copyright (c) 2026 TradingView, Inc.'); root.append(foot);
  const details = doc.createElement('div'); details.className = 'equity-chart__details'; root.append(details); container.append(root);
  const state = { sample: 'complete', direction: 'all', axis: 'time', drawdown: 'money', stagnation: 'off', trend: 'off' };
  const groups = [
    ['Muestra', 'sample', [['Completa', 'complete'], ['IS', 'is'], ['OOS', 'oos']]],
    ['Dirección', 'direction', [['Todas', 'all'], ['Largos', 'long'], ['Cortos', 'short']]],
    ['Eje X', 'axis', [['Tiempo', 'time'], ['N.º operación', 'index']]],
    ['Drawdown', 'drawdown', [['Dinero', 'money'], ['%', 'percent'], ['Off', 'off']]],
    ['Estancamiento', 'stagnation', [['No', 'off'], ['Sí', 'on']]],
    ['Tendencia', 'trend', [['No', 'off'], ['Sí', 'on']]],
  ];
  const listeners = [];
  const rows = [doc.createElement('div'), doc.createElement('div')];
  rows.forEach(row => { row.className = 'equity-chart__control-row'; controls.append(row); });
  for (const [label, key, choices] of groups) {
    const group = doc.createElement('div'); group.className = 'equity-chart__group'; group.setAttribute('role', 'group'); group.setAttribute('aria-label', label);
    const title = doc.createElement('span'); title.textContent = label; group.append(title);
    const segmented = doc.createElement('div'); segmented.className = 'seg';
    for (const [text, value] of choices) {
      const button = doc.createElement('button'); button.className = 'seg__btn'; button.type = 'button'; button.textContent = text; button.dataset.value = value; button.dataset.key = key;
      const handler = () => { const changed = state[key] !== value; state[key] = value; render(changed && ['sample', 'direction', 'axis'].includes(key)); };
      button.addEventListener('click', handler); listeners.push(() => button.removeEventListener('click', handler)); segmented.append(button);
    }
    group.append(segmented); rows[['sample', 'direction', 'axis'].includes(key) ? 0 : 1].append(group);
  }
  const reset = doc.createElement('button'); reset.type = 'button'; reset.className = 'equity-chart__reset'; reset.textContent = '↺ Restablecer zoom'; rows[1].append(reset);
  const token = (name, fallback) => doc.defaultView?.getComputedStyle(doc.documentElement).getPropertyValue(name).trim() || fallback;
  const chart = chartLib.createChart(frame, { height: 460, leftPriceScale: { visible: true }, rightPriceScale: { visible: false }, timeScale: { fixLeftEdge: true, fixRightEdge: true }, layout: { background: { color: token('--surface', '#1a2b3e') }, textColor: token('--text', '#e3ebf3'), attributionLogo: false, panes: { separatorColor: token('--line', '#46505b'), separatorHoverColor: token('--line', '#46505b') } }, grid: { vertLines: { color: token('--grid', '#354658') }, horzLines: { color: token('--grid', '#354658') } }, crosshair: { vertLine: { color: token('--axis', '#aebccc'), labelBackgroundColor: token('--paper', '#142131') }, horzLine: { color: token('--axis', '#aebccc'), labelBackgroundColor: token('--paper', '#142131') } } });
  let balance, histogram = null, gridSeries = null, trend = null, oosRange = null, stagnationRange = null, displayed = [], keyboardIndex = -1, currency = '', trendText = '';
  const axisFormat = (series, value) => { const range = series?.priceScale().getVisibleRange?.(); return formatSpanishNumber(value, range && range.to - range.from >= 100 ? 0 : 2, true); };
  balance = chart.addSeries(chartLib.AreaSeries, { priceScaleId: 'left', lineColor: token('--balance', '#00a8a8'), topColor: 'rgba(0,168,145,0.22)', bottomColor: 'rgba(0,168,145,0.01)', priceLineVisible: false, lastValueVisible: false, priceFormat: { type: 'custom', minMove: 0.01, formatter: value => axisFormat(balance, value) } });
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
  const money = value => `${formatSpanishNumber(value, 2, true)}${currency ? ` ${currency}` : ''}`;
  const dateTime = value => new Intl.DateTimeFormat('es-ES', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'UTC' }).format(new Date(parseLedgerTime(value))).replace('.', '').replace(',', '');
  const describe = point => `${point.index === 0 ? 'Saldo inicial' : state.axis === 'index' ? `Operación #${point.index}` : dateTime(point.close_time)} · Balance: ${money(point.balance)} · Drawdown: ${money(point.drawdown)}${point.drawdownPercent == null ? '' : ` (${formatSpanishNumber(point.drawdownPercent, 2)}%)`}${trendText}`;
  const bandInk = () => token('--heading', '#f1f4f8');
  const bandFont = () => doc.defaultView?.getComputedStyle(container).fontFamily || 'sans-serif';
  balance.attachPrimitive(band(chart, () => oosRange, 'rgba(156,114,222,0.12)', 'OOS', bandInk, bandFont, 8));
  balance.attachPrimitive(band(chart, () => stagnationRange, 'rgba(229,174,98,0.12)', 'Estancamiento', bandInk, bandFont, 23));
  const timeFor = point => state.axis === 'index' ? point.index : Math.floor(parseLedgerTime(point.close_time) / 86400000) * 86400;
  const resizePanes = () => { const panes = chart.panes(); if (panes.length > 1) { panes[0].setStretchFactor(72); panes[1].setStretchFactor(28); } };
  const placePaneTitle = () => doc.defaultView?.requestAnimationFrame?.(() => {
    if (!root.isConnected) return;
    doc.defaultView.requestAnimationFrame(() => {
      if (!root.isConnected) return;
      const rect = chart.panes()[1]?.getHTMLElement?.()?.getBoundingClientRect();
      if (rect?.height > 0) paneTitle.style.top = `${rect.top - frame.getBoundingClientRect().top + 8}px`;
    });
  });
  const resetZoom = () => { chart.timeScale().fitContent(); chart.panes().forEach((_, i) => chart.priceScale('left', i).applyOptions({ autoScale: true })); };
  reset.addEventListener('click', resetZoom); listeners.push(() => reset.removeEventListener('click', resetZoom));
  function render(shouldFit = true) {
    const visibleRange = shouldFit ? null : chart.timeScale().getVisibleLogicalRange?.();
    const sample = buildSample(payload, state.sample, state.direction);
    const percentButton = controls.querySelector('button[data-key="drawdown"][data-value="percent"]');
    percentButton.disabled = !sample.available || !!sample.balanceReason || sample.cumulative;
    percentButton.title = sample.available && sample.cumulative ? 'Porcentaje no disponible: falta el saldo inicial.' : '';
    if (percentButton.disabled && state.drawdown === 'percent') state.drawdown = 'money';
    for (const button of controls.querySelectorAll('button[data-key]')) button.setAttribute('aria-pressed', String(state[button.dataset.key] === button.dataset.value));
    chart.clearCrosshairPosition(); announcement.textContent = '';
    details.replaceChildren(); tooltip.textContent = ''; summary.replaceChildren(); keyboardIndex = -1; oosRange = null; stagnationRange = null; oos.hidden = true; trendText = '';
    const currencies = state.sample === 'complete' ? [currencyFor('is'), currencyFor('oos')] : [currencyFor(state.sample)];
    currency = currencies.every(item => item && item === currencies[0]) ? currencies[0] : '';
    if (trend) { chart.removeSeries(trend); trend = null; }
    const currencyMismatch = state.sample === 'complete' && currencies[0] && currencies[1] && currencies[0] !== currencies[1];
    const noData = !sample.available || sample.balanceReason || currencyMismatch || !sample.points.length;
    frame.hidden = !!noData; empty.hidden = !noData; legend.hidden = !!noData; paneTitle.hidden = !!noData || state.drawdown === 'off';
    paneTitle.textContent = state.drawdown === 'percent' ? 'Drawdown (%)' : currency ? `Drawdown (${currency})` : 'Drawdown';
    legend.replaceChildren(balanceKey, oos);
    if (noData) {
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
    const data = displayed.map(point => ({ time: timeFor(point), value: point.balance })); balance.setData(data);
    const maxDrawdown = sample.points.reduce((minimum, point) => Math.min(minimum, point.drawdown), 0);
    const maxPercent = sample.cumulative ? null : sample.points.reduce((minimum, point) => Math.min(minimum, point.drawdownPercent ?? 0), 0);
    const longest = longestStagnation(sample.points, sample.baseline);
    const net = sample.cumulative ? sample.points.reduce((sum, point) => sum + point.net, 0) : displayed.at(-1).balance - sample.baseline;
    const kpis = [['Balance final', money(displayed.at(-1).balance)], ['Resultado neto', `${net > 0 ? '+' : ''}${money(net)}`, `equity-chart__net ${net > 0 ? 'sign-positive' : net < 0 ? 'sign-negative' : ''}`], ['Drawdown máx.', `${money(maxDrawdown)}${maxPercent == null ? '' : ` (${formatSpanishNumber(maxPercent, 2)}%)`}`, 'equity-chart__drawdown sign-negative'], ['Estancamiento más largo', longest ? `${formatSpanishNumber(Math.round(longest.days))} días` : 'No disponible'], ['Operaciones', formatSpanishNumber(sample.points.length)]];
    for (const [label, value, className] of kpis) { const item = doc.createElement('div'), title = doc.createElement('span'), number = doc.createElement('strong'); title.textContent = label; number.textContent = value; if (className) number.className = className; item.append(title, number); summary.append(item); }
    if (state.drawdown === 'off') {
      if (histogram) { chart.removeSeries(histogram); histogram = null; }
    } else {
      if (!histogram) {
        const { negative, fill } = negativeColors();
        histogram = chart.addSeries(chartLib.BaselineSeries, { priceScaleId: 'left', baseValue: { type: 'price', price: 0 }, topFillColor1: 'rgba(0,0,0,0)', topFillColor2: 'rgba(0,0,0,0)', topLineColor: negative, bottomFillColor1: fill, bottomFillColor2: fill, bottomLineColor: negative, lineWidth: 2, priceLineVisible: false, lastValueVisible: false }, 1);
        histogram.priceScale().applyOptions({ scaleMargins: { top: 0.12, bottom: 0.15 } });
        histogram.createPriceLine({ price: 0, color: token('--line', '#46505b'), lineWidth: 1, lineStyle: chartLib.LineStyle.Solid, axisLabelVisible: false, title: '' });
      }
      histogram.applyOptions({ priceFormat: { type: 'custom', minMove: state.drawdown === 'percent' ? 0.1 : 0.01, formatter: value => state.drawdown === 'percent' ? `${formatSpanishNumber(value, 1)} %` : axisFormat(histogram, value) } });
      histogram.setData(displayed.flatMap(point => {
        const value = state.drawdown === 'percent' ? point.dailyDrawdownPercent : point.dailyDrawdown;
        return value == null ? [] : [{ time: timeFor(point), value }];
      }));
      resizePanes();
    }
    if (!gridSeries) gridSeries = chart.addSeries(chartLib.LineSeries, { visible: false, priceScaleId: 'left', lastValueVisible: false, priceLineVisible: false });
    const grid = [];
    if (state.axis === 'time') for (let time = baselineTime; time <= data.at(-1).time; time += 86400) grid.push({ time });
    gridSeries.setData(grid);
    const oosPoints = displayed.filter(point => point.phase === 'oos');
    if (state.sample === 'complete' && oosPoints.length) { oosRange = [timeFor(oosPoints[0]), timeFor(oosPoints.at(-1))]; oos.hidden = false; }
    if (state.stagnation === 'on') {
      const interval = longestStagnation(sample.points, sample.baseline);
      if (interval) {
        stagnationRange = [timeFor(interval.start), timeFor(interval.end)]; legend.append(stagnantKey);
        const p = doc.createElement('span'); p.textContent = `Estancamiento más largo: ${formatSpanishNumber(Math.round(interval.days))} días (${formatSpanishDate(interval.start.close_time)} → ${formatSpanishDate(interval.end.close_time)})`; details.append(p);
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
      }
    }
    if (sample.cumulative) { const p = doc.createElement('span'); p.textContent = 'Saldo inicial no disponible: drawdown porcentual no disponible.'; details.append(p); }
    if (sample.reconstructed) { const p = doc.createElement('span'); p.textContent = 'Balance reconstruido a partir del resultado neto de la dirección seleccionada.'; details.append(p); }
    if (sample.fifoAssumed) { const p = doc.createElement('span'); p.textContent = 'La atribución de algunas operaciones supone FIFO.'; details.append(p); }
    if (state.axis === 'time') { const p = doc.createElement('span'); p.textContent = 'Eje Tiempo: un punto por día (balance al último cierre; drawdown = peor del día)'; details.append(p); }
    const month = new Intl.DateTimeFormat('es', { month: 'short', year: 'numeric', timeZone: 'UTC' });
    chart.applyOptions({ timeScale: { fixLeftEdge: true, fixRightEdge: true, tickMarkFormatter: state.axis === 'index' ? time => `#${time}` : time => month.format(new Date(time * 1000)).replace('.', '') }, localization: { timeFormatter: state.axis === 'index' ? time => `#${time}` : time => new Date(time * 1000).toISOString().slice(0, 10) } });
    tooltip.textContent = describe(displayed.at(-1));
    if (shouldFit) chart.timeScale().fitContent(); else if (visibleRange) chart.timeScale().setVisibleLogicalRange(visibleRange);
    if (histogram) placePaneTitle();
  }
  const crosshair = event => { const point = displayed.find(item => timeFor(item) === event.time); tooltip.textContent = displayed.length ? describe(point || displayed.at(-1)) : ''; };
  const onKey = event => {
    if (!['ArrowLeft', 'ArrowRight'].includes(event.key) || !displayed.length) return;
    event.preventDefault(); keyboardIndex = Math.max(0, Math.min(displayed.length - 1, keyboardIndex + (event.key === 'ArrowRight' ? 1 : -1)));
    const point = displayed[keyboardIndex];
    chart.setCrosshairPosition(point.balance, timeFor(point), balance);
    tooltip.textContent = describe(point); announcement.textContent = tooltip.textContent;
  };
  frame.addEventListener('keydown', onKey); chart.subscribeCrosshairMove(crosshair);
  const Observer = doc.defaultView?.ResizeObserver || globalThis.ResizeObserver;
  const observer = Observer ? new Observer(entries => { const { width, height } = entries[0]?.contentRect || {}; if (width > 0 && height > 0) { chart.resize(width, height); resizePanes(); placePaneTitle(); } }) : null;
  const themeObserver = doc.defaultView?.MutationObserver ? new doc.defaultView.MutationObserver(() => {
    chart.applyOptions({ layout: { background: { color: token('--surface', '#1a2b3e') }, textColor: token('--text', '#e3ebf3'), panes: { separatorColor: token('--line', '#46505b'), separatorHoverColor: token('--line', '#46505b') } }, grid: { vertLines: { color: token('--grid', '#354658') }, horzLines: { color: token('--grid', '#354658') } }, crosshair: { vertLine: { color: token('--axis', '#aebccc'), labelBackgroundColor: token('--paper', '#142131') }, horzLine: { color: token('--axis', '#aebccc'), labelBackgroundColor: token('--paper', '#142131') } } });
    balance.applyOptions({ lineColor: token('--balance', '#00a8a8') });
    trend?.applyOptions({ color: token('--axis', '#aebccc') });
    const { negative, fill } = negativeColors();
    histogram?.applyOptions({ topLineColor: negative, bottomLineColor: negative, bottomFillColor1: fill, bottomFillColor2: fill });
  }) : null;
  themeObserver?.observe(doc.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  observer?.observe(frame); render();
  return { dispose() { themeObserver?.disconnect(); observer?.disconnect(); frame.removeEventListener('keydown', onKey); chart.unsubscribeCrosshairMove(crosshair); listeners.forEach(remove => remove()); chart.remove(); root.remove(); } };
}
