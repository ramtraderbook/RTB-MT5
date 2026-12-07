import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { journeyPresentation } from './presentation.mjs';
import { renderSummary } from './summary.mjs';

const css = readFileSync('report/final-results/polish.css', 'utf8');
const dom = (html) => { const root = document.createElement('div'); root.innerHTML = html; return root; };
describe('re-audit presentation', () => {
  it('prevents split optimization values and adapts point cards', () => {
    expect(css).toMatch(/\.optimization-point[^}]*\.parameter-map dd[^}]*white-space:\s*nowrap/s);
    expect(css).toMatch(/\.optimization-points\s*\{[^}]*grid-template-columns:\s*(?:1fr|repeat\(1,)/s);
  });
  it('associates percentile dots with card labels and identifies the evidenced run conservatively', () => {
    const node = dom(journeyPresentation([{ key: 'monte_carlo', available: true, backtest_id: 2, result_json: { value: { profit_p10: -5, profit_p50: 0, profit_p90: 30 } } }]));
    const plot = node.querySelector('.ladder-plot[data-measure="balance"]');
    expect([...plot.querySelectorAll('[data-quantile] text')].map((el) => el.textContent)).toEqual(['P10', 'P50', 'P90']);
    expect(node.querySelector('.mc-opening').textContent).toContain('Ejecución de referencia no identificada');
    expect(node.querySelector('.mc-opening').textContent).toContain('backtest n.º 2');
    expect(node.textContent).toContain('divisa no documentada');
  });
  it('keeps unavailable comparison cells readable and narrows the headline composition', () => {
    const run = { metrics: { total_net_profit: 0 }, trade_metrics: { status: 'unavailable', reason: 'sin datos' } };
    const node = dom(renderSummary(run, run, 'comparativo'));
    expect(node.querySelector('[aria-label="No disponible: sin datos"]').textContent).toBe('No disponible');
    expect(css).toMatch(/\.summary-content[^}]*\.summary-unavailable[^}]*white-space:\s*nowrap/s);
    expect(css).toMatch(/\.summary-hero\s*\{[^}]*max-width:/s);
  });
  it('gives the rail arrows their own space rather than covering tab labels', () => {
    expect(css).toMatch(/\.stage-rail-container\[data-rail-overflow="true"\][^}]*\.stage-rail[^}]*margin-inline:/s);
  });
});
