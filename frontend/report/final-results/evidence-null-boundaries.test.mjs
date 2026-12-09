import { expect, it } from 'vitest';
import { journeyPresentation } from './presentation.mjs';

it.each([[10, '10,00'], [-10, '-10,00'], [0, '0,00'], [null, 'No disponible'], [Infinity, 'No disponible']])(
  'sensitivity keeps absent point metrics separate from the evidenced base (%s)', (baseline, expected) => {
    const row = { key: 'sensitivity', available: true, baseline_net_profit: baseline,
      grid_points_json: { value: [0, 1].map(index => ({ index, offset: index, params: { p: index } })) },
      grid_metrics_json: { value: [0, 1].map(index => ({ index, net_profit: null })) } };
    const host = document.createElement('div'); host.innerHTML = journeyPresentation([row]);
    expect(host.querySelectorAll('[data-matrix-field="net_profit"] [data-matrix-point]')).toHaveLength(2);
    for (const cell of host.querySelectorAll('[data-matrix-field="net_profit"] [data-matrix-point]')) expect(cell.textContent).toContain('No disponible');
    expect(host.querySelectorAll('.sensitivity-kpis > div')[1].textContent).toContain(expected);
  }
);

it('walk-forward preserves all-null bar slots and the zero reference', () => {
  const row = { key: 'classic_walk_forward', available: true,
    fold_metrics_json: { value: [0, 1].map(index => ({ index, net_profit: null })) } };
  const before = JSON.stringify(row), host = document.createElement('div'); host.innerHTML = journeyPresentation([row]);
  expect(host.querySelectorAll('.bar-fill')).toHaveLength(0);
  expect([...host.querySelectorAll('.bar-value')].map(x => x.textContent)).toEqual(['sin dato', 'sin dato']);
  expect([...host.querySelectorAll('.bar-zero-line')].map(x => x.getAttribute('x1'))).toEqual(['50', '50']);
  expect(host.querySelectorAll('.bar-baseline')).toHaveLength(0);
  expect(JSON.stringify(row)).toBe(before);
});
