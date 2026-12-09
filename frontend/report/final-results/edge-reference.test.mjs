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
  it('shows full, partial and absent persisted provenance directly after each heading', () => {
    const full = { stage: 'sensitivity:0', model: 1, from_utc: '2020-01-01', to_utc: '2021-01-01', trade_count: 1234 };
    const el = dom(renderMonteCarloReference({ ...monte, provenance: full }, 3));
    expect(el.querySelector('h3').nextElementSibling.textContent).toBe('Fuente: simulaciones sobre Sensibilidad · punto base · Modelo 1 · 01 ene 2020 → 01 ene 2021 · 1.234 operaciones');
    const partial = dom(renderSensitivityReference({ ...sensitivity, provenance: { grid_points: 5, model: null } }, 3));
    expect(partial.querySelector('h3').nextElementSibling.textContent).toBe('Fuente: 5 puntos de la cuadrícula');
    for (const render of [renderSensitivityReference, renderMonteCarloReference]) {
      for (const provenance of [undefined, { model: null, grid_points: null }]) {
        expect(dom(render({ available: false, provenance }, 3)).querySelector('h3').nextElementSibling.textContent).toBe('Fuente no registrada en la evidencia');
      }
    }
  });
  it('tracks horizontal overflow and keeps the scroll region keyboard accessible', async () => {
    const root = dom('<div id="stage-panel-monte_carlo"></div>');
    await mountEdgeReference(root, '/overflow', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ monte_carlo: monte }) }));
    const scroller = root.querySelector('.edge-mc-scroll');
    const frame = scroller.parentElement;
    expect(scroller.tabIndex).toBe(0);
    expect(scroller.getAttribute('aria-label')).toBe('Tabla de referencia Monte Carlo');
    expect(frame.querySelector('.edge-scroll-cue').textContent).toBe('Desliza →');
    Object.defineProperties(scroller, { scrollWidth: { configurable: true, value: 800 }, clientWidth: { configurable: true, value: 400 } });
    scroller.dispatchEvent(new Event('scroll'));
    expect(frame.dataset.overflow).toBe('true');
    Object.defineProperty(scroller, 'scrollWidth', { configurable: true, value: 400 });
    scroller.dispatchEvent(new Event('scroll'));
    expect(frame.dataset.overflow).toBe('false');
  });
  it('renders sensitivity rows, counts and null reasons safely', () => {
    const el = dom(renderSensitivityReference(sensitivity));
    expect(el.textContent).toContain('Punto original y mediana de 2 vecinos');
    expect(el.textContent).toContain('Estancamiento (días)'); expect(el.textContent).toContain('50');
    expect(el.querySelector('[title="sin <datos>"]').textContent).toBe('—');
    expect(el.querySelector('datos')).toBeNull();
  });
  it('renders Monte Carlo table, highlight, methods and four chart paths', () => {
    const el = dom(renderMonteCarloReference(monte));
    expect(el.textContent).toContain('Original'); expect(el.textContent).toContain('reordenación');
    expect(el.textContent).toContain('1.000 simulaciones');
    expect(el.querySelector('[data-confidence="95"]').classList.contains('edge-highlight')).toBe(true);
    expect(el.querySelector('svg').querySelectorAll('path')).toHaveLength(8);
    expect(el.querySelectorAll('.edge-band-edge')).toHaveLength(4);
    expect(el.textContent).toContain('Operación'); expect(el.textContent).toContain('Balance');
    expect(el.querySelector('.cell-null').textContent).toBe('—');
  });
  it('puts references in stage cards and presents compact accessible tables and chart', async () => {
    const root = dom('<div id="stage-panel-sensitivity"><section class="journey-entry"><div class="panel">existing</div></section></div><div id="stage-panel-monte_carlo"><section class="journey-entry"><div class="panel">existing</div></section></div>');
    await mountEdgeReference(root, '/endpoint', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ sensitivity, monte_carlo: monte }) }));
    expect(root.querySelector('#stage-panel-sensitivity .panel .edge-reference')).not.toBeNull();
    expect(root.querySelector('#stage-panel-monte_carlo .panel .edge-reference')).not.toBeNull();
    const sens = root.querySelector('#stage-panel-sensitivity');
    expect(sens.querySelectorAll('tbody .edge-counts')).toHaveLength(0);
    expect(sens.textContent).toContain('Vecinos disponibles: 1 · no disponibles: 1');
    expect(sens.textContent).toContain('divisa del informe');
    const mc = root.querySelector('#stage-panel-monte_carlo');
    expect(mc.querySelector('th[title="Resultado medio por operación · divisa del informe"]')).not.toBeNull();
    expect(mc.querySelector('[data-confidence="original"]').classList.contains('edge-original-row')).toBe(true);
    expect(mc.querySelector('.edge-scroll').classList.contains('data-table-wrap')).toBe(true);
    expect(mc.querySelector('svg').getAttribute('viewBox')).toBe('0 0 900 455');
    expect(mc.querySelector('.edge-legend').textContent).toContain('P25–P75');
  });
  it('renders every sensitivity percentage and preserves half-integer medians', () => {
    const rows = [
      { ...sensitivity.rows[0], metric: 'stagnation_trades', original: 95, median: 96.5, median_as_percent_of_original: 101.58 },
      { ...sensitivity.rows[0], metric: 'trade_count', original: 12, median: 14, median_as_percent_of_original: 116.67 },
      { ...sensitivity.rows[1], metric: 'stagnation_days', median: 1.5 },
    ];
    const el = dom(renderSensitivityReference({ ...sensitivity, rows }));
    expect(el.querySelector('thead th:last-child').textContent).toBe('% del original · lectura');
    expect(el.querySelector('thead th:last-child').title).toBe('Mediana como % del original');
    const rendered = [...el.querySelectorAll('tbody tr:not(.edge-group)')];
    expect(rendered.map((row) => row.querySelector('td:last-child').textContent.trim())).toEqual(['101,58 % · ! Adverso', '—', '116,67 % · — Neutral']);
    expect(rendered.map((row) => row.querySelector('td:nth-of-type(2)').textContent)).toEqual(['96,5', '2', '14']);
    expect(el.querySelector('.edge-sensitivity-table')).not.toBeNull();
  });
  it('renders chart ticks with consistently grouped money and a scroll cue', () => {
    const block = { ...monte, bands: monte.bands.map((p, i) => ({ ...p, original: i ? 13045.2 : 8483.79, p5: 8483.79, p25: 9000, p50: 10000, p75: 12000, p95: 13045.2 })) };
    const el = dom(renderMonteCarloReference(block));
    const ticks = [...el.querySelectorAll('.edge-y-tick')];
    expect(ticks.length).toBeGreaterThanOrEqual(2);
    expect(ticks[0].textContent).toBe('14.000');
    expect(ticks.at(-1).textContent).toBe('8.000');
    expect(el.querySelectorAll('.edge-gridline')).toHaveLength(ticks.length);
    expect(el.querySelectorAll('.edge-x-tick').length).toBeGreaterThanOrEqual(2);
    expect(el.querySelector('.edge-note').textContent).toContain('DD sobre capital inicial');
  });
  it('retains per-row neighbour notes when counts differ', () => {
    const block = { ...sensitivity, rows: [...sensitivity.rows, { ...sensitivity.rows[0], available_neighbours: 2, unavailable_neighbours: 0 }] };
    const el = dom(renderSensitivityReference(block));
    expect(el.querySelectorAll('tbody .edge-counts')).toHaveLength(3);
  });
  it('shows escaped unavailable reasons', () => {
    const el = dom(renderSensitivityReference({ available: false, reason: '<script>fallo</script>' }));
    expect(el.textContent).toContain('<script>fallo</script>'); expect(el.querySelector('script')).toBeNull();
    expect(dom(renderMonteCarloReference({ available: false, reason: 'sin evidencia' })).textContent).toContain('sin evidencia');
  });
  it('shows key levels and toggles the remaining levels in the unified table', async () => {
    const levels = [null, 50, 60, 70, 80, 90, 92, 95, 97, 98, 99, 100];
    const full = { ...monte, rows: levels.map((confidence) => ({ confidence, net_profit: 2381.1, max_drawdown_percent: 2.64 })) };
    const root = dom('<div id="stage-panel-monte_carlo"><div class="mc-distribution"><div class="comparison-table-region">old table</div></div></div>');
    await mountEdgeReference(root, '/endpoint', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ monte_carlo: full }) }));
    const table = root.querySelector('.edge-mc-scroll table');
    expect([...table.querySelectorAll('tbody tr:not([hidden])')].map((r) => r.firstElementChild.textContent)).toEqual(['Original', '50 %', '80 %', '90 %', '95 %', '99 %', 'Peor']);
    expect(table.textContent).toContain('2.381,10');
    expect(table.textContent).not.toContain('Esperanza');
    expect([...table.querySelectorAll('.edge-groups th')].map((th) => th.textContent)).toEqual(['Nivel', 'Resultado', 'Riesgo', 'Calidad']);
    expect(root.querySelector('.mc-distribution').hidden).toBe(true);
    const toggle = root.querySelector('[data-edge-levels]');
    toggle.click();
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    expect(table.querySelectorAll('tbody tr:not([hidden])')).toHaveLength(12);
    toggle.click();
    expect(table.querySelectorAll('tbody tr:not([hidden])')).toHaveLength(7);
  });
  it('retains the persisted table when the reference is unavailable', async () => {
    const root = dom('<div id="stage-panel-monte_carlo"><div class="mc-distribution"><div class="comparison-table-region">old table</div></div></div>');
    await mountEdgeReference(root, '/endpoint', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ monte_carlo: { available: false } }) }));
    expect(root.querySelector('.mc-distribution').hidden).toBe(false);
  });
  it('uses compact headers and translates the declared methods', () => {
    const el = dom(renderMonteCarloReference({ ...monte, methods: ['cost', 'reorder', 'bootstrap', 'dropout'] }));
    expect([...el.querySelectorAll('thead tr:nth-child(2) th')].map((th) => th.textContent)).toEqual(['Benef.', 'Media', 'DD máx.', 'Estanc.', 'Racha', 'Pérd. máx.', 'Factor', 'Acierto', 'Ret/DD', 'SQN', 'Payout']);
    expect([...el.querySelectorAll('.edge-groups th')].map((th) => th.colSpan)).toEqual([1, 2, 4, 5]);
    expect(el.querySelector('.edge-note').textContent).toContain('costes, reordenación, remuestreo, exclusión');
  });
  it('shares reference results with summary slots and preserves interactions', async () => {
    const root = dom('<div id="stage-panel-sensitivity"></div><div id="stage-panel-monte_carlo"></div><div data-edge-summary="sensitivity"></div><div data-edge-summary="monte_carlo"></div>');
    const fetcher = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ sensitivity, monte_carlo: monte }) });
    await mountEdgeReference(root, '/shared', fetcher);
    expect(fetcher).toHaveBeenCalledTimes(1);
    for (const key of ['sensitivity', 'monte_carlo']) {
      const summary = root.querySelector(`[data-edge-summary="${key}"]`);
      const stage = root.querySelector(`#stage-panel-${key} > div`);
      expect(summary.querySelector('.edge-reference > h3.edge-reference-heading').textContent).toBe(stage.querySelector('.edge-reference > h4.edge-reference-heading').textContent);
      expect(summary.querySelector('table').textContent).toBe(stage.querySelector('table').textContent);
    }
    root.querySelector('[data-edge-summary="monte_carlo"] [data-edge-levels]').click();
    expect(root.querySelector('[data-edge-summary="monte_carlo"] [data-edge-levels]').getAttribute('aria-expanded')).toBe('true');
  });
  it('caches each candidate and isolates late responses after switching', async () => {
    const root = dom('<div data-edge-summary="sensitivity"></div>');
    let resolveOld;
    const fetcher = vi.fn((url) => url === '/old' ? new Promise((resolve) => { resolveOld = resolve; }) : Promise.resolve({ ok: true, json: async () => ({ sensitivity: { available: false, reason: 'nuevo' } }) }));
    const old = mountEdgeReference(root, '/old', fetcher);
    root.innerHTML = '<div data-edge-summary="sensitivity"></div>';
    await mountEdgeReference(root, '/new', fetcher);
    resolveOld({ ok: true, json: async () => ({ sensitivity: { available: false, reason: 'antiguo' } }) });
    await old;
    await mountEdgeReference(root, '/new', fetcher);
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(root.textContent).toContain('nuevo');
    expect(root.textContent).not.toContain('antiguo');
  });
  it('shows unavailable reasons in summary slots', async () => {
    const root = dom('<div data-edge-summary="sensitivity"></div><div data-edge-summary="monte_carlo"></div>');
    await mountEdgeReference(root, '/missing', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ sensitivity: { available: false, reason: 'sin vecinos' }, monte_carlo: { available: false, reason: 'sin simulaciones' } }) }));
    expect(root.querySelector('[data-edge-summary="sensitivity"]').textContent).toContain('sin vecinos');
    expect(root.querySelector('[data-edge-summary="monte_carlo"]').textContent).toContain('sin simulaciones');
    for (const key of ['sensitivity', 'monte_carlo']) expect(root.querySelector(`[data-edge-summary="${key}"] .edge-reference > h3.edge-reference-heading`)).not.toBeNull();
  });
  it('reflows both charts to container width and aligns the slider with the plot', async () => {
    const callbacks = [];
    const original = globalThis.ResizeObserver;
    globalThis.ResizeObserver = class { constructor(cb) { callbacks.push(cb); } observe() {} disconnect() {} };
    try {
      const root = dom('<div id="stage-panel-monte_carlo"></div><div data-edge-summary="monte_carlo"></div>');
      await mountEdgeReference(root, '/resize', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ monte_carlo: { ...monte, initial_capital: 100 } }) }));
      expect(callbacks).toHaveLength(4);
      for (const [i, slot] of [...root.querySelectorAll('.edge-chart')].entries()) {
        const chartCallback = callbacks[i * 2 + 1];
        chartCallback([{ contentRect: { width: 1200 } }]);
        let svg = slot.querySelector('svg'), line = svg.querySelector('.edge-gridline');
        expect(svg.getAttribute('viewBox')).toBe('0 0 1200 455');
        expect(Number(line.getAttribute('x2')) - Number(line.getAttribute('x1'))).toBeGreaterThan(900);
        expect(slot.style.getPropertyValue('--edge-plot-left')).toBe(`${line.getAttribute('x1')}px`);
        expect(slot.style.getPropertyValue('--edge-plot-right')).toBe(`${1200 - Number(line.getAttribute('x2'))}px`);
        chartCallback([{ contentRect: { width: 450 } }]);
        svg = slot.querySelector('svg'); line = svg.querySelector('.edge-gridline');
        expect((Number(line.getAttribute('x2')) - Number(line.getAttribute('x1'))) / 450).toBeGreaterThanOrEqual(0.8);
        expect(svg.querySelectorAll('.edge-end-label')).toHaveLength(0);
        expect(slot.querySelector('.edge-legend').textContent).toContain('P95 120,00');
        expect(slot.querySelector('.edge-legend').textContent).toContain('Capital inicial 100');
        chartCallback([{ contentRect: { width: 1000 } }]);
        svg = slot.querySelector('svg'); line = svg.querySelector('.edge-gridline');
        expect(svg.getAttribute('viewBox')).toBe('0 0 1000 455');
        expect(svg.hasAttribute('preserveAspectRatio')).toBe(false);
        expect(Number(line.getAttribute('x2'))).toBeGreaterThan(800);
      }
    } finally { globalThis.ResizeObserver = original; }
  });
  it('places the capital label on the reference line', () => {
    const el = dom(renderMonteCarloReference({ ...monte, initial_capital: 100 }));
    const line = el.querySelector('.edge-capital');
    const label = el.querySelector('.edge-capital-label');
    expect(Number(label.getAttribute('x'))).toBeGreaterThan(Number(line.getAttribute('x2')));
    expect(Number(label.getAttribute('y'))).toBe(Number(line.getAttribute('y1')));
    expect(label.textContent).toBe('Capital inicial 100');
    const positions = [...el.querySelectorAll('.edge-end-label')].map((node) => Number(node.getAttribute('y')));
    expect(positions.every((pos) => Math.abs(pos - Number(label.getAttribute('y'))) >= 22)).toBe(true);
    const whole = dom(renderMonteCarloReference({ ...monte, initial_capital: 10000 }));
    expect(whole.querySelector('.edge-note').textContent).toContain('capital inicial de 10.000 ·');
    const fractional = dom(renderMonteCarloReference({ ...monte, initial_capital: 10000.25 }));
    expect(fractional.querySelector('.edge-note').textContent).toContain('10.000,25');
    expect(fractional.querySelector('.edge-capital-label').textContent).toContain('10.000,25');
    expect(el.querySelector('.edge-axis-unit').textContent).toContain('divisa');
  });
  it('marks sensitivity changes according to metric direction without colouring trade counts', () => {
    const rows = ['net_profit', 'max_drawdown_percent', 'stagnation_trades', 'trade_count'].map((metric) => ({ ...sensitivity.rows[0], metric, median_as_percent_of_original: 110 }));
    const el = dom(renderSensitivityReference({ ...sensitivity, rows }));
    expect(el.textContent).toContain('Punto original y mediana de 2 vecinos');
    expect(el.querySelector('summary').textContent).toContain('Cómo leer');
    const chips = [...el.querySelectorAll('tbody tr:not(.edge-group)')].map((row) => row.querySelector('.edge-delta'));
    expect(chips.map((chip) => chip?.classList.contains('edge-good') || false)).toEqual([true, false, false, false]);
    expect(chips.map((chip) => chip?.classList.contains('edge-bad') || false)).toEqual([false, true, true, false]);
  });
  it('groups realistic reference metrics and explains direction, units and unavailable readings', () => {
    const entries = [
      ['net_profit', 2381.1, 2108.935, 88.56977867372225],
      ['max_drawdown_percent', 2.46, 3.065, 124.59349593495934],
      ['return_to_drawdown', 9.0169, 6.6367, 73.6023],
      ['stagnation_days', 173.625, 169.02, 97.3482],
      ['trade_count', 199, 196.5, 98.7437],
      ['sqn', 3, 3, 100],
      ['profit_factor', 1, 2, Infinity],
    ];
    const rows = entries.map(([metric, original, median, median_as_percent_of_original]) => ({ ...sensitivity.rows[0], metric, original, median, median_as_percent_of_original }));
    const el = dom(renderSensitivityReference({ ...sensitivity, rows }));
    expect([...el.querySelectorAll('.edge-group th')].map((node) => node.textContent)).toEqual(['Rentabilidad', 'Riesgo', 'Consistencia']);
    const metricRows = [...el.querySelectorAll('tbody tr:not(.edge-group)')];
    const find = (name) => metricRows.find((row) => row.querySelector('th').textContent.includes(name));
    expect(find('Beneficio neto').textContent).toContain('88,57 % · ! Adverso');
    expect(find('DD máximo').textContent).toContain('124,59 % · ! Adverso');
    expect(find('Estancamiento').textContent).toContain('97,35 % · ✓ Favorable');
    expect(find('Número de operaciones').textContent).toContain('— Neutral');
    expect(find('SQN').textContent).toContain('100,00 % · — Neutral');
    expect(find('Factor de beneficio').querySelector('td:last-child').textContent).toBe('—');
    expect(find('Beneficio neto').querySelector('th small').textContent).toBe('divisa del informe');
    expect(find('DD máximo').querySelector('th small').textContent).toBe('%');
    expect(find('Beneficio neto').querySelector('.edge-glyph').getAttribute('aria-hidden')).toBe('true');
    expect(el.querySelector('.edge-read').textContent).toContain('0 a 200 %');
    expect(el.textContent).not.toMatch(/[▲▼]/);
  });
  it('provides a chart readout and separated endpoint labels', async () => {
    const root = dom('<div id="stage-panel-monte_carlo"></div>');
    await mountEdgeReference(root, '/endpoint', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ monte_carlo: monte }) }));
    const labels = [...root.querySelectorAll('.edge-end-label')];
    expect(labels).toHaveLength(6);
    expect(root.querySelector('.edge-end-original').textContent).toContain('Original 105,00');
    const positions = labels.map((label) => Number(label.getAttribute('y'))).sort((a, b) => a - b);
    expect(positions.every((value, i) => i === 0 || value - positions[i - 1] >= 16)).toBe(true);
    const slider = root.querySelector('[data-edge-operation]');
    slider.value = '0'; slider.dispatchEvent(new Event('input'));
    expect(root.querySelector('[data-edge-readout]').textContent).toContain('Operación 0');
  });
  it('fails softly in both panels when fetch rejects', async () => {
    const root = dom('<div id="stage-panel-sensitivity">existente</div><div id="stage-panel-monte_carlo">existente</div>');
    await mountEdgeReference(root, '/endpoint', vi.fn().mockRejectedValue(new Error('offline')));
    expect(root.querySelector('#stage-panel-sensitivity').textContent).toContain('No fue posible');
    expect(root.querySelector('#stage-panel-monte_carlo').textContent).toContain('No fue posible');
    expect(root.textContent).toContain('existente');
  });
});
