import { describe, expect, it } from 'vitest';
import { JSDOM } from 'jsdom';
import { formatSpanishNumber, formatDisplayNumber } from './format.mjs';
import { parameterTable, sourceLabel } from './presentation.mjs';
import { renderSummary } from './summary.mjs';

const run = { metrics: { total_net_profit: 0, max_drawdown: 179.9 }, capital: { available: true, initial: 10000 }, trade_metrics: { status: 'unavailable' } };
describe('audit number presentation', () => {
  it('groups amounts and fixes the requested precision without changing integers', () => {
    expect(formatSpanishNumber(1000)).toBe('1000');
    expect(formatDisplayNumber(1000)).toBe('1.000');
    expect(formatDisplayNumber(1596.43, 'money')).toBe('1.596,43');
    expect(formatDisplayNumber(42.4, 'money')).toBe('42,40');
    expect(formatDisplayNumber(3.2, 'percent')).toBe('3,20');
  });
  it('localizes human parameter values and keeps a readable source label', () => {
    const doc = new JSDOM(parameterTable({ InpSLAtrMult: 1.28 })).window.document;
    expect(doc.querySelector('dd').textContent).toBe('1,28');
    expect(sourceLabel({ label: 'corrected mission 003' })).not.toBe('corrected mission 003');
  });
  it('groups unknown comparative currencies but retains badges when currencies are mixed', () => {
    const unknown = new JSDOM(renderSummary(run, run, 'comparativo')).window.document;
    expect(unknown.querySelectorAll('.panel .currency-unavailable')).toHaveLength(1);
    expect(unknown.querySelector('.panel').textContent).toContain('No disponible');
    const usd = { ...run, currency: { status: 'available', value: 'USD' } };
    const mixed = new JSDOM(renderSummary(usd, run, 'comparativo')).window.document;
    expect(mixed.querySelector('.summary-currency-note')).toBeNull();
    expect(mixed.querySelector('.currency-unavailable')).not.toBeNull();
    expect(mixed.querySelector('.panel').textContent).toContain('0,00 USD');
  });
  it('shows one caveat for a money-only summary block and whole capital without cents', () => {
    const doc = new JSDOM(renderSummary(run, run)).window.document;
    expect(doc.querySelector('.summary-run-context').textContent).toContain('Capital inicial 10.000');
    expect(doc.querySelector('.summary-run-context').textContent).not.toContain('10.000,00');
    expect(doc.querySelectorAll('.summary-hero .currency-unavailable')).toHaveLength(1);
    expect(doc.querySelector('.summary-hero .money-value').textContent).toBe('0,00');
  });
});
