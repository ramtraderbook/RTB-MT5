import { expect, it } from 'vitest';
import { journeyPresentation } from './presentation.mjs';

it.each([[10, '0', '100'], [-10, '100', '0'], [0, '50', '50'], [null, '50', null]])(
  'S25: all-null slots retain only evidenced references (baseline %s)', (baseline, zero, marker) => {
    const row = { key: 'sensitivity', available: true, baseline_net_profit: baseline,
      grid_points_json: { value: [0, 1].map(index => ({ index, offset: index, params: { p: index } })) },
      grid_metrics_json: { value: [0, 1].map(index => ({ index, net_profit: null })) } };
    const before = JSON.stringify(row), host = document.createElement('div');
    host.innerHTML = journeyPresentation([row]);
    expect(host.querySelectorAll('.bar-fill')).toHaveLength(0);
    expect([...host.querySelectorAll('.bar-value')].map(x => x.textContent)).toEqual(['sin dato', 'sin dato']);
    expect([...host.querySelectorAll('.bar-zero-line')].map(x => x.getAttribute('x1'))).toEqual([zero, zero]);
    expect([...host.querySelectorAll('.bar-baseline')].map(x => x.getAttribute('x1'))).toEqual(marker === null ? [] : [marker, marker]);
    expect(JSON.stringify(row)).toBe(before);
  }
);
