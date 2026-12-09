import { describe, expect, it } from "vitest";
import { journeyPresentation } from "./presentation.mjs";
import { readFileSync } from "node:fs";
const css = readFileSync("report/final-results/page.css", "utf8");

const fold = (index, net_profit, extra = {}) => ({ index, from_date: `2024-01-${String(index * 2 + 1).padStart(2, '0')}`, to_date: `2024-01-${String(index * 2 + 2).padStart(2, '0')}`, net_profit, total_trades: 3, profit_factor: 1.5, expected_payoff: 2, max_drawdown: 4, max_drawdown_percent: 5, ...extra });
const render = (metrics, overrides = {}) => {
  const node = document.createElement("div");
  node.innerHTML = journeyPresentation([{ key: "classic_walk_forward", available: true, passed: true, profitable_fold_fraction: 2 / 3, max_fold_profit_share: 100 / 140, fold_metrics_json: { value: metrics }, fold_windows_json: { value: metrics.map(({ index, from_date, to_date }) => ({ index, from_date, to_date })) }, ...overrides }]);
  return node;
};

describe("classic walk-forward evidence", () => {
  it('presents the verdict and overview before side-by-side fold evidence and detail', () => {
    const node = render([fold(0, 100), fold(1, -20), fold(2, 40)]);
    const overview = node.querySelector('.wf-overview');
    const charts = node.querySelector('.wf-comparison');
    expect(overview.textContent).toContain('Criterio superado');
    expect(overview.textContent).toContain('Fracción rentable');
    expect(overview.textContent).toContain('Mayor aporte de una ventana');
    expect(overview.textContent).toContain('Beneficio neto total');
    expect(overview.textContent).toContain('Operaciones totales');
    expect(overview.textContent).toContain('Dispersión (CV poblacional)');
    expect([...charts.querySelectorAll('h4')].map(h => h.textContent)).toEqual(['Beneficio neto por ventana', 'Resultado acumulado']);
    expect(charts.querySelector('.evidence-bar[data-sign="negative"]')).not.toBeNull();
    expect(charts.querySelector('.wf-cumulative')).not.toBeNull();
    expect(overview.compareDocumentPosition(charts) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(charts.compareDocumentPosition(node.querySelector('.wf-table')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(node.textContent).toContain('no hay pares IS/OOS');
    expect(node.textContent).toContain('Model1 es evidencia de selección, no aprobación');
    expect(node.textContent).toContain('no curva de capital');
    expect(node.textContent).toContain('divisa no documentada');
    expect(css).toMatch(/\.wf-comparison\s*\{[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/);
    expect(css).toMatch(/@media \(max-width: 760px\)\s*\{[^}]*\.wf-comparison\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/);
  });
  it("renders persisted folds, inclusive days, consistency and charts without IS or parameter columns", () => {
    const node = render([fold(0, 100), fold(1, -20, { profit_factor: null }), fold(2, 40)]);
    const rows = [...node.querySelectorAll('.wf-table tbody tr')];
    expect(rows).toHaveLength(3);
    expect([...rows[0].querySelectorAll('th, td')].map((cell) => cell.textContent)).toEqual(['1', '01 ene 2024 → 02 ene 2024', '2', '3', '100,00', '1,5', '2', '4,00', '5,00 %']);
    expect(rows[0].querySelector('[data-field="days"]').textContent).toBe('2');
    expect(rows[0].querySelector('[data-field="total_trades"]').textContent).toBe('3');
    expect(rows[0].querySelector('[data-field="expected_payoff"]').textContent).toBe('2');
    expect(rows[0].querySelector('[data-field="max_drawdown"]').textContent).toBe('4,00');
    expect(rows[0].querySelector('[data-field="max_drawdown_percent"]').textContent).toContain('5');
    expect(rows[1].querySelector('[data-field="profit_factor"]').textContent).toBe('No disponible');
    expect(node.textContent).toContain('66,67 %');
    expect(node.textContent).toContain('71,43 %');
    expect(node.textContent).toContain('suma de las ventanas rentables');
    expect(node.querySelector('[data-wf-stat="total_net_profit"]').textContent).toContain('120,00');
    expect(node.querySelector('[data-wf-stat="total_trades"]').textContent).toContain('9');
    expect(node.querySelector('[data-wf-stat="worst"]').textContent).toContain('-20,00');
    expect(node.querySelector('[data-wf-stat="best"]').textContent).toContain('100,00');
    expect(node.querySelector('[data-wf-stat="cv"]').textContent).toContain('122,47 %');
    expect([...node.querySelectorAll('.wf-cumulative circle title')].map((title) => title.textContent)).toEqual(['Ventana 1: 100,00', 'Ventana 2: 80,00', 'Ventana 3: 120,00']);
    expect(node.querySelector('.evidence-bar[data-sign="negative"]')).not.toBeNull();
    expect(node.textContent).toContain('parámetros fijos');
    expect(node.querySelector('.wf-table thead').textContent).not.toMatch(/IS|parámetros/i);
  });
  it('shows cumulative axis ticks, persisted window labels and visible values', () => {
    const node = render([fold(0, 100), fold(1, -20), fold(2, 40)]);
    const svg = node.querySelector('.wf-cumulative');
    expect([...svg.querySelectorAll('.wf-point-label')].map((el) => el.textContent)).toEqual(['V1', 'V2', 'V3']);
    expect([...svg.querySelectorAll('.wf-value-label')].map((el) => el.textContent)).toEqual(['100,00', '80,00', '120,00']);
    expect([...svg.querySelectorAll('.wf-tick')].map((el) => el.textContent)).toEqual(['0', '120,00']);
    expect(svg.querySelector('.wf-axis')).not.toBeNull();
    expect(node.querySelector('.wf-table thead th:nth-child(3)').classList.contains('num')).toBe(true);
    expect([...node.querySelectorAll('.wf-table tbody td[data-field]')].every((cell) => cell.classList.contains('num'))).toBe(true);
    expect(node.querySelector('.wf-explanation').classList.contains('muted')).toBe(true);
  });
  it('keeps compact headers with full descriptions and an unwrapped chart with bounded labels', () => {
    const node = render([fold(0, 100), fold(1, -20), fold(2, 40)]);
    const headers = [...node.querySelectorAll('.wf-table thead th')];
    expect(headers.map((h) => h.textContent)).toEqual(['N.º', 'Desde → hasta', 'Días', 'Ops.', 'Beneficio neto', 'PF', 'Expectativa', 'DD máx.', 'DD % (en DD máx.)']);
    expect(headers.map((h) => h.title)).toEqual(['Número de ventana', 'Desde → hasta', 'Días en ventana', 'Operaciones', 'Beneficio neto', 'Factor de beneficio', 'Expectativa', 'DD monetario máximo', 'DD % (en DD monetario máx.)']);
    const svg = node.querySelector('.wf-cumulative');
    expect(svg.closest('.wf-chart-region')).toBeNull();
    const [, , width, height] = svg.getAttribute('viewBox').split(' ').map(Number);
    for (const label of svg.querySelectorAll('text')) {
      const x = Number(label.getAttribute('x')), y = Number(label.getAttribute('y'));
      const length = Number(label.getAttribute('textLength'));
      const anchor = label.getAttribute('text-anchor');
      const start = x - (anchor === 'middle' ? length / 2 : anchor === 'end' ? length : 0);
      expect(start).toBeGreaterThanOrEqual(0);
      expect(start + length).toBeLessThanOrEqual(width);
      expect(y).toBeGreaterThanOrEqual(12);
      expect(y).toBeLessThanOrEqual(height - 3);
    }
  });
  it('bounds three-fold label sizes at desktop and mobile chart widths', () => {
    const svg = render([fold(0, 100), fold(1, -20), fold(2, 40)]).querySelector('.wf-cumulative');
    const width = Number(svg.getAttribute('viewBox').split(' ')[2]);
    const maxWidth = Number(css.match(/\.wf-cumulative \{[^}]*max-width:\s*(\d+)px/)?.[1]);
    const desktopFont = Number(css.match(/\.wf-cumulative text \{[^}]*font:\s*(\d+)px/)?.[1]);
    const mobileFont = Number(css.match(/@media \(max-width: 760px\)\s*\{\s*\.wf-cumulative text \{\s*font-size:\s*(\d+)px/)?.[1]);
    expect({ width, maxWidth, desktopFont, mobileFont }).toEqual({ width: 370, maxWidth: 390, desktopFont: 12, mobileFont: 14 });
    for (const size of [Math.min(640, maxWidth) / width * desktopFont, 305 / width * mobileFont]) {
      expect(size).toBeGreaterThanOrEqual(11);
      expect(size).toBeLessThanOrEqual(14);
    }
  });
  it('uses persisted fold identities in cumulative titles and accessible label', () => {
    const node = render([fold(0, 100), fold(2, 40)]);
    expect([...node.querySelectorAll('.wf-cumulative circle title')].map((title) => title.textContent)).toEqual(['Ventana 1: 100,00', 'Ventana 3: 140,00']);
    expect(node.querySelector('.wf-cumulative').getAttribute('aria-label')).toContain('Ventana 3: 140,00');
    expect([...node.querySelectorAll('.wf-point-label')].map((el) => el.textContent)).toEqual(['V1', 'V3']);
  });
  it('uses only the documented provenance currency', () => {
    const metrics = [fold(0, 100)];
    const node = render(metrics, { provenance_json: { available: true, value: { robustness_backtest_kwargs: { currency: 'USD' } } } });
    expect(node.querySelector('.wf-table caption').textContent).toContain('USD');
    expect(node.querySelector('[data-field="net_profit"]').textContent).toBe('100,00 USD');
    expect(node.querySelector('.wf-cumulative title').textContent).toBe('Ventana 1: 100,00 USD');
    expect(render(metrics).querySelector('.wf-table caption').textContent).toContain('divisa no documentada');
  });
  it('does not link mismatched dates, retain the conflicting measurement and withhold aggregates', () => {
    const metric = fold(0, 100);
    const node = render([metric], { fold_windows_json: { value: [{ index: 0, from_date: '2024-01-03', to_date: '2024-01-04' }] } });
    expect(node.querySelector('.wf-table tbody').textContent).toContain('Conflicto');
    expect(node.querySelector('.wf-table tbody').textContent).toContain('100,00');
    expect(node.textContent).toContain('Ventana declarada sin vínculo');
    expect(node.querySelector('[data-wf-stat="total_net_profit"]').textContent).toContain('No disponible');
    expect(node.querySelector('.wf-cumulative')).toBeNull();
  });
  it('retains the unique window independently when metric identities are duplicated', () => {
    const metrics = [fold(0, 100, { from_date: null, to_date: null }), fold(0, 40, { from_date: null, to_date: null })];
    const node = render(metrics, { fold_windows_json: { value: [{ index: 0, from_date: '2024-01-01', to_date: '2024-01-02' }] } });
    expect(node.textContent).toContain('Ventana declarada sin vínculo: 01 ene 2024 → 02 ene 2024');
    expect(node.querySelector('[data-wf-stat="total_net_profit"]').textContent).toContain('No disponible');
  });
  it('does not display normalized invalid dates', () => {
    const node = render([fold(0, 100, { from_date: '2024-02-30', to_date: '2024-03-02' })]);
    expect(node.querySelector('.wf-table tbody tr td').textContent).toBe('Fechas no disponibles');
    expect(node.querySelector('[data-field="days"]').textContent).toBe('No disponible');
  });
  it('does not fabricate totals, cumulative values or CV for missing profits', () => {
    const node = render([fold(0, 10), fold(1, null), fold(2, 20)]);
    expect(node.querySelector('[data-wf-stat="total_net_profit"]').textContent).toContain('No disponible');
    expect(node.querySelector('[data-wf-stat="cv"]').textContent).toContain('No disponible');
    expect(node.querySelectorAll('.wf-cumulative circle')).toHaveLength(1);
  });
  it.each([[100, -70, 20], [100, -20, 40]])('retains an unidentifiable fold and withholds whole-run statistics (%s, %s, %s)', (first, middle, last) => {
    const node = render([fold(0, first), fold(1, middle, { index: null }), fold(2, last)]);
    expect(node.querySelectorAll('.wf-table tbody tr').length).toBeGreaterThanOrEqual(3);
    expect(node.querySelector('.wf-table tbody').textContent).toContain('Sin vínculo');
    for (const key of ['total_net_profit', 'worst', 'best', 'cv', 'total_trades']) {
      expect(node.querySelector(`[data-wf-stat="${key}"]`).textContent).toContain('No disponible');
    }
    expect(node.querySelector('.wf-cumulative')).toBeNull();
  });
  it('discloses an unlinked window separately without duplicating its measured fold', () => {
    const node = render([
      fold(0, 100, { from_date: '2024-01-01', to_date: '2024-01-04' }),
      fold(1, -70, { index: null, from_date: '2024-01-06', to_date: '2024-01-09' }),
      fold(2, 20, { from_date: '2024-01-11', to_date: '2024-01-14' }),
    ]);
    const rows = [...node.querySelectorAll('.wf-table tbody tr')];
    expect(rows).toHaveLength(3);
    expect(node.querySelectorAll('.evidence-bar')).toHaveLength(3);
    const unlinked = rows.find((row) => row.querySelector('th').textContent === 'Sin vínculo');
    expect(unlinked.querySelector('[data-field="net_profit"]').textContent).toBe('-70,00');
    expect(node.textContent).toContain('Ventana declarada sin vínculo: 06 ene 2024 → 09 ene 2024');
    for (const key of ['total_net_profit', 'worst', 'best', 'cv', 'total_trades']) {
      expect(node.querySelector(`[data-wf-stat="${key}"]`).textContent).toContain('No disponible');
    }
    expect(node.querySelector('.wf-cumulative')).toBeNull();
  });
  it('withholds whole-run statistics for duplicate identities', () => {
    const node = render([fold(0, 100), fold(1, -20), fold(1, 40)]);
    expect(node.querySelectorAll('.wf-table tbody tr').length).toBeGreaterThanOrEqual(3);
    for (const key of ['total_net_profit', 'worst', 'best', 'cv', 'total_trades']) {
      expect(node.querySelector(`[data-wf-stat="${key}"]`).textContent).toContain('No disponible');
    }
    expect(node.querySelector('.wf-cumulative')).toBeNull();
  });
  it('labels the percent at maximal monetary drawdown rather than the relative maximum', () => {
    const node = render([fold(0, 100, { max_drawdown: 80, max_drawdown_percent: 2 })]);
    expect(node.querySelector('.wf-table thead th:last-child').title).toBe('DD % (en DD monetario máx.)');
    expect(node.querySelector('[data-field="max_drawdown_percent"]').textContent).toBe('2,00 %');
  });
  it('does not calculate CV for a nonpositive mean or fewer than two folds', () => {
    for (const metrics of [[fold(0, 1)], [fold(0, -10), fold(1, 10)], [fold(0, -5), fold(1, -10)]]) {
      expect(render(metrics).querySelector('[data-wf-stat="cv"]').textContent).toContain('No disponible');
    }
  });
});
