import { it, expect } from 'vitest';
import { JSDOM } from 'jsdom';
import { readFileSync } from 'node:fs';
import { mountTradesTable } from './trades-table.mjs';

const trade = (sequence, net, close_time, direction = 'long', symbol = 'XAUUSD') => ({ sequence, ticket: sequence, symbol, direction, open_time: '2022-01-05T12:00:00', open_price: 1817.8300000000002, volume: 0.1, close_time, close_price: 1818.5, commission: -1, swap: -0.5, net, balance_after: 100 + net, close_comment: '<exit>', duration_seconds: 101100, fifo_assumed: sequence === 1 });
const available = trades => ({ status: 'available', trades });
const payload = { selected_model4_is: { trade_ledger: available([trade(1, 10, '2022-01-07T12:00:00'), trade(2, -20, '2022-01-06T12:00:00', 'short', 'EURUSD')]) }, final_oos: { trade_ledger: available([trade(3, 5, '2022-01-08T12:00:00')]) } };
function setup(data = payload) { const host = new JSDOM('<div></div>').window.document.querySelector('div'); const mounted = mountTradesTable(host, data); return { host, mounted }; }
const rows = host => [...host.querySelectorAll('tbody tr')];
const values = (host, column) => rows(host).map(row => row.cells[column].textContent.trim());
const header = (host, label) => [...host.querySelectorAll('th button')].find(button => (button.getAttribute('aria-label') || button.textContent).includes(label));
const filter = (host, group, label) => [...host.querySelectorAll(`[aria-label="${group}"] button`)].find(button => button.textContent === label);
it('renders compact segmented filters, summary and semantic table cells without inline styles', () => {
  const currency = { status: 'available', value: 'USD' };
  const { host } = setup({ selected_model4_is: { ...payload.selected_model4_is, currency }, final_oos: { ...payload.final_oos, currency } });
  expect(host.querySelector('h2').textContent).toBe('Operaciones');
  expect(host.querySelectorAll('.seg')).toHaveLength(2);
  expect(host.querySelectorAll('.seg__btn')).toHaveLength(6);
  expect(host.querySelector('.trades-table__summary').textContent).toContain('66,67');
  expect(host.querySelector('.trades-table__summary').textContent).toContain('-5,00');
  expect(host.querySelector('.trades-table__type--long').textContent).toBe('Compra');
  expect(host.querySelector('.trades-table__type--short').textContent).toBe('Venta');
  expect(host.querySelector('.breakdowns__pill--oos').textContent).toBe('OOS');
  expect(host.querySelector('td[data-column="close_comment"]').getAttribute('title')).toBe('<exit>');
  expect(host.querySelector('[style]')).toBeNull();
});
it('keeps the scroll cue from tinting table text', () => {
  const css = readFileSync('report/final-results/page.css', 'utf8');
  const rule = css.match(/\.trades-table__scroll\s*\{([^}]*)\}/)[1];
  expect(rule).not.toContain('color-mix(in srgb, var(--text)');
  expect(rule).toContain('background: var(--paper)');
});
it('shows the scroll hint only for overflowing nonempty results and updates on resize', () => {
  const dom = new JSDOM('<div></div>'); const host = dom.window.document.querySelector('div');
  let notify, disconnected = false, scrollWidth = 1000, clientWidth = 1000;
  dom.window.ResizeObserver = class { constructor(callback) { notify = callback; } observe() {} disconnect() { disconnected = true; } };
  Object.defineProperties(dom.window.HTMLElement.prototype, { scrollWidth: { get: () => scrollWidth }, clientWidth: { get: () => clientWidth } });
  const mounted = mountTradesTable(host, payload);
  const note = () => host.querySelector('.trades-table__overflow-note');
  expect(note().hidden).toBe(true);
  scrollWidth = 1001; notify(); expect(note().hidden).toBe(false);
  clientWidth = 1001; notify(); expect(note().hidden).toBe(true);
  filter(host, 'Muestra', 'OOS').click(); filter(host, 'Dirección', 'Cortos').click();
  scrollWidth = 1100; notify(); expect(note().hidden).toBe(true);
  mounted.dispose(); expect(disconnected).toBe(true);
});
it('uses short visual headings with full accessible names and preserves sort state', () => {
  const { host } = setup();
  const net = header(host, 'Resultado neto');
  expect(net.querySelector('span').textContent).toBe('Neto');
  expect(net.getAttribute('title')).toBe('Resultado neto');
  expect(header(host, 'Precio apertura').querySelector('span').textContent).toBe('P. apertura');
  expect(header(host, 'Comentario de cierre').querySelector('span').textContent).toBe('Coment.');
  net.click(); expect(header(host, 'Resultado neto').parentElement.getAttribute('aria-sort')).toBe('ascending');
  expect(header(host, 'Resultado neto').querySelector('.trades-table__sort').textContent).toBe('▲');
});
it('chains sample indices, preserves volume precision and keeps a persistent live count', () => {
  const data = { selected_model4_is: { trade_ledger: available([trade(1, 10, '2022-01-07T12:00:00')]) }, final_oos: { trade_ledger: available([{ ...trade(1, 5, '2022-01-08T12:00:00'), volume: 0.001 }]) } };
  const { host } = setup(data); const live = host.querySelector('[aria-live]');
  header(host, '#').click(); expect(values(host, 0)).toEqual(['1', '2']); expect(values(host, 5)[1]).toBe('0,001');
  expect(host.querySelector('[aria-live]')).toBe(live);
  header(host, '#').click(); expect(values(host, 0)).toEqual(['2', '1']);
});
it('does not present unavailable or partial samples as complete totals', () => {
  const { host } = setup({ selected_model4_is: { trade_ledger: available([trade(1, 10, '2022-01-07T12:00:00')]) } });
  expect(host.querySelector('[aria-live]').textContent).toContain('solo IS disponible');
  filter(host, 'Muestra', 'OOS').click(); expect(host.querySelector('[aria-live]').textContent).not.toMatch(/\d|neto/);
});
it('sorts numerically, chronologically and alphabetically, with stable accessible indicators', () => {
  const { host } = setup(); expect(values(host, 0)).toEqual(['2', '1', '3']);
  header(host, 'Resultado neto').click(); expect(values(host, 0)).toEqual(['2', '3', '1']); expect(header(host, 'Resultado neto').parentElement.getAttribute('aria-sort')).toBe('ascending');
  header(host, 'Resultado neto').click(); expect(values(host, 0)).toEqual(['1', '3', '2']); expect(header(host, 'Resultado neto').parentElement.getAttribute('aria-sort')).toBe('descending'); expect(header(host, 'Resultado neto').textContent).toContain('▼');
  header(host, 'Símbolo').click(); expect(values(host, 0)).toEqual(['2', '1', '3']); expect(header(host, 'Resultado neto').parentElement.getAttribute('aria-sort')).toBe('none');
  header(host, 'Cierre').click(); expect(values(host, 0)).toEqual(['2', '1', '3']);
});
it('filters both dimensions and renders wall time, prices, signed results, FIFO and escaped content', () => {
  const { host } = setup(); expect(host.textContent).toContain('2022.01.05 12:00:00'); expect(host.textContent).toContain('1d 4h 05m'); expect(host.textContent).toContain('1817,83'); expect(host.textContent).toContain('FIFO'); expect(host.innerHTML).not.toContain('style='); expect(host.querySelector('tbody').innerHTML).toContain('&lt;exit&gt;');
  expect(host.textContent).toContain('+10'); expect(host.textContent).toContain('-20');
  filter(host, 'Muestra', 'IS').click(); filter(host, 'Dirección', 'Cortos').click(); expect(values(host, 0)).toEqual(['2']); expect(host.textContent).toContain('1 operaciones · neto -20'); expect(filter(host, 'Dirección', 'Cortos').getAttribute('aria-pressed')).toBe('true');
});
it('formats fixed precision and sorts opening dates and comments', () => {
  const a = { ...trade(1, 132, '2022-01-07T12:00:00'), open_time: '2022-01-03T23:30:00', open_price: 1874, close_price: 1875, balance_after: 10123.71, close_comment: 'Zeta' };
  const b = { ...trade(2, -20, '2022-01-06T12:00:00'), open_time: '2022-01-01T10:00:00', close_comment: 'Alfa' };
  const old = process.env.TZ; process.env.TZ = 'America/New_York';
  try {
    const { host } = setup({ selected_model4_is: { trade_ledger: available([a, b]) } });
    header(host, 'Apertura').click(); expect(values(host, 0)).toEqual(['2', '1']);
    header(host, 'Comentario de cierre').click(); expect(values(host, 0)).toEqual(['2', '1']);
    header(host, 'Comentario de cierre').click(); expect(values(host, 0)).toEqual(['1', '2']);
    expect(values(host, 3)[0]).toBe('2022.01.03 23:30:00');
    expect(values(host, 4)[0]).toBe('1874,00'); expect(values(host, 5)[0]).toBe('0,10');
    expect(values(host, 9)[0]).toBe('+132,00'); expect(values(host, 10)[0]).toBe('10.123,71');
    expect(host.querySelector('[aria-label="FIFO asumido"]')).not.toBeNull();
  } finally { if (old === undefined) delete process.env.TZ; else process.env.TZ = old; }
});
it('discloses each unavailable ledger without suppressing available rows', () => {
  const { host, mounted } = setup({ selected_model4_is: { trade_ledger: { status: 'unavailable', reason: 'sin evidencia', trades: [] } }, final_oos: { trade_ledger: available([trade(3, 5, '2022-01-08T12:00:00')]) } });
  expect(host.textContent).toContain('IS no disponible'); expect(host.textContent).toContain('sin evidencia'); expect(rows(host)).toHaveLength(1); mounted.dispose();
  const missing = setup({}); expect(missing.host.textContent).toContain('IS no disponible'); expect(missing.host.textContent).toContain('OOS no disponible');
});
