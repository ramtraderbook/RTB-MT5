import { it, expect } from 'vitest';
import { JSDOM } from 'jsdom';
import { readFileSync } from 'node:fs';
import { mountBreakdowns } from './breakdowns-panel.mjs';
const ledger = net => ({ status: 'available', initial_balance: 100, trades: [{ net, direction: 'long', open_time: '2024-01-01T00:00:00Z', close_time: '2024-01-01T01:00:00Z', duration_seconds: 3600 }] });
it('switches samples and exposes bar values, then disposes', () => {
  const doc = new JSDOM('<div id="host"></div>').window.document;
  const host = doc.querySelector('#host');
  const panel = mountBreakdowns(host, { selected_model4_is: { trade_ledger: ledger(10) }, final_oos: { trade_ledger: ledger(-4) } });
  expect(host.querySelector('[aria-pressed="true"]').textContent).toBe('Completa');
  expect(host.querySelector('.breakdowns__bar[aria-label]').getAttribute('aria-label')).toContain('6');
  [...host.querySelectorAll('button')].find(x => x.textContent === 'OOS').click();
  expect(host.querySelector('[aria-pressed="true"]').textContent).toBe('OOS');
  expect(host.querySelector('.breakdowns__bar[aria-label]').getAttribute('aria-label')).toContain('-4');
  panel.dispose(); expect(host.children).toHaveLength(0);
});
it('labels net profit factor, handles no losses and refuses to combine unlike currencies', () => {
  const doc = new JSDOM('<div></div>').window.document; const host = doc.querySelector('div');
  const run = (value, currency) => ({ trade_ledger: ledger(value), snapshot: { context: { currency: { status: 'available', value: currency } } } });
  mountBreakdowns(host, { selected_model4_is: run(10, 'USD'), final_oos: run(-4, 'EUR') });
  expect(host.textContent).toContain('monedas diferentes'); expect(host.querySelector('table')).toBeNull();
  [...host.querySelectorAll('button')].find(x => x.textContent === 'IS').click();
  expect(host.textContent).toContain('Factor de beneficio (neto)'); expect(host.textContent).toContain('Sin pérdidas'); expect(host.textContent).toContain('USD');
  expect(host.querySelector('.breakdowns__scroll').getAttribute('role')).toBe('region');
  expect(host.querySelector('.breakdowns__bar').getAttribute('role')).toBe('group');
});
it('uses segmented controls and accessible diverging columns with grouped signed values', () => {
  const host = new JSDOM('<div></div>').window.document.querySelector('div');
  const negative = ledger(-4000); negative.trades[0].open_time = '2024-02-01T00:00:00Z'; negative.trades[0].close_time = '2024-02-01T01:00:00Z';
  mountBreakdowns(host, { selected_model4_is: { trade_ledger: ledger(3925.53) }, final_oos: { trade_ledger: negative } });
  expect(host.querySelector('.seg .seg__btn')).not.toBeNull();
  expect(host.textContent).toContain('+3.925,53');
  const positive = host.querySelector('.breakdowns__plot .breakdowns__positive');
  const negativeBar = host.querySelector('.breakdowns__plot .breakdowns__negative');
  const baseline = Number(host.querySelector('.breakdowns__plot .breakdowns__zero').getAttribute('y1'));
  expect(Number(positive.getAttribute('y'))).toBeLessThan(baseline);
  expect(Number(negativeBar.getAttribute('y'))).toBe(baseline);
  const charts = [...host.querySelectorAll('.breakdowns__chart')];
  expect(charts).toHaveLength(4);
  expect(charts.map(chart => chart.querySelectorAll('tbody tr').length)).toEqual([7, 6, 12, 24]);
  for (const chart of charts) {
    const values = chart.querySelector('.breakdowns__bucket-values');
    expect(values.tabIndex).toBe(-1);
    expect(values.querySelector('tbody tr').children).toHaveLength(3);
    expect(values.querySelector('tbody tr td:last-child').textContent).toMatch(/^\d+$/);
  }
  expect(charts[2].querySelector('tbody').textContent).toContain('+3.925,53');
  expect(positive.closest('g').querySelector('title').textContent).toContain('1 operaciones');
  expect(host.querySelector('[style]')).toBeNull();
});
it('shows a readable signed scale and aligned proportional net tracks', () => {
  const host = new JSDOM('<div></div>').window.document.querySelector('div');
  const negative = ledger(-4000); negative.trades[0].open_time = '2024-02-01T00:00:00Z'; negative.trades[0].close_time = '2024-02-01T01:00:00Z';
  mountBreakdowns(host, { selected_model4_is: { trade_ledger: ledger(3925.53) }, final_oos: { trade_ledger: negative } });
  const charts = [...host.querySelectorAll('.breakdowns__chart')];
  expect(charts).toHaveLength(4);
  expect([...charts[2].querySelectorAll('.breakdowns__axis text')].map(t => t.textContent)).toEqual(['4.000', '2.000', '0', '-2.000', '-4.000']);
  expect(charts[3].querySelectorAll('.breakdowns__labels > span')).toHaveLength(24);
  expect(host.querySelectorAll('.breakdowns__mini-track')).toHaveLength(3);
  expect(host.querySelector('[style]')).toBeNull();
});
it('uses one-sided scales when values have only one sign and labels PF', () => {
  const host = new JSDOM('<div></div>').window.document.querySelector('div');
  mountBreakdowns(host, { selected_model4_is: { trade_ledger: ledger(100) }, final_oos: { trade_ledger: ledger(50) } });
  const chart = host.querySelector('.breakdowns__chart');
  expect([...chart.querySelectorAll('.breakdowns__axis text')].map(t => t.textContent)).toEqual(['150', '100', '50', '0']);
  expect(Number(chart.querySelector('.breakdowns__zero').getAttribute('y1'))).toBe(119);
  const pf = [...host.querySelectorAll('th')].find(th => th.textContent === 'PF neto');
  expect(pf.title).toBe('Factor de beneficio (neto)');
  expect(host.querySelector('.breakdowns__caption').textContent).toContain('PF neto');
});
it('aligns accessible bucket values and counts with focusable bars', () => {
  const host = new JSDOM('<div></div>').window.document.querySelector('div');
  mountBreakdowns(host, { selected_model4_is: { trade_ledger: ledger(100) }, final_oos: { trade_ledger: ledger(50) } });
  const chart = host.querySelector('.breakdowns__chart');
  expect(chart.querySelector('.breakdowns__bar').getAttribute('tabindex')).toBe('0');
  expect(chart.querySelector('.breakdowns__value')).not.toBeNull();
  expect(chart.querySelector('.breakdowns__labels small').textContent).toBe('2');
  expect(chart.querySelectorAll('.breakdowns__axis text').length).toBe(chart.querySelectorAll('.breakdowns__gridline, .breakdowns__plot > .breakdowns__zero').length);
  expect(host.querySelector('.breakdowns__net .breakdowns__mini-track')).not.toBeNull();
  expect(host.textContent).toContain('Dirección y rachas');
});
it('sizes plots to their container and disconnects the resize observer', () => {
  const dom = new JSDOM('<div></div>'); const host = dom.window.document.querySelector('div');
  let observer;
  dom.window.ResizeObserver = class { constructor(callback) { this.callback = callback; this.targets = []; observer = this; } observe(target) { this.targets.push(target); } disconnect() { this.disconnected = true; } };
  const panel = mountBreakdowns(host, { selected_model4_is: { trade_ledger: ledger(100) }, final_oos: { trade_ledger: ledger(50) } });
  expect(observer.targets).toHaveLength(4);
  const target = observer.targets[0];
  observer.callback([{ target, contentRect: { width: 320 } }]);
  expect(target.querySelector('svg').getAttribute('viewBox')).toBe('0 0 320 140');
  observer.callback([{ target, contentRect: { width: 500 } }]);
  expect(target.querySelector('svg').getAttribute('viewBox')).toBe('0 0 500 140');
  panel.dispose(); expect(observer.disconnected).toBe(true);
});
it('reserves room for negative values above the x-label region', () => {
  const host = new JSDOM('<div></div>').window.document.querySelector('div');
  mountBreakdowns(host, { selected_model4_is: { trade_ledger: ledger(-10000) }, final_oos: { trade_ledger: ledger(-10000) } });
  const plot = host.querySelector('.breakdowns__plot');
  const value = plot.querySelector('.breakdowns__negative').parentNode.querySelector('.breakdowns__value');
  expect(Number(value.getAttribute('y')) + 11).toBeLessThanOrEqual(140);
});
it('maps breakdown bar classes to the signed profit and loss tokens', () => {
  const css = readFileSync('report/final-results/page.css', 'utf8');
  expect(css).toMatch(/\.breakdowns__positive\s*\{\s*fill:\s*var\(--green\)/);
  expect(css).toMatch(/\.breakdowns__negative\s*\{\s*fill:\s*var\(--red\)/);
});
it('thins crowded values on resize and restores them when space returns', () => {
  const dom = new JSDOM('<div></div>'); const host = dom.window.document.querySelector('div'); let observer;
  dom.window.ResizeObserver = class { constructor(cb) { this.cb = cb; observer = this; } observe() {} disconnect() {} };
  const trades = Array.from({ length: 7 }, (_, i) => ({ ...ledger(123456).trades[0], open_time: `2024-01-0${i + 1}T00:00:00Z`, close_time: `2024-01-0${i + 1}T01:00:00Z` }));
  mountBreakdowns(host, { selected_model4_is: { trade_ledger: { status: 'available', trades } }, final_oos: { trade_ledger: { status: 'available', trades: [] } } });
  const plot = host.querySelector('.breakdowns__day .breakdowns__plot-content');
  observer.cb([{ target: plot, contentRect: { width: 140 } }]);
  const values = [...plot.querySelectorAll('.breakdowns__value')];
  expect(values.some(value => value.getAttribute('visibility') === 'hidden')).toBe(true);
  expect(host.querySelector('.breakdowns__day .breakdowns__bar').getAttribute('aria-label')).toContain('123.456');
  observer.cb([{ target: plot, contentRect: { width: 1000 } }]);
  expect(values.every(value => value.getAttribute('visibility') !== 'hidden')).toBe(true);
});
it('thins month and hour labels together with counts and restores them on resize', () => {
  const dom = new JSDOM('<div></div>'); const host = dom.window.document.querySelector('div'); let observer;
  dom.window.ResizeObserver = class { constructor(cb) { this.cb = cb; observer = this; } observe() {} disconnect() {} };
  mountBreakdowns(host, { selected_model4_is: { trade_ledger: ledger(123) }, final_oos: { trade_ledger: ledger(50) } });
  for (const selector of ['.breakdowns__month', '.breakdowns__hour']) {
    const chart = host.querySelector(selector), plot = chart.querySelector('.breakdowns__plot-content');
    observer.cb([{ target: plot, contentRect: { width: 140 } }]);
    const items = [...chart.querySelectorAll('.breakdowns__labels > span')];
    expect(items.filter(item => item.classList.contains('breakdowns__label--hidden')).length).toBeGreaterThan(0);
    expect(items.filter(item => !item.classList.contains('breakdowns__label--hidden')).length).toBeGreaterThan(0);
    expect(chart.querySelectorAll('.breakdowns__bucket-values tbody tr')).toHaveLength(items.length);
    expect(chart.querySelectorAll('.breakdowns__bar[aria-label]')).toHaveLength(items.length);
    observer.cb([{ target: plot, contentRect: { width: 1000 } }]);
    expect(items.filter(item => item.classList.contains('breakdowns__label--hidden'))).toHaveLength(selector.includes('hour') ? 12 : 0);
  }
});
it('shows missing evidence rather than charts', () => {
  const doc = new JSDOM('<div></div>').window.document; const host = doc.querySelector('div');
  mountBreakdowns(host, {}); expect(host.textContent).toContain('No disponible'); expect(host.querySelector('.breakdowns__bar')).toBeNull();
});

it('renders currency and CSP-safe bars without style attributes', () => {
  const doc = new JSDOM('<div></div>').window.document; const host = doc.querySelector('div');
  const run = { trade_ledger: ledger(13925.53), receipt_context: { currency: { status: 'available', value: 'USD' } } };
  const panel = mountBreakdowns(host, { selected_model4_is: run, final_oos: run });
  expect(host.querySelector('.breakdowns__bar').textContent).toContain('USD');
  expect(host.querySelector('tbody').textContent).toContain('USD');
  expect(host.querySelector('[style]')).toBeNull();
  expect(host.textContent).not.toContain('serializadas en UTC');
  panel.dispose();
});

it('renders Completa with a visible notice when IS and OOS share broker server clock', () => {
  const doc = new JSDOM('<div></div>').window.document; const host = doc.querySelector('div');
  const serverLedger = (net, day) => ({
    status: 'available',
    clock: 'broker_server_naive_unknown_offset',
    initial_balance: 100,
    trades: [{ net, direction: 'long', open_time: `2024-01-0${day}T09:00:00`, close_time: `2024-01-0${day}T10:00:00`, duration_seconds: 3600 }],
  });
  const panel = mountBreakdowns(host, {
    selected_model4_is: { trade_ledger: serverLedger(10, 1) },
    final_oos: { trade_ledger: serverLedger(5, 2) },
  });
  expect(host.querySelector('table')).not.toBeNull();
  expect(host.textContent).toContain('IS y OOS combinados sobre reloj del servidor del bróker; desfase UTC desconocido.');
  panel.dispose();
});
