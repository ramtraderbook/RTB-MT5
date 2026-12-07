import { describe, expect, it } from "vitest";
import { journeyPresentation } from "./presentation.mjs";

const fold = (index, net_profit, extra = {}) => ({ index, from_date: `2024-01-0${index + 1}`, to_date: `2024-01-0${index + 2}`, net_profit, total_trades: 3, profit_factor: 1.5, expected_payoff: 2, max_drawdown: 4, max_drawdown_percent: 5, ...extra });
const render = (metrics) => {
  const node = document.createElement("div");
  node.innerHTML = journeyPresentation([{ key: "classic_walk_forward", available: true, passed: true, profitable_fold_fraction: 0.25, max_fold_profit_share: 0.8, fold_metrics_json: { value: metrics }, fold_windows_json: { value: metrics.map(({ index, from_date, to_date }) => ({ index, from_date, to_date })) } }]);
  return node;
};

describe("classic walk-forward evidence", () => {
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
    expect(node.textContent).toContain('25,00 %');
    expect(node.textContent).toContain('80,00 %');
    expect(node.querySelector('[data-wf-stat="total_net_profit"]').textContent).toContain('120,00');
    expect(node.querySelector('[data-wf-stat="total_trades"]').textContent).toContain('9');
    expect(node.querySelector('[data-wf-stat="worst"]').textContent).toContain('-20,00');
    expect(node.querySelector('[data-wf-stat="best"]').textContent).toContain('100,00');
    expect(node.querySelector('[data-wf-stat="cv"]').textContent).toContain('122,47 %');
    expect(node.querySelectorAll('.wf-cumulative circle')).toHaveLength(3);
    expect(node.querySelector('.evidence-bar[data-sign="negative"]')).not.toBeNull();
    expect(node.textContent).toContain('parámetros fijos');
    expect(node.querySelector('.wf-table thead').textContent).not.toMatch(/IS|parámetros/i);
  });
  it('does not fabricate totals, cumulative values or CV for missing profits', () => {
    const node = render([fold(0, 10), fold(1, null), fold(2, 20)]);
    expect(node.querySelector('[data-wf-stat="total_net_profit"]').textContent).toContain('No disponible');
    expect(node.querySelector('[data-wf-stat="cv"]').textContent).toContain('No disponible');
    expect(node.querySelectorAll('.wf-cumulative circle')).toHaveLength(1);
  });
  it('does not calculate CV for a nonpositive mean or fewer than two folds', () => {
    for (const metrics of [[fold(0, 1)], [fold(0, -10), fold(1, 10)], [fold(0, -5), fold(1, -10)]]) {
      expect(render(metrics).querySelector('[data-wf-stat="cv"]').textContent).toContain('No disponible');
    }
  });
});
