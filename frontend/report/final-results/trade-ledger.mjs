import { parseUtcTime } from './format.mjs';
import { reportedCalendarInstant } from './charts.mjs';

// Naive server-calendar values use a layout coordinate, not a UTC instant.
export const parseLedgerTime = value => typeof value === 'string' &&
  !/(?:Z|[+-]\d\d:\d\d)$/i.test(value) ? reportedCalendarInstant(value) : parseUtcTime(value);

// Pure projections of the retained, paired closing rows. No persisted balance is rewritten.
export function readLedgers(payload) {
  return { is: payload?.selected_model4_is?.trade_ledger, oos: payload?.final_oos?.trade_ledger };
}

export function buildSample(payload, sample = 'complete', direction = 'all') {
  const ledgers = readLedgers(payload);
  const phases = sample === 'complete' ? ['is', 'oos'] : [sample];
  for (const phase of phases) {
    const ledger = ledgers[phase];
    if (!ledger || ledger.status !== 'available' || !Array.isArray(ledger.trades)) {
      return { available: false, reason: `${phase.toUpperCase()}: ${ledger?.reason || 'registro de operaciones no disponible'}` };
    }
  }
  const utcClock = ledger => ledger.trades.length === 0 || ledger.clock === 'utc' || (!ledger.clock && ledger.trades.every(trade =>
    [trade.close_time, ...(trade.open_time ? [trade.open_time] : [])].every(value => typeof value === 'string' && /(?:Z|[+-]\d\d:\d\d)$/i.test(value))));
  const populatedPhases = phases.filter(phase => ledgers[phase].trades.length > 0);
  const sharedServerClock = sample === 'complete' && populatedPhases.length > 1 &&
    populatedPhases.every(phase => ledgers[phase].clock === 'broker_server_naive_unknown_offset');
  if (sample === 'complete' && populatedPhases.length > 1 && !sharedServerClock && populatedPhases.some(phase => !utcClock(ledgers[phase]))) {
    return { available: false, reason: 'Los relojes de las muestras no tienen una base común verificada' };
  }
  const initial = ledgers[phases[0]].initial_balance;
  const cumulative = !Number.isFinite(initial);
  const baseline = cumulative ? 0 : initial;
  let balance = baseline, peak = baseline, balanceReason = null;
  const points = [];
  for (const phase of phases) {
    let offset = 0;
    if (direction === 'all' && phase === 'oos' && sample === 'complete') {
      if (!Number.isFinite(ledgers.oos.initial_balance)) balanceReason = 'OOS: saldo inicial no disponible para encadenar balances registrados';
      else offset = balance - ledgers.oos.initial_balance;
    }
    for (const trade of ledgers[phase].trades) {
      if (direction !== 'all' && trade.direction !== direction) continue;
      if (!Number.isFinite(trade.net) || !Number.isFinite(parseLedgerTime(trade.close_time))) {
        return { available: false, reason: `${phase.toUpperCase()}: fecha o resultado de cierre no disponible` };
      }
      if (direction === 'all') {
        if (!Number.isFinite(trade.balance_after)) {
          balanceReason = `${phase.toUpperCase()}: balance de cierre no disponible`;
          balance += trade.net;
        } else balance = trade.balance_after + offset;
      } else balance += trade.net;
      peak = Math.max(peak, balance);
      const drawdown = balance - peak;
      points.push({ ...trade, phase, index: points.length + 1, balance, drawdown,
        drawdownPercent: !cumulative && peak > 0 ? drawdown / peak * 100 : null });
    }
  }
  return { available: true, balanceReason, baseline, cumulative, reconstructed: direction !== 'all', points, fifoAssumed: points.some(point => point.fifo_assumed === true), sharedServerClock };
}

// A time scale accepts one value per second. Consecutive closes in the same second
// retain their final balance; the index scale retains every closing row.
export function balanceSeries(sample, axis = 'time') {
  const result = [];
  for (const point of sample.points || []) {
    const time = axis === 'index' ? point.index : Math.floor(parseLedgerTime(point.close_time) / 1000);
    const value = { time, value: point.balance };
    // Completa preserves phase order even when their timestamps overlap; the
    // time chart cannot accept a backwards point. The index chart retains it.
    if (axis === 'time' && result.length && time < result.at(-1).time) continue;
    if (axis === 'time' && result.at(-1)?.time === time) result[result.length - 1] = value;
    else result.push(value);
  }
  return result;
}

// Ordinary least squares on trade indices or supplied elapsed-time coordinates.
export function linearRegression(values, coordinates = values?.map((_, i) => i)) {
  if (!Array.isArray(values) || values.length < 2 || !values.every(Number.isFinite) || !Array.isArray(coordinates) || coordinates.length !== values.length || !coordinates.every(Number.isFinite)) return null;
  const n = values.length, meanX = coordinates.reduce((a, b) => a + b, 0) / n, meanY = values.reduce((a, b) => a + b, 0) / n;
  let xx = 0, xy = 0, yy = 0;
  values.forEach((value, i) => { const x = coordinates[i] - meanX, y = value - meanY; xx += x * x; xy += x * y; yy += y * y; });
  if (xx === 0) return null;
  const slope = xy / xx;
  return { intercept: meanY - slope * meanX, slope, rSquared: yy === 0 ? 1 : Math.max(0, Math.min(1, xy * xy / (xx * yy))) };
}

export function stagnationPeriods(points, baseline = points?.[0]?.balance) {
  if (!points || points.length < 2) return [];
  let high = Math.max(baseline, points[0].balance), start = points[0];
  const periods = [];
  for (let i = 1; i < points.length; i++) {
    const point = points[i];
    if (point.balance > high || i === points.length - 1) {
      const days = (parseLedgerTime(point.close_time) - parseLedgerTime(start.close_time)) / 86400000;
      if (days >= 0) periods.push({ start, end: point, days });
    }
    if (point.balance > high) { high = point.balance; start = point; }
  }
  return periods;
}

export function longestStagnation(points, baseline = points?.[0]?.balance) {
  return stagnationPeriods(points, baseline).reduce((longest, period) => !longest || period.days > longest.days ? period : longest, null);
}
