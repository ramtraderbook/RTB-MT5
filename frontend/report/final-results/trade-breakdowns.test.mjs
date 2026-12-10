import { it, expect } from 'vitest';
import { buildBreakdowns } from './trade-breakdowns.mjs';
const trade = (net, open_time, duration_seconds, direction = 'long') => ({ net, open_time, close_time: open_time, duration_seconds, direction });
const ledger = trades => ({ status: 'available', initial_balance: 100, trades });
const payload = (is, oos = []) => ({ selected_model4_is: { trade_ledger: ledger(is) }, final_oos: { trade_ledger: ledger(oos) } });
it('computes year, calendar, directions and streaks from net and UTC opening times', () => {
  const data = payload([trade(10, '2024-01-01T23:00:00Z', 0), trade(-5, '2024-01-02T00:00:00Z', 3600, 'short'), trade(0, '2024-01-02T00:00:00Z', 3600)], [trade(7, '2024-01-03T03:00:00Z', 1)]);
  const result = buildBreakdowns(data);
  expect(result.years[0]).toMatchObject({ year: 2024, net: 12, profitFactor: 3.4, trades: 4, winPercent: 50, sample: 'IS/OOS' });
  expect(result.months[0]).toMatchObject({ net: 12, count: 4 });
  expect(result.weekdays[0]).toMatchObject({ net: 10, count: 1 });
  expect(result.hours[23]).toMatchObject({ net: 10, count: 1 });
  expect(result.directions.short).toMatchObject({ net: -5, trades: 1, profitFactor: 0, winPercent: 0 });
  expect(result.streaks).toEqual({ winners: 1, losers: 1 });
  expect(buildBreakdowns(data, 'oos').years[0]).toMatchObject({ net: 7, profitFactor: Infinity, sample: 'OOS' });
});
it('assigns exact duration boundaries and handles unavailable evidence', () => {
  const seconds = [3599, 3600, 14400, 86400, 259200, 604800, 604801];
  const result = buildBreakdowns(payload(seconds.map((s, i) => trade(i + 1, '2024-01-01T00:00:00Z', s))));
  expect(result.durations.map(row => row.count)).toEqual([1, 1, 1, 1, 2, 1]);
  expect(buildBreakdowns({}).available).toBe(false);
  expect(buildBreakdowns(payload([trade(1, 'bad', 1)])).available).toBe(false);
});

it('buckets naive wall-clock dates independently of local timezone', () => {
  const previous = process.env.TZ; process.env.TZ = 'America/New_York';
  try {
    const result = buildBreakdowns(payload([trade(1, '2024-01-01T23:30:00', 60)]));
    expect(result.weekdays[0].count).toBe(1); expect(result.hours[23].count).toBe(1);
    expect(result.hours[0].count).toBe(0); expect(result.years[0].year).toBe(2024);
  } finally { if (previous === undefined) delete process.env.TZ; else process.env.TZ = previous; }
});
