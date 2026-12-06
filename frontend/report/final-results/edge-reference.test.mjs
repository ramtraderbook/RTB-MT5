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
