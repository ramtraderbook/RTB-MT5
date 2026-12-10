import { it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { JSDOM } from 'jsdom';
import { createFakeCharts } from './chart-fake.mjs';
import { mountEquityChart } from './equity-chart.mjs';

const trade = (day, net, direction = 'long') => ({ close_time: `2024-01-0${day}T00:00:00Z`, net, direction });
const ledger = (trades, initial_balance = 100) => { let balance = initial_balance ?? 0; return { status: 'available', initial_balance, trades: trades.map(t => ({ ...t, balance_after: balance += t.net })) }; };
const payload = { selected_model4_is: { trade_ledger: ledger([trade(1, 10), trade(3, -20, 'short'), trade(5, 5)]) }, final_oos: { trade_ledger: ledger([trade(7, 30)], 200) } };
function setup(data = payload, { resetRangeOnSetData = false } = {}) {
  const dom = new JSDOM('<div id="host"></div>');
  const fake = createFakeCharts();
  fake.api.HistogramSeries = { kind: 'Histogram' };
  fake.api.BaselineSeries = { kind: 'Baseline' }; 
  const markerState = []; const createMarkers = fake.api.createSeriesMarkers;
  fake.api.createSeriesMarkers = (series, initial, options) => { series.markerOptions = options; const marker = createMarkers(series, initial), set = marker.setMarkers; marker.setMarkers = values => { if (values.length) markerState.push(fake.charts[0].series.filter(item => item.options.visible === false).map(item => item.data.length)); set(values); }; return marker; };
  const create = fake.api.createChart;
  fake.api.createChart = (...args) => {
    const chart = create(...args);
    chart.removeSeries = series => { chart.series = chart.series.filter(item => item !== series); };
    if (resetRangeOnSetData) {
      let range = null; const scale = chart.timeScale();
      scale.getVisibleLogicalRange = () => range;
      scale.setVisibleLogicalRange = value => { range = value; };
      chart.timeScale = () => scale;
      const addSeries = chart.addSeries;
      chart.addSeries = (...args) => { const series = addSeries(...args), setData = series.setData; series.setData = data => { setData(data); range = null; }; return series; };
    }
    chart.resize = () => {};
    return chart;
  };
  const host = dom.window.document.getElementById('host');
  const mounted = mountEquityChart(host, data, { chartLib: fake.api });
  return { host, chart: fake.charts[0], mounted, markerState };
}
const choose = (group, value) => { const select = group.matches('select') ? group : group.querySelector('select'); select.value = value; select.dispatchEvent(new select.ownerDocument.defaultView.Event('change', { bubbles: true })); };
const click = (host, text) => { const option = [...host.querySelectorAll('option')].find(item => item.textContent === text); if (option) choose(option.parentElement, option.value); else [...host.querySelectorAll('button')].find(button => button.textContent === text).click(); };
it('visibly identifies naive tester ledger times as server calendar time', () => {
  const data = { selected_model4_is: { trade_ledger: { ...ledger([{ ...trade(1, 10), close_time: '2024-01-01T23:00:00' }]), clock: 'broker_server_naive_unknown_offset' } } };
  const { host } = setup(data);
  expect(host.textContent).toContain('reloj del servidor');
  expect(host.textContent).toContain('desfase desconocido');
});
it('renders Completa with a visible notice when IS and OOS share broker server clock', () => {
  const data = {
    selected_model4_is: { trade_ledger: { ...ledger([{ ...trade(1, 10), close_time: '2024-01-01T23:00:00' }]), clock: 'broker_server_naive_unknown_offset' } },
    final_oos: { trade_ledger: { ...ledger([{ ...trade(3, 15), close_time: '2024-01-03T23:00:00' }]), clock: 'broker_server_naive_unknown_offset' } },
  };
  const { host, chart } = setup(data);
  expect(host.querySelector('.equity-chart__empty').hidden).toBe(true);
  expect(chart.series[0].data.length).toBeGreaterThan(1);
  expect(host.querySelector('.equity-chart__details').textContent).toContain('IS y OOS combinados sobre reloj del servidor del bróker; desfase UTC desconocido.');
});
it('shows the opening anchor without an invented date, trade number or negative zero', () => {
  const { host, chart } = setup();
  chart.moveCrosshair(Date.UTC(2023, 11, 31) / 1000);
  const panel = host.querySelector('.equity-chart__panel-data').textContent;
  expect(panel).toContain('Saldo inicial'); expect(panel).not.toContain('31 dic 2023');
  expect(panel).not.toContain('Operación #'); expect(panel).not.toContain('-0,00');
  choose(host.querySelector('[aria-label="Eje X"]'), 'index'); chart.moveCrosshair(0);
  expect(host.querySelector('.equity-chart__panel-data').textContent).not.toContain('Operación #');
});
it('labels the index opening anchor without an invented trade number', () => {
  const { host, chart } = setup(); choose(host.querySelector('[aria-label="Eje X"]'), 'index');
  const options = chart.optionCalls.at(-1);
  expect(options.localization.timeFormatter(0)).toBe('Saldo inicial');
  expect(options.timeScale.tickMarkFormatter(0)).toBe('');
  expect(options.localization.timeFormatter(1)).toBe('#1');
});
it('clamps stagnation labels to the pane and uses legible divider ink', () => {
  const { host, chart } = setup(); choose(host.querySelector('[aria-label="Estancamiento"]'), 'max');
  chart.timeScale = () => ({ timeToCoordinate: time => time < Date.UTC(2024, 0, 7) / 1000 ? 180 : 300 });
  const calls = [], context = { fillRect() {}, save() {}, restore() {}, setLineDash() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}, measureText: text => ({ width: text.length * 7 }), fillText(text, x) { calls.push({ text, x, ink: this.fillStyle }); } };
  for (const primitive of chart.series[0].primitives.slice(1)) primitive.paneViews()[0].renderer().draw({ useMediaCoordinateSpace(draw) { draw({ context, mediaSize: { width: 200, height: 300 } }); } });
  const label = calls.find(call => call.text.startsWith('Máx.')); expect(label.x + label.text.length * 7).toBeLessThanOrEqual(200);
  expect(calls.find(call => call.text === 'IS | OOS').ink).not.toBe('#9c72de');
});
it('drops offscreen and colliding lower-ranked stagnation labels', () => {
  const data = { selected_model4_is: { trade_ledger: ledger([trade(1, 10), trade(3, 10), trade(7, 10), trade(9, -1)]) } };
  const { host, chart } = setup(data); click(host, 'IS'); choose(host.querySelector('[aria-label="Estancamiento"]'), 'top3');
  const coords = new Map([[1, -100], [3, 10], [7, 40], [9, 80]]);
  chart.timeScale = () => ({ timeToCoordinate: time => coords.get(new Date(time * 1000).getUTCDate()) });
  const labels = [], context = { fillRect() {}, measureText: () => ({ width: 70 }), fillText: text => labels.push(text) };
  const draw = () => chart.series[0].primitives.at(-1).paneViews()[0].renderer().draw({ useMediaCoordinateSpace(fn) { fn({ context, mediaSize: { width: 100, height: 300 } }); } });
  draw(); expect(labels).toEqual(['Máx. 4 d']);
  labels.length = 0; coords.set(1, -200); coords.set(3, -100); coords.set(7, -50); coords.set(9, -10); draw(); expect(labels).toEqual([]);
});
it('refreshes per-point colors on theme change without resetting zoom', async () => {
  const { host, chart } = setup(payload, { resetRangeOnSetData: true });
  const html = host.ownerDocument.documentElement, scale = chart.timeScale();
  scale.setVisibleLogicalRange({ from: 1, to: 3 });
  html.style.setProperty('--balance', '#00866e'); html.style.setProperty('--comparison', '#7a4aba'); html.style.setProperty('--green', '#326643');
  html.setAttribute('data-theme', 'light'); await Promise.resolve();
  html.style.setProperty('--balance', '#00a8a8'); html.style.setProperty('--comparison', '#9c72de'); html.style.setProperty('--green', '#36c276');
  html.setAttribute('data-theme', 'dark'); await Promise.resolve();
  expect(chart.series[0].data[1].lineColor).toBe('#00a8a8');
  expect(chart.series[0].data.at(-1).lineColor).toBe('#9c72de');
  expect(chart.series.find(s => s.type.kind === 'Histogram').data[0].color).toBe('#36c276');
  expect(scale.getVisibleLogicalRange()).toEqual({ from: 1, to: 3 });
});
it('resolves intraday closes, empty grid points and idle separately', () => {
  const close = { ...trade(1, 7), close_time: '2024-01-01T15:00:00Z' };
  const { host, chart, mounted } = setup({ selected_model4_is: { trade_ledger: ledger([close, trade(3, -2)]) }, final_oos: { trade_ledger: ledger([]) } });
  const row = label => [...host.querySelectorAll('.equity-chart__panel-group > div')].find(el => el.firstChild.textContent === label)?.lastChild.textContent;
  expect(row('P/L operación')).toBe('-2,00');
  chart.moveCrosshair(Date.parse(close.close_time) / 1000);
  expect(row('P/L operación')).toBe('+7,00'); expect(row('Operación #')).toBe('1');
  chart.moveCrosshair(Date.UTC(2024, 0, 2) / 1000);
  expect(host.querySelector('.equity-chart__panel-data').textContent).toBe('No disponible');
  chart.moveCrosshair(undefined); expect(row('P/L operación')).toBe('-2,00'); mounted.dispose();
});
it('separates daily point timestamps from hovered close timestamps and balances', () => {
  const trades = [trade(1, 10), { ...trade(1, -80), close_time: '2024-01-01T12:00:00Z' }, { ...trade(1, 30), close_time: '2024-01-01T15:00:00Z' }];
  const { host, chart } = setup({ selected_model4_is: { trade_ledger: ledger(trades, 1000) }, final_oos: { trade_ledger: ledger([]) } });
  const group = name => host.querySelector(`[aria-label="${name}"]`);
  for (const [hour, number, pnl, balance] of [[0, '1', '+10,00', '1.010,00'], [12, '2', '-80,00', '930,00']]) {
    chart.moveCrosshair(Date.UTC(2024, 0, 1, hour) / 1000);
    expect(group('Punto del gráfico').textContent).toContain('01 ene 2024 15:00'); expect(group('Punto del gráfico').textContent).toContain('960,00');
    const operation = group('Operación').textContent; expect(operation).toContain(`01 ene 2024 ${String(hour).padStart(2, '0')}:00`); expect(operation).toContain(`Operación #${number}`); expect(operation).toContain(pnl); expect(operation).toContain(`Balance tras la operación${balance}`);
  }
  choose(host.querySelector('select[data-key="axis"]'), 'index'); chart.moveCrosshair(2);
  expect(group('Punto del gráfico').textContent).toContain('01 ene 2024 12:00'); expect(group('Operación').textContent).toContain('930,00');
});
it('does not present unavailable timed trade P/L as a measured zero', () => {
  const close_time = '2024-01-03T12:00:00Z';
  const { host, chart, mounted } = setup({ selected_model4_is: { trade_ledger: ledger([{ ...trade(3, 50), close_time }, { ...trade(3, -30), close_time }]) }, final_oos: { trade_ledger: ledger([]) } }, { resetRangeOnSetData: true });
  try {
    chart.timeScale().setVisibleLogicalRange({ from: 0, to: 1 });
    choose(host.querySelector('select[data-key="trend"]'), 'on');
    const rows = Object.fromEntries([...host.querySelectorAll('.equity-chart__range > div')].map(row => [row.firstElementChild.textContent, row.lastElementChild.textContent]));
    expect(rows['Δ balance']).toBe('+20,00');
    expect(rows['P/L operaciones visibles']).toBe('No disponible');
    expect(rows.Operaciones).toBe('No disponible'); expect(rows.Ganadoras).toBe('No disponible');
    choose(host.querySelector('select[data-key="axis"]'), 'index');
    chart.timeScale().setVisibleLogicalRange({ from: 0, to: 2 }); choose(host.querySelector('select[data-key="trend"]'), 'off');
    const indexRows = Object.fromEntries([...host.querySelectorAll('.equity-chart__range > div')].map(row => [row.firstElementChild.textContent, row.lastElementChild.textContent]));
    expect(indexRows['P/L operaciones visibles']).toBe('+20,00'); expect(indexRows.Operaciones).toBe('2'); expect(indexRows.Ganadoras).toBe('1');
  } finally { mounted.dispose(); }
});
it('shows endpoint change and visible trade P/L independently', () => {
  const trades = [trade(1, 10), { ...trade(1, -80), close_time: '2024-01-01T12:00:00Z' }, { ...trade(1, 30), close_time: '2024-01-01T15:00:00Z' }];
  const { host, chart } = setup({ selected_model4_is: { trade_ledger: ledger(trades, 1000) }, final_oos: { trade_ledger: ledger([]) } }, { resetRangeOnSetData: true });
  chart.timeScale().setVisibleLogicalRange({ from: 2, to: 3 }); choose(host.querySelector('[aria-label="Tendencia"]'), 'on');
  expect([...host.querySelectorAll('.equity-chart__range dd')].map(n => n.textContent)).toEqual(['+30,00', '-50,00', '2', '1']);
});
it('shows daily plotted balance with the actual midnight close trade', () => {
  const trades = [trade(1, 10), { ...trade(1, -50), close_time: '2024-01-01T12:00:00Z' }];
  const { host, chart } = setup({ selected_model4_is: { trade_ledger: ledger(trades, 1000) }, final_oos: { trade_ledger: ledger([]) } });
  const row = label => [...host.querySelectorAll('.equity-chart__panel-group > div')].find(el => el.firstChild.textContent === label)?.lastChild.textContent;
  chart.moveCrosshair(Date.UTC(2024, 0, 1) / 1000);
  expect(row('Balance')).toBe('960,00'); expect(row('Drawdown')).toContain('-50,00'); expect(row('Dist. máx. histórico')).toBe('50,00');
  expect(row('Operación #')).toBe('1'); expect(row('P/L operación')).toBe('+10,00');
});
it('does not compute elapsed days from the undated index opening anchor', () => {
  const { host, mounted } = setup(); const frame = host.querySelector('.equity-chart__frame');
  const key = value => frame.dispatchEvent(new host.ownerDocument.defaultView.KeyboardEvent('keydown', { key: value, bubbles: true, cancelable: true }));
  try { choose(host.querySelector('select[data-key="axis"]'), 'index'); frame.focus(); for (const value of ['r', 'ArrowRight', 'Enter', 'ArrowRight', 'Enter']) key(value);
    const result = host.querySelector('.equity-chart__ruler-panel').textContent;
    expect(result).toMatch(/días no disponibles|duración no disponible/i); expect(host.querySelector('[aria-live="polite"]').textContent).toBe(result);
  } finally { mounted.dispose(); }
});
it('preserves a completed ruler measurement on theme changes', async () => {
  const { host, mounted } = setup(); const frame = host.querySelector('.equity-chart__frame');
  const key = value => frame.dispatchEvent(new host.ownerDocument.defaultView.KeyboardEvent('keydown', { key: value, bubbles: true, cancelable: true }));
  try { frame.focus(); for (const value of ['r', 'ArrowRight', 'Enter', 'ArrowRight', 'Enter']) key(value);
    const before = host.querySelector('.equity-chart__ruler-panel').textContent; expect(before).toContain('operaciones');
    host.ownerDocument.documentElement.setAttribute('data-theme', 'light'); await Promise.resolve();
    expect(host.querySelector('.equity-chart__ruler-panel').textContent).toBe(before); expect(host.querySelector('[aria-live="polite"]').textContent).toBe(before);
    expect(host.querySelector('[aria-label="Regla"]').getAttribute('aria-pressed')).toBe('true');
  } finally { mounted.dispose(); }
});
it('counts visible intraday close events without daily balance anchors', () => {
  const trades = [trade(1, 1), { ...trade(3, -20), close_time: '2024-01-03T12:00:00Z' }, { ...trade(3, 30), close_time: '2024-01-03T15:00:00Z' }];
  const { host, chart } = setup({ selected_model4_is: { trade_ledger: ledger(trades) }, final_oos: { trade_ledger: ledger([]) } }, { resetRangeOnSetData: true });
  chart.timeScale().setVisibleLogicalRange({ from: 4, to: 5 });
  choose(host.querySelector('[aria-label="Tendencia"]'), 'on');
  expect([...host.querySelectorAll('.equity-chart__range dd')].map(node => node.textContent)).toEqual(['+30,00', '+10,00', '2', '1']);
});
it('ignores hidden terminal shortcuts and announces keyboard ruler measurements', () => {
  const { host } = setup(); const doc = host.ownerDocument, frame = host.querySelector('.equity-chart__frame');
  const key = value => new doc.defaultView.KeyboardEvent('keydown', { key: value, bubbles: true, cancelable: true });
  const outside = doc.createElement('button'); host.after(outside); host.hidden = true; outside.focus();
  const hidden = key('r'); outside.dispatchEvent(hidden); expect(hidden.defaultPrevented).toBe(false);
  expect(host.querySelector('[aria-label="Regla"]').getAttribute('aria-pressed')).toBe('false');
  host.hidden = false; frame.focus(); frame.dispatchEvent(key('r')); frame.dispatchEvent(key('ArrowRight')); frame.dispatchEvent(key('Enter'));
  frame.dispatchEvent(key('ArrowRight')); frame.dispatchEvent(key('Enter'));
  expect(host.querySelector('[aria-live]').textContent).toContain('operaciones');
  expect(host.querySelector('.equity-chart__ruler-panel').textContent).toContain('10,00');
});
it('keeps equity markup free of inline style markup and makes the last axis value distinct', () => {
  const { host, chart } = setup();
  expect(host.querySelector('[style]')).toBeNull();
  const format = chart.series[0].options.priceFormat.formatter;
  chart.series[0].scale.getVisibleRange = () => ({ from: 0, to: 1000 });
  expect(format(125)).toBe('125,00');
  expect(format(120.25)).toBe('120,25');
  expect(chart.options.localization?.tickmarksPriceFormatter).toBeUndefined();
  const ticks = chart.series[0].options.priceFormat.tickmarksFormatter;
  expect(ticks([0, 120, 200])).toEqual(['0', '', '200']);
  expect(format(120.25)).toBe('120,25');
  const dd = chart.series.find(item => item.type.kind === 'Baseline');
  const pnl = chart.series.find(item => item.type.kind === 'Histogram');
  dd.scale.getVisibleRange = () => ({ from: -300, to: 0 });
  expect(dd.options.priceFormat.tickmarksFormatter).toBeUndefined();
  expect(pnl.options.priceFormat?.tickmarksFormatter).toBeUndefined();
  expect(dd.options.priceFormat.formatter(-120)).toBe('-120');
  choose(host.querySelector('[aria-label="Drawdown"]'), 'percent');
  expect(dd.options.priceFormat.formatter(-5)).toBe('-5,0 %');
});
it('isolates balance tick suppression from overlapping drawdown and P/L scales', () => {
  const { host, chart } = setup({ selected_model4_is: { trade_ledger: ledger([trade(1, -300), trade(3, 120), trade(5, -120)], 300) } });
  click(host, 'IS');
  const balance = chart.series[0], dd = chart.series.find(item => item.type.kind === 'Baseline');
  const pnl = chart.series.find(item => item.type.kind === 'Histogram');
  balance.scale.getVisibleRange = () => ({ from: 0, to: 300 });
  dd.scale.getVisibleRange = () => ({ from: -300, to: 0 });
  expect(balance.options.priceFormat.tickmarksFormatter([0, 150, 300])).toEqual(['', '150', '300']);
  expect(balance.options.priceFormat.formatter(0.25)).toBe('0,25');
  expect(dd.options.priceFormat.formatter(0)).toBe('0');
  expect(dd.options.priceFormat.formatter(-300)).toBe('-300');
  expect(dd.options.priceFormat.tickmarksFormatter).toBeUndefined();
  expect(pnl.options.priceFormat?.tickmarksFormatter).toBeUndefined();
  expect(pnl.data.map(point => point.value)).toEqual([-300, 120, -120]);
  expect(chart.options.localization?.tickmarksPriceFormatter).toBeUndefined();
});
it('presents icon tools and hides the legacy tooltip visually', () => {
  const { host } = setup(); const rail = host.querySelector('.equity-chart__rail');
  expect(rail.querySelectorAll('button')).toHaveLength(5);
  for (const button of rail.querySelectorAll('button')) { expect(button.getAttribute('aria-label')).toBeTruthy(); expect(button.title).toBeTruthy(); expect(button.textContent.length).toBeLessThan(3); }
  expect(host.querySelector('.equity-chart__auto').hidden).toBe(true);
  expect(host.querySelector('.equity-chart__tooltip')).toBeNull();
  expect(host.querySelector('[aria-live="polite"]')).not.toBeNull();
});
it('shows signed colored values and structured visible range rows', () => {
  const { host, chart } = setup(payload, { resetRangeOnSetData: true });
  const panel = host.querySelector('.equity-chart__panel-data');
  const row = label => [...panel.querySelectorAll('.equity-chart__panel-group > div')].find(el => el.firstChild.textContent === label).lastChild;
  expect(row('Δ vs inicio').textContent).toBe('+25,00'); expect(row('Δ vs inicio').classList.contains('sign-positive')).toBe(true);
  expect(row('P/L operación').textContent).toBe('+30,00');
  chart.moveCrosshair(Date.UTC(2024, 0, 3) / 1000);
  expect(row('Δ vs inicio').textContent).toBe('-10,00'); expect(row('Δ vs inicio').classList.contains('sign-negative')).toBe(true);
  expect(row('P/L operación').classList.contains('sign-negative')).toBe(true);
  choose(host.querySelector('[aria-label="Eje X"]'), 'index'); chart.timeScale().setVisibleLogicalRange({ from: 1, to: 3 }); choose(host.querySelector('[aria-label="Tendencia"]'), 'on');
  expect([...host.querySelectorAll('.equity-chart__range dt')].map(el => el.textContent)).toEqual(['Δ balance', 'P/L operaciones visibles', 'Operaciones', 'Ganadoras']);
});
it('retains the percentage beside monetary drawdown in the data window', () => {
  const { host } = setup({ selected_model4_is: { trade_ledger: ledger([trade(1, -5)]) }, final_oos: { trade_ledger: ledger([]) } });
  expect(host.querySelector('.equity-chart__panel-data').textContent).toMatch(/-5,00\s*%/);
});
it('repositions the P/L heading when drawdown is turned off', () => {
  const { host, chart } = setup(); const view = host.ownerDocument.defaultView;
  view.requestAnimationFrame = cb => { cb(0); return 1; };
  const rect = top => new view.DOMRect(0, top, 400, 80);
  host.querySelector('.equity-chart__frame').getBoundingClientRect = () => rect(100);
  chart.panes().forEach((pane, i) => { pane.getHTMLElement = () => ({ getBoundingClientRect: () => rect([100, 250, 350][i]) }); });
  click(host, 'Dinero'); const title = host.querySelector('.equity-chart__pnl-title'); expect(title.style.top).toBe('252px');
  click(host, 'Off'); expect(title.style.top).toBe('152px');
});
it('zooms in with Z without resetting to the full time range', () => {
  const { host, chart } = setup(payload, { resetRangeOnSetData: true }); const frame = host.querySelector('.equity-chart__frame'), scale = chart.timeScale();
  scale.setVisibleLogicalRange({ from: 0, to: 10 }); const fits = chart.fitCalls;
  frame.dispatchEvent(new host.ownerDocument.defaultView.KeyboardEvent('keydown', { key: 'z', bubbles: true }));
  const { from, to } = scale.getVisibleLogicalRange(); expect(to - from).toBeLessThan(10); expect(chart.fitCalls).toBe(fits);
});
it('keeps marker padding out of index drawdown autoscale bounds for both units and styles', () => {
  const { host, chart } = setup(); choose(host.querySelector('[aria-label="Eje X"]'), 'index');
  for (const style of ['line', 'bars']) {
    choose(host.querySelector('[aria-label="Tipo DD"]'), style);
    for (const unit of ['money', 'percent']) {
      choose(host.querySelector('[aria-label="Drawdown"]'), unit);
      const dd = chart.series.find(s => s.paneIndex === 1 && (s.type.kind === 'Baseline' || s.type.kind === 'Histogram'));
      expect(dd.markerOptions).toEqual({ autoScale: false });
      expect(dd.scale.optionCalls.some(call => call.scaleMargins?.bottom > 0)).toBe(true);
    }
  }
});
it('renders a single opening baseline tag', () => {
  const { chart } = setup({ selected_model4_is: { trade_ledger: ledger([trade(1, 10)], 10000) }, final_oos: { trade_ledger: ledger([]) } });
  expect(chart.series[0].priceLines.find(line => line.options.price === 10000).options.axisLabelVisible).toBe(false);
  const labels = [], context = { fillRect() {}, measureText: text => ({ width: text.length * 7 }), fillText: text => labels.push(text) };
  chart.series[0].priceToCoordinate = () => 50;
  chart.series[0].primitives.find(p => p.isOpeningTag).paneViews()[0].renderer().draw({ useMediaCoordinateSpace(draw) { draw({ context, mediaSize: { width: 400, height: 300 } }); } });
  expect(labels).toEqual(['10.000 · inicio']);
});
it('positions drawdown markers after the time grid is populated for both styles', () => {
  const { host, chart, markerState } = setup();
  expect(markerState.at(-1)[0]).toBeGreaterThan(0);
  let series = chart.series.find(item => item.type.kind === 'Baseline');
  expect(series.data).toContainEqual({ time: series.markers[0].time, value: -20 });
  choose(host.querySelector('[role="group"][aria-label="Tipo DD"]'), 'bars');
  expect(markerState.at(-1)[0]).toBeGreaterThan(0);
  series = chart.series.find(item => item.type.kind === 'Histogram' && item.paneIndex === 1);
  expect(series.data).toContainEqual({ time: series.markers[0].time, value: -20 });
});
it('renders compact native selects for every toolbar group', () => {
  const { host } = setup();
  expect(host.querySelectorAll('.equity-chart__control-row select')).toHaveLength(8);
  expect(host.querySelector('[aria-label="Estancamiento"] select').options).toHaveLength(5);
});
it('labels narrow selected stagnation bands and emphasizes the maximum', () => {
  const { host, chart } = setup(); choose(host.querySelector('[role="group"][aria-label="Estancamiento"]'), 'top3');
  const calls = []; chart.timeScale = () => ({ timeToCoordinate: time => (time - Date.UTC(2024, 0, 1) / 1000) / 86400 * 12 });
  const context = { fillRect() {}, fillText(text) { calls.push({ text, font: this.font, ink: this.fillStyle }); } };
  chart.series[0].primitives.at(-1).paneViews()[0].renderer().draw({ useMediaCoordinateSpace(draw) { draw({ context, mediaSize: { height: 300 } }); } });
  expect(calls.some(call => call.text.startsWith('Máx.'))).toBe(true);
  expect(calls.some(call => / d$/.test(call.text))).toBe(true);
});
it('shows ledger-derived rows for the idle data point and crosshair', () => {
  const { host, chart } = setup(); const panel = host.querySelector('.equity-chart__panel-data');
  for (const text of ['Δ vs inicio', 'Dist. máx. histórico', 'Operación #', 'P/L operación']) expect(panel.textContent).toContain(text);
  expect(panel.textContent).toContain('30,00'); chart.moveCrosshair(Date.UTC(2024, 0, 3) / 1000); expect(panel.textContent).toContain('-20,00');
});
it('exposes pane headings and visible drawdown scale', () => {
  const { host, chart } = setup();
  expect(chart.series.find(s => s.type.kind === 'Baseline').options.priceScaleId).toBe('left');
  expect(host.querySelector('.equity-chart__pnl-title').textContent).toContain('P/L por operación');
});
it('toggles fullscreen and supports keyboard shortcuts without intercepting input', async () => {
  const { host, chart } = setup(); const doc = host.ownerDocument, workspace = host.querySelector('.equity-chart__workspace');
  Object.defineProperty(doc, 'fullscreenElement', { value: null, writable: true, configurable: true });
  workspace.requestFullscreen = async () => { doc.fullscreenElement = workspace; doc.dispatchEvent(new doc.defaultView.Event('fullscreenchange')); };
  doc.exitFullscreen = async () => { doc.fullscreenElement = null; doc.dispatchEvent(new doc.defaultView.Event('fullscreenchange')); };
  const full = host.querySelector('[aria-label="Pantalla completa"]'); full.click(); await Promise.resolve(); expect(full.getAttribute('aria-pressed')).toBe('true'); full.click(); await Promise.resolve(); expect(full.getAttribute('aria-pressed')).toBe('false');
  host.querySelector('.equity-chart__frame').dispatchEvent(new doc.defaultView.KeyboardEvent('keydown', { key: 'r', bubbles: true })); expect(host.querySelector('[aria-label="Regla"]').getAttribute('aria-pressed')).toBe('true');
  const before = chart.fitCalls; doc.dispatchEvent(new doc.defaultView.KeyboardEvent('keydown', { key: 'z', bubbles: true })); expect(chart.fitCalls).toBe(before);
  const input = doc.createElement('input'); host.append(input); input.dispatchEvent(new doc.defaultView.KeyboardEvent('keydown', { key: 'r', bubbles: true })); expect(host.querySelector('[aria-label="Regla"]').getAttribute('aria-pressed')).toBe('true');
});
it('handles percentage drawdown without a positive peak', () => {
  const { host } = setup({ selected_model4_is: { trade_ledger: ledger([trade(1, -5)], 0) }, final_oos: { trade_ledger: ledger([], 0) } });
  const errors = []; host.ownerDocument.defaultView.addEventListener('error', event => { errors.push(event.message); event.preventDefault(); });
  click(host, '%'); expect(errors).toEqual([]);
});
it('zooms a ranked stagnation period within one UTC day', () => {
  const { host, chart } = setup({ selected_model4_is: { trade_ledger: ledger([{ ...trade(1, 5), close_time: '2024-01-01T10:00:00Z' }, { ...trade(1, -5), close_time: '2024-01-01T12:00:00Z' }]) }, final_oos: { trade_ledger: ledger([]) } });
  const scale = chart.timeScale(), zooms = []; scale.setVisibleRange = r => zooms.push(r); scale.setVisibleLogicalRange = r => zooms.push(r); chart.timeScale = () => scale;
  click(host, 'Todos'); zooms.length = 0; host.querySelector('.equity-chart__stagnations button').click(); expect(zooms).toHaveLength(1);
});
it('excludes the left price axis when measuring ruler endpoints', () => {
  const { host, chart } = setup(), view = host.ownerDocument.defaultView, frame = host.querySelector('.equity-chart__frame');
  frame.getBoundingClientRect = () => new view.DOMRect(100, 0, 400, 400);
  const priceScale = chart.priceScale; chart.priceScale = (id, pane) => ({ ...priceScale(id, pane), width: () => id === 'left' ? 58 : 0 });
  const scale = chart.timeScale(), coordinates = []; chart.timeScale = () => scale;
  scale.coordinateToTime = x => { coordinates.push(x); return Date.UTC(2024, 0, x < 50 ? 1 : 7) / 1000; };
  host.querySelector('[aria-label="Regla"]').click();
  for (const [type, clientX] of [['pointerdown', 178], ['pointerup', 238]]) frame.dispatchEvent(new view.MouseEvent(type, { bubbles: true, clientX, clientY: 50, button: 0 }));
  expect(coordinates).toEqual([20, 80]);
});
it('measures a drag, clears with Escape and zooms with keyboard', () => {
  const { host, chart } = setup(payload, { resetRangeOnSetData: true });
  const frame = host.querySelector('.equity-chart__frame');
  const scale = chart.timeScale();
  scale.coordinateToTime = x => Date.UTC(2024, 0, x < 50 ? 1 : 7) / 1000;
  host.querySelector('[aria-label="Regla"]').click();
  frame.dispatchEvent(new host.ownerDocument.defaultView.MouseEvent('pointerdown', { bubbles: true, clientX: 10, clientY: 10, button: 0 }));
  frame.dispatchEvent(new host.ownerDocument.defaultView.MouseEvent('pointermove', { bubbles: true, clientX: 100, clientY: 20 }));
  frame.dispatchEvent(new host.ownerDocument.defaultView.MouseEvent('pointerup', { bubbles: true, clientX: 100, clientY: 20 }));
  expect(host.querySelector('.equity-chart__ruler-panel').textContent).toContain('15,00');
  expect(host.querySelector('.equity-chart__ruler-panel').textContent).toContain('6 días');
  expect(host.querySelector('.equity-chart__ruler-panel').textContent).toContain('3 operaciones');
  expect(host.querySelector('.equity-chart__ruler-overlay').textContent).toContain('15,00');
  scale.setVisibleLogicalRange({ from: 0, to: 10 });
  frame.dispatchEvent(new host.ownerDocument.defaultView.KeyboardEvent('keydown', { key: '+', bubbles: true }));
  expect(scale.getVisibleLogicalRange().to - scale.getVisibleLogicalRange().from).toBeLessThan(10);
  frame.dispatchEvent(new host.ownerDocument.defaultView.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  expect(host.querySelector('.equity-chart__ruler-panel').textContent).not.toContain('15,00');
});

it('exports a PNG and handles denied fullscreen', async () => {
  const { host, chart } = setup();
  let downloaded = false;
  chart.takeScreenshot = () => ({ toDataURL: () => { downloaded = true; return 'data:image/png;base64,AA=='; } });
  host.ownerDocument.defaultView.HTMLAnchorElement.prototype.click = () => {};
  host.querySelector('[aria-label="PNG"]').click(); expect(downloaded).toBe(true);
  host.querySelector('.equity-chart__workspace').requestFullscreen = () => Promise.reject(new Error('denied'));
  host.querySelector('[aria-label="Pantalla completa"]').click();
  await Promise.resolve(); await Promise.resolve();
  expect(host.querySelector('[aria-live]').textContent).toContain('Pantalla completa no disponible');
});

it('enables native axis scaling and restores all price scales with Auto without resetting time zoom', () => {
  const { host, chart } = setup();
  expect(chart.options.handleScale.axisPressedMouseMove).toEqual({ price: true, time: true });
  expect(chart.options.handleScale.axisDoubleClickReset).toBe(true);
  expect(host.querySelector('[aria-label="Mover"]').title).toContain('eje');
  const before = chart.fitCalls;
  host.querySelector('button[aria-label="Auto"]').click();
  expect(chart.fitCalls).toBe(before);
  for (let i = 0; i < chart.panes().length; i++) for (const id of ['left', 'right']) expect(chart.priceScaleCalls).toContainEqual({ id, paneIndex: i, options: { autoScale: true } });
});
it('switches drawdown line and bars without changing points, extrema, marker or zoom', () => {
  const { host, chart } = setup();
  const group = host.querySelector('[aria-label="Tipo DD"]');
  expect(group.querySelector('select').value).toBe('line');
  const original = chart.series.find(series => series.type.kind === 'Baseline');
  const points = original.data, marker = original.markers;
  const before = chart.fitCalls;
  choose(group, 'bars');
  const bars = chart.series.find(series => series.type.kind === 'Histogram' && series.paneIndex === 1);
  expect(bars.data).toEqual(points); expect(bars.markers).toEqual(marker);
  expect(chart.fitCalls).toBe(before);
  choose(group, 'line');
  const line = chart.series.find(series => series.type.kind === 'Baseline');
  expect(line.data).toEqual(points); expect(line.markers).toEqual(marker);
});
it('renders evidenced S2 phases, references, drawdown and trade P/L panes', () => {
  const data = { ...payload, selected_model4_is: { ...payload.selected_model4_is, snapshot: { evidence: { snapshot_created_at_utc: '2024-01-08T00:00:00Z' } } } };
  const { host, chart } = setup(data);
  expect(host.querySelector('.equity-chart__snapshot').textContent).toContain('08 ene 2024');
  const balance = chart.series[0];
  expect(balance.data.at(-1).lineColor).toBeTruthy();
  expect(balance.data.at(-1).lineColor).not.toBe(balance.data[1].lineColor);
  expect(balance.options.lastValueVisible).toBe(true);
  expect(balance.priceLines.some(line => line.options.price === 100 && line.options.title === 'inicio')).toBe(true);
  expect(balance.primitives.some(primitive => primitive.isPhaseDivider)).toBe(true);
  const dd = chart.series.find(series => series.type.kind === 'Baseline');
  expect(dd.options.priceScaleId).toBe('left');
  expect(dd.markers[0].text).toContain('Máx.');
  const pnl = chart.series.find(series => series.type.kind === 'Histogram');
  expect(pnl.paneIndex).toBe(2);
  expect(pnl.data.map(point => point.value)).toEqual([10, -20, 5, 30]);
  click(host, 'N.º operación');
  expect(chart.series.find(series => series.type.kind === 'Histogram').data.map(point => point.time)).toEqual([1, 2, 3, 4]);
  click(host, 'Cortos');
  expect(chart.series.find(series => series.type.kind === 'Histogram').data.map(point => point.value)).toEqual([-20]);
});
it('hides per-trade bars for colliding times and unavailable ledger evidence', () => {
  const same = [{ ...trade(1, 4), close_time: '2024-01-01T10:00:00Z' }, { ...trade(1, -2), close_time: '2024-01-01T10:00:00Z' }];
  const instance = setup({ selected_model4_is: { trade_ledger: ledger(same) } });
  expect(instance.chart.series.some(series => series.type.kind === 'Histogram')).toBe(false);
  click(instance.host, 'IS');
  expect(instance.chart.series.some(series => series.type.kind === 'Histogram')).toBe(false);
  expect(instance.host.textContent).toContain('P/L por operación disponible en eje N.º operación');
  click(instance.host, 'N.º operación');
  expect(instance.chart.series.find(series => series.type.kind === 'Histogram').data.map(point => point.value)).toEqual([4, -2]);
  click(instance.host, 'Completa');
  expect(instance.chart.series.some(series => series.type.kind === 'Histogram')).toBe(false);
});
it('offers the S1 terminal controls, evidence header, sign colors and display-only high-water mark', () => {
  const { host, chart } = setup({ ...payload, identity: { symbol: 'EURUSD', timeframe: 'H1' } });
  expect(host.querySelector('.equity-chart__header').textContent).toContain('EURUSD · H1');
  expect(host.querySelectorAll('.equity-chart__control-row')).toHaveLength(1);
  const hwm = host.querySelector('[aria-label="Máx. histórico"]');
  expect(hwm.title).toBe('High-water mark: máximo balance alcanzado hasta cada punto (balance − drawdown). Derivado para visualización.');
  const rail = host.querySelector('[aria-label="Herramientas del gráfico"]');
  expect(rail.querySelector('[aria-label="Mover"]').getAttribute('aria-pressed')).toBe('true');
  for (const name of ['Regla', 'PNG', 'Pantalla completa']) expect(rail.querySelector(`[aria-label="${name}"]`).disabled).toBe(false);
  const before = chart.fitCalls; rail.querySelector('[aria-label="Restablecer"]').click(); expect(chart.fitCalls).toBe(before + 1);
  expect(host.querySelector('.equity-chart__net').classList.contains('sign-positive')).toBe(true);
  expect(host.querySelector('.equity-chart__drawdown').classList.contains('sign-negative')).toBe(true);
  const original = chart.series[0].data.map(point => point.value);
  choose(hwm, 'on');
  const line = chart.series.find(series => series.options.title === 'Máx. histórico');
  expect(line.data.map(point => point.value)).toEqual([100, 110, 110, 110, 125]);
  expect(chart.series[0].data.map(point => point.value)).toEqual(original);
  choose(hwm, 'off');
  expect(chart.series.some(series => series.options.title === 'Máx. histórico')).toBe(false);
});
it('calculates visible-range balance and trade counts from the logical range', () => {
  const { host, chart } = setup(payload, { resetRangeOnSetData: true });
  click(host, 'N.º operación');
  chart.timeScale().setVisibleLogicalRange({ from: 1, to: 3 });
  choose(host.querySelector('[role="group"][aria-label="Tendencia"]'), 'on');
  const panel = host.querySelector('.equity-chart__panel');
  expect(panel.textContent).toContain('-15,00');
  expect([...panel.querySelectorAll('.equity-chart__range dd')].map(node => node.textContent)).toEqual(['-15,00', '-5,00', '3', '2']);
});
it('provides a live data window and derived visible-range disclosure', () => {
  const { host, chart } = setup();
  const panel = host.querySelector('.equity-chart__panel');
  expect(panel.textContent).toContain('Ventana de datos');
  expect(panel.textContent).toContain('Rango visible');
  expect(panel.textContent).toContain('Derivado para visualización');
  expect(panel.textContent).toContain('125,00');
  chart.moveCrosshair(Date.UTC(2024, 0, 3) / 1000);
  expect(panel.textContent).toContain('90,00');
});
it('uses daily spacing, final daily balance and worst intraday drawdown while retaining index trades', () => {
  const data = { selected_model4_is: { trade_ledger: ledger([
    { ...trade(1, 10), close_time: '2024-01-01T01:00:00Z' },
    { ...trade(1, -8), close_time: '2024-01-01T12:00:00Z' },
    { ...trade(1, 6), close_time: '2024-01-01T20:00:00Z' }, trade(7, 2),
  ]) } };
  const { host, chart } = setup(data); click(host, 'IS');
  const grid = chart.series.find(series => series.options.visible === false);
  expect(grid.data).toContainEqual({ time: Date.UTC(2024, 0, 4) / 1000 });
  expect(chart.series[0].data.map(point => point.value)).toEqual([100, 108, 110]);
  expect(chart.series[1].data.map(point => point.value)).toEqual([0, -8, 0]);
  expect(host.textContent).toContain('drawdown = peor del día');
  expect(host.querySelector('.equity-chart__drawdown').textContent).toContain('-8,00');
  click(host, 'N.º operación');
  expect(grid.data).toEqual([]);
  expect(chart.series[0].data.map(point => point.value)).toEqual([100, 110, 102, 108, 110]);
});
it('replaces unavailable and no-trade plots with a compact state and placeholder KPIs', () => {
  const { host } = setup({ selected_model4_is: { trade_ledger: ledger([trade(1, 10)]) } });
  expect(host.querySelector('.equity-chart__frame').hidden).toBe(true);
  expect(host.querySelector('.equity-chart__empty').textContent).toContain('Selecciona IS u OOS');
  expect([...host.querySelectorAll('.equity-chart__summary strong')].every(item => item.textContent === '—')).toBe(true);
  click(host, 'IS'); expect(host.querySelector('.equity-chart__frame').hidden).toBe(false);
  click(host, 'Cortos'); expect(host.querySelector('.equity-chart__empty').textContent).toContain('Sin operaciones');
});
it('shows only drawn legend keys and titles the drawdown pane', () => {
  const { host } = setup();
  const legend = host.querySelector('.equity-chart__legend');
  expect(legend.textContent).toContain('Balance');
  expect(legend.textContent).toContain('OOS');
  expect(legend.textContent).not.toContain('Estancamiento');
  expect(legend.textContent).not.toContain('Tendencia');
  expect(host.querySelector('.equity-chart__pane-title').textContent).toBe('Drawdown');
  choose(host.querySelector('[role="group"][aria-label="Estancamiento"]'), 'max');
  choose(host.querySelector('[role="group"][aria-label="Tendencia"]'), 'on');
  expect(legend.textContent).toContain('Estancamiento'); expect(legend.textContent).toContain('Tendencia');
  click(host, '%'); expect(host.querySelector('.equity-chart__pane-title').textContent).toBe('Drawdown (%)');
  choose(host.querySelector('[role="group"][aria-label="Drawdown"]'), 'off');
  expect(host.querySelector('.equity-chart__pane-title').hidden).toBe(true);
});
it('uses contrasting theme ink, page font and separate rows for band labels', () => {
  const { host, chart } = setup({ ...payload, final_oos: { trade_ledger: ledger([trade(7, 10), trade(9, -1)], 200) } });
  choose(host.querySelector('[role="group"][aria-label="Estancamiento"]'), 'max');
  const calls = [];
  chart.timeScale = () => ({ timeToCoordinate: time => time / 864, fitContent() {} });
  const context = { fillRect() {}, fillText(text, x, y) { calls.push({ text, y, font: this.font, ink: this.fillStyle }); } };
  for (const primitive of chart.series[0].primitives.filter(item => !item.isPhaseDivider)) primitive.paneViews()[0].renderer().draw({ useMediaCoordinateSpace(draw) { draw({ context, mediaSize: { height: 300 } }); } });
  expect(calls.map(call => call.text)).toEqual(['OOS', 'Máx. 8 días']);
  expect(calls[0].y).not.toBe(calls[1].y);
  expect(calls[0].ink).toBe(calls[1].ink);
  expect(calls[0].font).toContain(host.ownerDocument.defaultView.getComputedStyle(host).fontFamily || 'sans-serif');
});
it('labels binary overlays in Spanish and spells out Estancamiento', () => {
  const { host } = setup();
  expect([...host.querySelectorAll('[aria-label="Estancamiento"] option')].map(button => button.textContent)).toEqual(['No', 'Máximo', 'Top 3', 'Top 5', 'Todos']);
  expect([...host.querySelectorAll('[aria-label="Tendencia"] option')].map(button => button.textContent)).toEqual(['No', 'Sí']);
  expect(host.querySelector('[aria-label="Estancamiento"] > span').textContent).toBe('Estancamiento');
});
it('ranks selected stagnation periods and zooms their time range', () => {
  const data = { selected_model4_is: { trade_ledger: ledger([trade(1, 10), trade(3, 10), trade(7, 10), trade(9, -1)]) } };
  const { host, chart } = setup(data, { resetRangeOnSetData: true });
  click(host, 'IS');
  const group = host.querySelector('[aria-label="Estancamiento"]');
  choose(group, 'top3');
  const list = host.querySelector('.equity-chart__stagnations');
  expect(list.textContent).toContain('derivado para visualización');
  expect([...list.querySelectorAll('button')].map(b => b.textContent)).toEqual(['1 · 3 ene 2024 – 7 ene 2024 · 4 días', '2 · 1 ene 2024 – 3 ene 2024 · 2 días', '3 · 7 ene 2024 – 9 ene 2024 · 2 días']);
  let range; chart.timeScale().setVisibleRange = value => { range = value; };
  list.querySelector('button').click();
  expect(range).toEqual({ from: Date.UTC(2024, 0, 3) / 1000, to: Date.UTC(2024, 0, 7) / 1000 });
  choose(group, 'max'); expect(list.querySelectorAll('button')).toHaveLength(1);
  choose(group, 'off'); expect(list.querySelectorAll('button')).toHaveLength(0);
});

it('recreates drawdown with current theme tokens after a theme switch', async () => {
  const { host, chart, mounted } = setup();
  const html = host.ownerDocument.documentElement;
  html.style.setProperty('--red', '#123456'); html.setAttribute('data-theme', 'light');
  await Promise.resolve();
  expect(chart.series.find(series => series.type.kind === 'Baseline').options.bottomLineColor).toBe('#123456');
  choose(host.querySelector('[role="group"][aria-label="Drawdown"]'), 'off');
  choose(host.querySelector('[role="group"][aria-label="Drawdown"]'), 'money');
  expect(chart.series.find(series => series.type.kind === 'Baseline').options.bottomLineColor).toBe('#123456');
  mounted.dispose();
});
it('clears the old keyboard crosshair when the selected data changes', () => {
  const { host, chart } = setup();
  const frame = host.querySelector('.equity-chart__frame');
  frame.dispatchEvent(new host.ownerDocument.defaultView.KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
  const before = chart.clearedCrosshair;
  click(host, 'IS');
  expect(chart.clearedCrosshair).toBeGreaterThan(before);
  expect(host.querySelector('[aria-live]').textContent).toBe('');
});
it('restores the visible logical range when an overlay rebuilds data', () => {
  const { host, chart } = setup(payload, { resetRangeOnSetData: true });
  const scale = chart.timeScale(); scale.setVisibleLogicalRange({ from: 1.5, to: 4.5 });
  choose(host.querySelector('[role="group"][aria-label="Tendencia"]'), 'on');
  expect(scale.getVisibleLogicalRange()).toEqual({ from: 1.5, to: 4.5 });
});
it('gives the selected segment a visible accent outline and fill', () => {
  const css = readFileSync('report/final-results/page.css', 'utf8');
  const rule = css.match(/\.seg \.seg__btn\[aria-pressed="true"\] \{([^}]+)\}/)?.[1];
  expect(rule).toContain('background:');
  expect(rule).toContain('box-shadow: inset 0 0 0 1px var(--balance)');
});
it('preserves zoom when overlays change and moves the keyboard crosshair', () => {
  const { host, chart } = setup();
  const before = chart.fitCalls;
  choose(host.querySelector('[role="group"][aria-label="Tendencia"]'), 'on');
  choose(host.querySelector('[role="group"][aria-label="Estancamiento"]'), 'max');
  click(host, '%');
  expect(chart.fitCalls).toBe(before);
  host.querySelector('.equity-chart__frame').dispatchEvent(new host.ownerDocument.defaultView.KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
  expect(chart.crosshairCalls.length).toBe(1);
  chart.moveCrosshair(1704067200);
  expect(host.querySelector('[aria-live="polite"]')).not.toBeNull();
});
it('uses left scales, a single drawdown color, trend and zoom reset', () => {
  const { host, chart } = setup();
  expect(chart.options.leftPriceScale.visible).toBe(true);
  expect(chart.options.rightPriceScale.visible).toBe(false);
  expect(chart.series[0].options.priceScaleId).toBe('left');
  expect(chart.series[1].options.priceScaleId).toBe('left');
  expect(chart.series[1].type.kind).toBe('Baseline');
  expect(chart.series[1].options.bottomLineColor).toBeTruthy();
  expect(chart.series[1].options.bottomFillColor2).toContain('0.35');
  expect(chart.series[1].options.baseValue.price).toBe(0);
  const trend = host.querySelector('[aria-label="Tendencia"]');
  choose(trend, 'on');
  expect(chart.series.find(s => s.type.kind === 'Line' && s.options.visible !== false).data).toHaveLength(chart.series[0].data.length);
  expect(host.textContent).toContain('R²');
  choose(trend, 'off');
  expect(chart.series.some(s => s.type.kind === 'Line' && s.options.visible !== false)).toBe(false);
  const before = chart.fitCalls;
  host.querySelector('[aria-label="Restablecer"]').click();
  expect(chart.fitCalls).toBe(before + 1);
  expect(chart.priceScaleCalls.some(c => c.options.autoScale === true)).toBe(true);
});

it('formats ticks by scale range and styles the legend, separator and KPIs', () => {
  const { host, chart } = setup();
  const balance = chart.series[0], drawdown = chart.series[1];
  balance.scale.getVisibleRange = () => ({ from: 10000, to: 15000 });
  expect(balance.options.priceFormat.formatter(15200)).toBe('15.200,00');
  expect(balance.options.priceFormat.tickmarksFormatter([10000, 15200])).toEqual(['10.000', '15.200']);
  balance.scale.getVisibleRange = () => ({ from: 10, to: 20 });
  expect(balance.options.priceFormat.formatter(15.2)).toBe('15,20');
  expect(drawdown.scale.optionCalls.some(call => call.scaleMargins?.bottom > 0)).toBe(true);
  expect(chart.options.layout.panes.separatorColor).toBeTruthy();
  expect(host.querySelector('.equity-chart__panel-data').textContent).toContain('07 ene 2024 00:00');
  expect(host.querySelector('.equity-chart__net').textContent).toContain('+25,00');
  const grouped = setup({ selected_model4_is: { trade_ledger: ledger([trade(1, 3925.53)]) } });
  click(grouped.host, 'IS');
  expect(grouped.host.querySelector('.equity-chart__net').textContent).toContain('+3.925,53');
  grouped.mounted.dispose();
  expect(host.querySelector('.equity-chart__drawdown').textContent).toContain('-20,00');
});

it('uses displayed time peaks and starts at the initial balance', () => {
  const same = [{ ...trade(1, 50) }, { ...trade(1, -30) }, trade(3, -10)];
  const instance = setup({ selected_model4_is: { trade_ledger: ledger(same) } }); click(instance.host, 'IS');
  expect(instance.chart.series[0].data.map(p => p.value)).toEqual([100, 120, 110]);
  expect(instance.chart.series[1].data.map(p => p.value)).toEqual([0, -30, -40]);
});
it('provides attribution, localized tooltip, empty state and keyboard alternative', () => {
  const run = { trade_ledger: ledger([trade(1, 13825.53)]), snapshot: { context: { currency: { status: 'available', value: 'USD' } } } };
  const { host, chart } = setup({ selected_model4_is: run }); click(host, 'IS');
  expect(host.querySelector('a[href="https://www.tradingview.com/"]').textContent).toContain('TradingView');
  expect(host.querySelector('[style]')).toBeNull();
  const frame = host.querySelector('.equity-chart__frame'); expect(frame.getAttribute('aria-label')).toBeTruthy(); expect(frame.tabIndex).toBe(0);
  expect(host.textContent).toContain('Estancamiento');
  frame.dispatchEvent(new host.ownerDocument.defaultView.KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
  expect(host.querySelector('[aria-live]').textContent).toContain('USD');
  chart.moveCrosshair(Date.UTC(2024, 0, 1) / 1000);
  expect(host.querySelector('.equity-chart__panel-data').textContent).toContain('13.925,53 USD');
  expect(host.querySelector('[aria-live="polite"]')).not.toBeNull();
  click(host, 'Cortos'); expect(host.textContent).toContain('Sin operaciones para esta dirección');
});
it('renders controls and recomputes sample, direction and axis', () => {
  const { host, chart, mounted } = setup();
  expect(chart.series[0].data.map(p => p.value)).toEqual([100, 110, 90, 95, 125]);
  click(host, 'IS'); click(host, 'Cortos'); click(host, 'N.º operación');
  expect(chart.series[0].data).toEqual([{ time: 0, value: 100 }, { time: 1, value: 80 }]);
  expect(host.querySelector('select[data-key="sample"]').value).toBe('is');
  mounted.dispose();
});
it('marks OOS only in complete, toggles drawdown and stagnation', () => {
  const { host, chart, mounted } = setup();
  expect(chart.series[0].primitives.length).toBeGreaterThan(0);
  expect(host.querySelector('.equity-chart__oos').hidden).toBe(false);
  const money = chart.series[1].data[2].value;
  click(host, '%'); expect(chart.series[1].data[2].value).not.toBe(money);
  expect(chart.series[1].options.priceFormat.formatter(-4.8)).toBe('-4,8 %');
  choose(host.querySelector('[role="group"][aria-label="Estancamiento"]'), 'max'); expect(host.textContent).toContain('Estancamiento más largo: 6 días (01 ene 2024 → 07 ene 2024)');
  click(host, 'IS'); expect(host.querySelector('.equity-chart__oos').hidden).toBe(true);
  click(host, 'Off'); expect(chart.series.filter(s => s.type.kind === 'Baseline')).toHaveLength(0);
  chart.moveCrosshair(1704240000); expect(host.querySelector('.equity-chart__panel-data').textContent).toContain('Drawdown-20,00');
  mounted.dispose(); expect(chart.removed).toBe(true); expect(host.querySelector('.equity-chart')).toBeNull();
});
it('discloses missing evidence, FIFO and missing baseline', () => {
  const missing = setup({ selected_model4_is: { trade_ledger: ledger([trade(1, 1)]) } });
  expect(missing.host.textContent).toContain('no disponible');
  click(missing.host, 'IS'); click(missing.host, 'Completa'); click(missing.host, 'Off');
  expect(missing.chart.series.filter(s => s.type.kind === 'Baseline')).toHaveLength(0); missing.mounted.dispose();
  const data = { selected_model4_is: { trade_ledger: ledger([{ ...trade(1, 1), fifo_assumed: true }], null) } };
  const instance = setup(data); click(instance.host, 'IS');
  expect(instance.host.textContent).toContain('FIFO'); expect(instance.host.textContent).toContain('Saldo inicial no disponible');
  expect(instance.host.querySelector('select[data-key="drawdown"] option[value="percent"]').disabled).toBe(true);
  expect(instance.host.textContent).toContain('drawdown porcentual no disponible');
  click(instance.host, 'Largos'); expect(instance.host.textContent).toContain('Balance reconstruido');
  instance.mounted.dispose();
});

it('uses trade nets when the opening balance is missing despite retained closing balances', () => {
  const retained = ledger([trade(1, 10), trade(3, -20)], 10000); retained.initial_balance = null;
  const instance = setup({ selected_model4_is: { trade_ledger: retained } }); click(instance.host, 'IS');
  expect(instance.host.querySelector('.equity-chart__net').textContent).toBe('-10,00');
  expect(instance.host.querySelector('select[data-key="drawdown"] option[value="percent"]').disabled).toBe(true);
});
it('refuses a combined curve for different currencies and restores single samples', () => {
  const run = (amount, value) => ({ trade_ledger: ledger([trade(1, amount)]), currency: { status: 'available', value } });
  const instance = setup({ selected_model4_is: run(10, 'USD'), final_oos: run(20, 'EUR') });
  expect(instance.host.textContent).toContain('monedas diferentes');
  expect(instance.chart.series[0].data).toEqual([]);
  expect([...instance.host.querySelectorAll('.equity-chart__summary strong')].map(node => node.textContent)).toEqual(['—', '—', '—', '—', '—']);
  click(instance.host, 'IS'); expect(instance.host.querySelector('.equity-chart__net').textContent).toContain('USD');
  click(instance.host, 'OOS'); expect(instance.host.querySelector('.equity-chart__net').textContent).toContain('EUR');
  click(instance.host, 'Completa'); expect(instance.chart.series[0].data).toEqual([]);
});
it('uses wall-clock timestamps, localized price formatting and compact controls', () => {
  const previous = process.env.TZ; process.env.TZ = 'America/New_York';
  try {
    const instance = setup({ selected_model4_is: { trade_ledger: ledger([{ ...trade(1, 1), close_time: '2024-01-01T23:30:00' }]) } });
    click(instance.host, 'IS');
    expect(instance.chart.series[0].data[1].time).toBe(Date.UTC(2024, 0, 1) / 1000);
    expect(instance.chart.series[0].options.priceFormat.formatter(13925.53)).toBe('13.925,53');
    expect(instance.chart.options.layout.attributionLogo).toBe(false);
    expect(instance.host.querySelector('.equity-chart__controls').classList.contains('equity-chart__controls--compact')).toBe(true);
    expect(instance.host.querySelector('[style]')).toBeNull();
    instance.mounted.dispose();
  } finally { if (previous === undefined) delete process.env.TZ; else process.env.TZ = previous; }
});
