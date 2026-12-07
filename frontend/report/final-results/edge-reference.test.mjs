import { describe, it, expect, vi } from 'vitest';
import { renderSensitivityReference, renderMonteCarloReference, mountEdgeReference } from './edge-reference.mjs';

const sensitivity = { available: true, baseline_point: 0, neighbour_count: 2, rows: [
  { metric: 'net_profit', original: 10, median: 5, median_as_percent_of_original: 50, available_neighbours: 1, unavailable_neighbours: 1 },
  { metric: 'stagnation_days', original: null, original_reason: 'sin <datos>', median: 2, median_as_percent_of_original: null, percent_reason: 'sin original', available_neighbours: 1, unavailable_neighbours: 1 },
] };
const monte = { available: true, methods: ['shuffle'], simulation_count: 1000, rows: [
  { confidence: null, net_profit: 10, max_loss: null }, { confidence: 95, net_profit: 5, stagnation_trades: 3 },
], bands: [
  { trade_index: 0, original: 100, p5: 100, p25: 100, p50: 100, p75: 100, p95: 100 },
  { trade_index: 1, original: 105, p5: 90, p25: 95, p50: 100, p75: 110, p95: 120 },
] };
function dom(html) { const el = document.createElement('div'); el.innerHTML = html; return el; }
describe('referencias descriptivas', () => {
  it('renders sensitivity rows, counts and null reasons safely', () => {
    const el = dom(renderSensitivityReference(sensitivity));
    expect(el.textContent).toContain('Punto base: 0'); expect(el.textContent).toContain('Vecinos: 2');
    expect(el.textContent).toContain('Estancamiento (días)'); expect(el.textContent).toContain('50');
    expect(el.querySelector('[title="sin <datos>"]').textContent).toBe('No disponible');
    expect(el.querySelector('datos')).toBeNull();
  });
  it('renders Monte Carlo table, highlight, methods and four chart paths', () => {
    const el = dom(renderMonteCarloReference(monte));
    expect(el.textContent).toContain('Original'); expect(el.textContent).toContain('Métodos de simulación');
    expect(el.textContent).toContain('shuffle'); expect(el.textContent).toContain('Simulaciones: 1000');
    expect(el.querySelector('[data-confidence="95"]').classList.contains('edge-highlight')).toBe(true);
    expect(el.querySelector('svg').querySelectorAll('path')).toHaveLength(4);
    expect(el.textContent).toContain('Operación'); expect(el.textContent).toContain('Balance');
    expect(el.textContent).toContain('No disponible');
  });
  it('puts references in stage cards and presents compact accessible tables and chart', async () => {
    const root = dom('<div id="stage-panel-sensitivity"><section class="journey-entry"><div class="panel">existing</div></section></div><div id="stage-panel-monte_carlo"><section class="journey-entry"><div class="panel">existing</div></section></div>');
    await mountEdgeReference(root, '/endpoint', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ sensitivity, monte_carlo: monte }) }));
    expect(root.querySelector('#stage-panel-sensitivity .panel .edge-reference')).not.toBeNull();
    expect(root.querySelector('#stage-panel-monte_carlo .panel .edge-reference')).not.toBeNull();
    const sens = root.querySelector('#stage-panel-sensitivity');
    expect(sens.querySelectorAll('tbody small')).toHaveLength(0);
    expect(sens.textContent).toContain('Vecinos disponibles: 1 · no disponibles: 1');
    expect(sens.textContent).toContain('divisa del informe');
    const mc = root.querySelector('#stage-panel-monte_carlo');
    expect(mc.querySelector('th[title="Resultado medio por operación · divisa del informe"]')).not.toBeNull();
    expect(mc.querySelector('[data-confidence="original"]').classList.contains('edge-original-row')).toBe(true);
    expect(mc.querySelector('.edge-scroll').classList.contains('data-table-wrap')).toBe(true);
    expect(mc.querySelector('svg').getAttribute('viewBox')).toBe('0 0 800 260');
    expect(mc.querySelector('.edge-legend').textContent).toContain('P25–P75');
  });
  it('renders every sensitivity percentage and preserves half-integer medians', () => {
    const rows = [
      { ...sensitivity.rows[0], metric: 'stagnation_trades', original: 95, median: 96.5, median_as_percent_of_original: 101.58 },
      { ...sensitivity.rows[0], metric: 'trade_count', original: 12, median: 14, median_as_percent_of_original: 116.67 },
      { ...sensitivity.rows[1], metric: 'stagnation_days', median: 1.5 },
    ];
    const el = dom(renderSensitivityReference({ ...sensitivity, rows }));
    expect(el.querySelector('thead th:last-child').textContent).toBe('% del original');
    expect(el.querySelector('thead th:last-child').title).toBe('Mediana como % del original');
    const rendered = [...el.querySelectorAll('tbody tr')];
    expect(rendered.map((row) => row.querySelector('td:last-child').textContent)).toEqual(['101,58 %', '116,67 %', 'No disponible']);
    expect(rendered.map((row) => row.querySelector('td:nth-of-type(2)').textContent)).toEqual(['96,5', '14', '1,5']);
    expect(el.querySelector('.edge-sensitivity-table')).not.toBeNull();
  });
  it('renders chart ticks with consistently grouped money and a scroll cue', () => {
    const block = { ...monte, bands: monte.bands.map((p, i) => ({ ...p, original: i ? 13045.2 : 8483.79, p5: 8483.79, p25: 9000, p50: 10000, p75: 12000, p95: 13045.2 })) };
    const el = dom(renderMonteCarloReference(block));
    const ticks = [...el.querySelectorAll('.edge-y-tick')];
    expect(ticks).toHaveLength(5);
    expect(ticks[0].textContent).toBe('13.045,20');
    expect(ticks[4].textContent).toBe('8.483,79');
    expect(el.querySelectorAll('.edge-gridline')).toHaveLength(5);
    expect(el.querySelectorAll('.edge-x-tick').length).toBeGreaterThanOrEqual(2);
    expect(el.querySelector('.edge-scroll-cue').textContent).toContain('Desliza');
    expect(el.querySelector('.edge-notes').textContent).toContain('Cómo leer esta tabla');
  });
  it('retains per-row neighbour notes when counts differ', () => {
    const block = { ...sensitivity, rows: [...sensitivity.rows, { ...sensitivity.rows[0], available_neighbours: 2, unavailable_neighbours: 0 }] };
    const el = dom(renderSensitivityReference(block));
    expect(el.querySelectorAll('tbody small')).toHaveLength(3);
  });
  it('shows escaped unavailable reasons', () => {
    const el = dom(renderSensitivityReference({ available: false, reason: '<script>fallo</script>' }));
    expect(el.textContent).toContain('<script>fallo</script>'); expect(el.querySelector('script')).toBeNull();
    expect(dom(renderMonteCarloReference({ available: false, reason: 'sin evidencia' })).textContent).toContain('sin evidencia');
  });
  it('fails softly in both panels when fetch rejects', async () => {
    const root = dom('<div id="stage-panel-sensitivity">existente</div><div id="stage-panel-monte_carlo">existente</div>');
    await mountEdgeReference(root, '/endpoint', vi.fn().mockRejectedValue(new Error('offline')));
    expect(root.querySelector('#stage-panel-sensitivity').textContent).toContain('No fue posible');
    expect(root.querySelector('#stage-panel-monte_carlo').textContent).toContain('No fue posible');
    expect(root.textContent).toContain('existente');
  });
});
