import { describe, it, expect } from 'vitest';
import { journeyPresentation } from './presentation.mjs';

const sample = () => ({ key: 'sensitivity', available: true, passed: true, robust_point_fraction: 1, baseline_net_profit: 2381.1,
  grid_points_json: { value: [
    { index: 0, offset: 0, params: { InpSlCoef: 2.5999999999999996 } },
    { index: 3, offset: -1, param_name: 'InpSlCoef', params: { InpSlCoef: 2.0799999999999996 } },
    { index: 4, offset: 1, param_name: 'InpSlCoef', params: { InpSlCoef: 3.1199999999999997 } },
  ] }, grid_metrics_json: { value: [
    { index: 0, net_profit: 2381.1, profit_factor: 1.7, expected_payoff: 11.97, max_drawdown: 264.07, max_drawdown_percent: 2.46, total_trades: 199 },
    { index: 3, net_profit: 3005.84, profit_factor: 1.71, expected_payoff: 14.95, max_drawdown: 363.78, max_drawdown_percent: 3.25, total_trades: 201 },
    { index: 4, net_profit: 1788.45, profit_factor: 1.63, expected_payoff: 9.31, max_drawdown: 293.94, max_drawdown_percent: 2.79, total_trades: 192 },
  ] } });
const render = (row) => { const node = document.createElement('div'); node.innerHTML = journeyPresentation([row]); return node; };

describe('sensitivity stability matrix', () => {
  it('presents persisted KPIs, real comparisons, directions and an explanatory example', () => {
    const node = render(sample());
    expect(node.querySelector('.sensitivity-kpis').textContent).toContain('Umbral: no declarado');
    expect(node.querySelector('.sensitivity-kpis').textContent).toContain('Menor variante · punto 4');
    expect(node.querySelector('.sensitivity-kpis').textContent).toContain('Mayor variante · punto 3');
    expect(node.querySelector('.sensitivity-matrix thead').textContent).toContain('2,60 → 2,08');
    expect(node.querySelector('.sensitivity-matrix thead').innerHTML).toContain('2.0799999999999996');
    const cell = (field, id) => node.querySelector(`[data-matrix-field="${field}"] [data-matrix-point="${id}"]`);
    expect(cell('net_profit', 3).textContent).toContain('126,24 %');
    expect(cell('net_profit', 3).textContent).toContain('✓ Favorable');
    expect(cell('max_drawdown', 3).textContent).toContain('! Adverso');
    expect(cell('total_trades', 3).textContent).toContain('— Neutral');
    expect(node.querySelector('[data-matrix-balance="3"]').textContent).toContain('✓ 3 · ! 2');
    expect(node.querySelector('[data-matrix-balance="3"]').getAttribute('aria-label')).toContain('3 favorables, 2 adversas');
    expect(cell('net_profit', 0).textContent).toContain('2.381,10');
    expect(cell('profit_factor', 0).textContent).toContain('1,70');
    expect(node.querySelector('.sensitivity-verdict').textContent).toContain('✓');
    expect(node.querySelector('.sensitivity-matrix-section').textContent).toContain('01 / Comparación por punto');
    expect(node.querySelector('.sensitivity-matrix-section').textContent).toContain('Cada celda = valor del punto / valor base × 100');
    expect(node.querySelector('.sensitivity-matrix-legend').textContent).not.toContain('Adverso ← 100 % → Favorable');
    expect(node.querySelector('.sensitivity-matrix-legend').textContent).toContain('distancia absoluta');
    expect(node.querySelector('.journey-visual')).toBeNull();
    expect(node.querySelector('.sensitivity-point-details').textContent).toContain('2,08');
    expect(node.querySelector('.sensitivity-matrix-reading').textContent).toContain('3.005,84');
    expect(node.querySelector('.sensitivity-matrix-reading').textContent).toContain('no reemplaza');
    expect(node.querySelector('.sensitivity-matrix-legend').textContent).toContain('5–<15');
    expect(node.querySelector('.sensitivity-point-details')).not.toBeNull();
  });
  it('uses inclusive 5- and 15-point intensity boundaries (S3)', () => {
    const row = sample();
    row.grid_metrics_json.value = [{ index: 0, net_profit: 100, max_drawdown: 100 }, { index: 3, net_profit: 105, max_drawdown: 115 }, { index: 4, net_profit: 115, max_drawdown: 95 }];
    const node = render(row), cell = (field, id) => node.querySelector(`[data-matrix-field="${field}"] [data-matrix-point="${id}"]`);
    expect(cell('net_profit', 3).classList.contains('level-2')).toBe(true);
    expect(cell('net_profit', 4).classList.contains('level-3')).toBe(true);
    expect(cell('max_drawdown', 3).classList.contains('level-3')).toBe(true);
    expect(cell('max_drawdown', 4).classList.contains('level-2')).toBe(true);
  });
  it('keeps unavailable parameter values out of exact-value tooltips (S6)', () => {
    const row = sample(); delete row.grid_points_json.value[1].params.InpSlCoef;
    const head = render(row).querySelectorAll('.sensitivity-matrix thead th')[2];
    expect(head.textContent).toContain('Cambio no disponible');
    expect(head.querySelector('small').getAttribute('title') || '').not.toMatch(/undefined|Valores exactos/);
    row.grid_points_json.value[1].params.InpSlCoef = Infinity;
    const invalid = render(row).querySelectorAll('.sensitivity-matrix thead th')[2];
    expect(invalid.textContent).toContain('Cambio no disponible');
    expect(invalid.querySelector('small').getAttribute('title') || '').not.toMatch(/Infinity|Valores exactos/);
  });
  it('groups four-digit parameter labels in es-AR (S6)', () => {
    const row = sample(); row.grid_points_json.value[0].params.InpSlCoef = 1234; row.grid_points_json.value[1].params.InpSlCoef = 1235;
    const head = render(row).querySelectorAll('.sensitivity-matrix thead th')[2];
    expect(head.textContent).toContain('1.234 → 1.235');
    expect(head.querySelector('small').title).toContain('1234 → 1235');
  });
  it('uses es-AR grouping in sensitivity point details', () => {
    const row = sample(); row.grid_points_json.value[0].params.InpExitBars = 1234.5; row.grid_points_json.value[1].params.InpExitBars = 1235.5;
    const node = render(row);
    for (const [id, expected, raw] of [[0, '1.234,5', '1234.5'], [3, '1.235,5', '1235.5']]) {
      const cell = node.querySelector(`[data-point-index="${id}"] [data-parameter="InpExitBars"]`);
      expect(cell.querySelector('.sensitivity-parameter-value').textContent).toBe(expected);
      expect(cell.dataset.sortValue).toBe(raw);
    }
  });
  it('does not turn absent, nonfinite, zero-base or ambiguous data into comparisons', () => {
    const row = sample(); row.grid_metrics_json.value[0].net_profit = 0;
    row.grid_metrics_json.value[1].profit_factor = Infinity;
    row.grid_points_json.value.push({ ...row.grid_points_json.value[2] });
    const node = render(row);
    expect(node.querySelector('[data-matrix-field="net_profit"] [data-matrix-point="3"]').textContent).toContain('No disponible');
    expect(node.querySelector('[data-matrix-field="profit_factor"] [data-matrix-point="3"]').textContent).toContain('No disponible');
    expect(node.querySelector('[data-matrix-field="net_profit"] [data-matrix-point="4"]').textContent).toContain('No disponible');
  });
});
