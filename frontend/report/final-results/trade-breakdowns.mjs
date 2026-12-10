import { buildSample, parseLedgerTime } from './trade-ledger.mjs';

const durationLabels = ['<1 h', '1–4 h', '4–24 h', '1–3 d', '3–7 d', '>7 d'];
const durationLimits = [3600, 14400, 86400, 259200, 604800];
const bucket = label => ({ label, count: 0, net: 0 });
function stats(points) {
  const wins = points.filter(p => p.net > 0);
  const losses = points.filter(p => p.net < 0);
  const grossWins = wins.reduce((sum, p) => sum + p.net, 0);
  const grossLosses = -losses.reduce((sum, p) => sum + p.net, 0);
  return { trades: points.length, net: points.reduce((sum, p) => sum + p.net, 0),
    profitFactor: grossLosses ? grossWins / grossLosses : grossWins > 0 ? Infinity : null,
    winPercent: points.length ? wins.length / points.length * 100 : null };
}

// Calendar buckets use tester wall-clock opening fields; years use closing fields.
export function buildBreakdowns(payload, sample = 'complete') {
  if (!['complete', 'is', 'oos'].includes(sample)) return { available: false, reason: 'Muestra no disponible' };
  const source = buildSample(payload, sample);
  if (!source.available) return source;
  const points = source.points;
  if (points.some(p => !Number.isFinite(parseLedgerTime(p.open_time)) || !Number.isFinite(p.duration_seconds) || p.duration_seconds < 0 || !['long', 'short'].includes(p.direction))) {
    return { available: false, reason: 'Fecha de apertura, duración o dirección no disponible' };
  }
  const months = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic'].map(bucket);
  const weekdays = ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom'].map(bucket);
  const hours = Array.from({ length: 24 }, (_, i) => bucket(`${String(i).padStart(2, '0')}:00`));
  const durations = durationLabels.map(bucket), years = new Map();
  let winners = 0, losers = 0, win = 0, loss = 0;
  for (const point of points) {
    const open = new Date(parseLedgerTime(point.open_time)), year = new Date(parseLedgerTime(point.close_time)).getUTCFullYear();
    if (!years.has(year)) years.set(year, []);
    years.get(year).push(point);
    let index = durationLimits.findIndex(limit => point.duration_seconds < limit);
    // Exactly seven days belongs to the 3–7 day bucket.
    if (point.duration_seconds === 604800) index = 4;
    if (index < 0) index = 5;
    for (const row of [months[open.getUTCMonth()], weekdays[(open.getUTCDay() + 6) % 7], hours[open.getUTCHours()], durations[index]]) { row.count++; row.net += point.net; }
    win = point.net > 0 ? win + 1 : 0; loss = point.net < 0 ? loss + 1 : 0;
    winners = Math.max(winners, win); losers = Math.max(losers, loss);
  }
  return { available: true, fifoAssumed: source.fifoAssumed, sharedServerClock: source.sharedServerClock,
    years: [...years].sort(([a], [b]) => a - b).map(([year, rows]) => ({ year, ...stats(rows), sample: rows.some(p => p.phase === 'is') && rows.some(p => p.phase === 'oos') ? 'IS/OOS' : rows[0].phase.toUpperCase() })),
    months, weekdays, hours, durations,
    directions: { long: stats(points.filter(p => p.direction === 'long')), short: stats(points.filter(p => p.direction === 'short')) },
    streaks: { winners, losers } };
}
