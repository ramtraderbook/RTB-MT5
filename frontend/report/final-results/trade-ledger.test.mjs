import { describe, it, expect } from 'vitest';
import { buildSample, longestStagnation, stagnationPeriods, balanceSeries, linearRegression } from './trade-ledger.mjs';

const trade = (day, net, direction = 'long') => ({ close_time: `2024-01-${String(day).padStart(2, '0')}T00:00:00Z`, net, direction });
const ledger = (initial_balance, trades) => { let balance = initial_balance ?? 0; return { status: 'available', initial_balance, trades: trades.map(t => ({ ...t, balance_after: t.balance_after ?? (balance += t.net) })) }; };
const payload = { selected_model4_is: { trade_ledger: ledger(100, [trade(1, 10), trade(3, -20, 'short'), trade(6, 5)]) }, final_oos: { trade_ledger: ledger(500, [trade(8, 30)]) } };

describe('trade ledger samples', () => {
  it('allows complete on matching broker server clock with notice, and refuses mixed or undocumented clocks', () => {
    const left = { ...ledger(100, [{ ...trade(1, 10), close_time: '2024-01-01T12:00:00' }]), clock: 'broker_server_naive_unknown_offset' };
    const right = { ...ledger(100, [{ ...trade(2, 5), close_time: '2024-01-02T12:00:00' }]), clock: 'broker_server_naive_unknown_offset' };
    const shared = buildSample({ selected_model4_is: { trade_ledger: left }, final_oos: { trade_ledger: right } }, 'complete');
    expect(shared.available).toBe(true);
    expect(shared.sharedServerClock).toBe(true);
    expect(shared.points.map(p => p.balance)).toEqual([110, 115]);
    expect(buildSample({ selected_model4_is: { trade_ledger: left }, final_oos: { trade_ledger: right } }, 'is').sharedServerClock).toBe(false);
    const mixed = buildSample({ selected_model4_is: { trade_ledger: left }, final_oos: { trade_ledger: { ...ledger(100, [trade(2, 5)]), clock: 'utc' } } }, 'complete');
    expect(mixed.available).toBe(false);
    expect(mixed.reason).toContain('reloj');
    const legacy = { selected_model4_is: { trade_ledger: ledger(100, [{ ...trade(1, 10), close_time: '2024-01-01T00:00:00' }]) }, final_oos: { trade_ledger: ledger(100, [{ ...trade(2, 5), close_time: '2024-01-02T00:00:00' }]) } };
    expect(buildSample(legacy, 'complete').available).toBe(false);
  });
  it('chains complete, preserves run baselines and filters direction', () => {
    expect(buildSample(payload, 'complete').points.map(p => p.balance)).toEqual([110, 90, 95, 125]);
    expect(buildSample(payload, 'is').points.map(p => p.balance)).toEqual([110, 90, 95]);
    expect(buildSample(payload, 'oos').points.map(p => p.balance)).toEqual([530]);
    expect(buildSample(payload, 'complete', 'short').points.map(p => p.balance)).toEqual([80]);
  });
  it('projects balances by close time or trade index without losing simultaneous closes', () => {
    const sample = buildSample(payload, 'is');
    expect(balanceSeries(sample, 'time').map(point => point.time)).toEqual([1704067200, 1704240000, 1704499200]);
    expect(balanceSeries(sample, 'index').map(point => point.time)).toEqual([1, 2, 3]);
    const same = buildSample({ selected_model4_is: { trade_ledger: ledger(100, [trade(1, 10), trade(1, -3)]) } }, 'is');
    expect(balanceSeries(same, 'time')).toEqual([{ time: 1704067200, value: 107 }]);
    expect(balanceSeries(same, 'index').map(point => point.value)).toEqual([110, 107]);
  });
  it('drops non-monotonic complete time points without reordering index points', () => {
    const overlapping = { selected_model4_is: { trade_ledger: ledger(100, [trade(3, 10), trade(6, -5)]) }, final_oos: { trade_ledger: ledger(100, [trade(2, 4), trade(8, 1)]) } };
    const sample = buildSample(overlapping, 'complete');
    expect(balanceSeries(sample, 'index').map(point => point.value)).toEqual([110, 105, 109, 110]);
    expect(balanceSeries(sample, 'time').map(point => point.value)).toEqual([110, 105, 110]);
  });
  it('calculates drawdown against the displayed peak', () => {
    const points = buildSample(payload, 'is').points;
    expect(points.map(p => p.drawdown)).toEqual([0, -20, -15]);
    expect(points[1].drawdownPercent).toBeCloseTo(-20 / 110 * 100);
  });
  it('labels a cumulative baseline when capital is absent', () => {
    const sample = buildSample({ selected_model4_is: { trade_ledger: ledger(null, [trade(1, 10)]) } }, 'is');
    expect(sample.baseline).toBe(0); expect(sample.cumulative).toBe(true); expect(sample.points[0].balance).toBe(10);
  });
  it('uses recorded balances and chains the recorded IS ending balance', () => {
    const data = { selected_model4_is: { trade_ledger: ledger(1000, [{ ...trade(1, 23), balance_after: 1022 }]) }, final_oos: { trade_ledger: ledger(1000, [{ ...trade(2, 10), balance_after: 1009 }]) } };
    expect(buildSample(data).points.map(p => p.balance)).toEqual([1022, 1031]);
    const filtered = buildSample(data, 'complete', 'long');
    expect(filtered.points.map(p => p.balance)).toEqual([1023, 1033]);
    expect(filtered.reconstructed).toBe(true);
  });
  it('never derives drawdown percent without initial capital', () => {
    const sample = buildSample({ selected_model4_is: { trade_ledger: ledger(null, [trade(1, 10), trade(2, -5)]) } }, 'is');
    expect(sample.points[1].drawdown).toBe(-5);
    expect(sample.points[1].drawdownPercent).toBeNull();
  });
  it('does not replace unavailable evidence with an empty chart', () => {
    const sample = buildSample({ selected_model4_is: { trade_ledger: { status: 'unavailable', reason: 'missing evidence', trades: [] } } }, 'is');
    expect(sample.available).toBe(false); expect(sample.reason).toContain('missing evidence');
  });
  it('detects longest stagnation through the last trade and handles none or a single trade', () => {
    expect(longestStagnation(buildSample(payload, 'is').points).days).toBe(5);
    expect(longestStagnation(buildSample(payload, 'oos').points)).toBeNull();
    expect(longestStagnation(buildSample({ selected_model4_is: { trade_ledger: ledger(100, [trade(1, 1), trade(2, 1)]) } }, 'is').points, 100).days).toBe(1);
    const underwater = buildSample({ selected_model4_is: { trade_ledger: ledger(100, [trade(1, -20), trade(9, 1)]) } }, 'is');
    expect(longestStagnation(underwater.points, underwater.baseline).days).toBe(8);
  });
});

it('shares the longest definition with all non-overlapping periods, including ties and unavailable data', () => {
  const ties = buildSample({ selected_model4_is: { trade_ledger: ledger(100, [trade(1, 1), trade(3, 1), trade(5, 1)]) } }, 'is');
  for (const sample of [buildSample(payload, 'is'), buildSample(payload, 'oos'), ties, { points: [] }, {}]) {
    const periods = stagnationPeriods(sample.points, sample.baseline);
    const max = periods.reduce((best, period) => !best || period.days > best.days ? period : best, null);
    expect(longestStagnation(sample.points, sample.baseline)).toEqual(max);
  }
  expect(stagnationPeriods(ties.points, ties.baseline).map(p => p.days)).toEqual([2, 2]);
});

it('fits ordinary least squares and refuses insufficient data', () => {
  expect(linearRegression([])).toBeNull();
  expect(linearRegression([5])).toBeNull();
  expect(linearRegression([2, 5, 8])).toEqual({ intercept: 2, slope: 3, rSquared: 1 });
  expect(linearRegression([8, 5, 2])).toEqual({ intercept: 8, slope: -3, rSquared: 1 });
  expect(linearRegression([4, 4, 4]).rSquared).toBe(1);
  expect(linearRegression([0, 1, 10], [0, 1, 10])).toEqual({ intercept: 0, slope: 1, rSquared: 1 });
});

import { parseLedgerTime } from './trade-ledger.mjs';
it('interprets naive ledger timestamps as tester wall-clock fields and preserves offsets', () => {
  expect(parseLedgerTime('2024-01-01T23:30:00')).toBe(Date.UTC(2024, 0, 1, 23, 30));
  expect(parseLedgerTime('2024-01-01T23:30:00+02:00')).toBe(Date.UTC(2024, 0, 1, 21, 30));
  expect(parseLedgerTime('2024-01-01T23:30:00Z')).toBe(Date.UTC(2024, 0, 1, 23, 30));
});
