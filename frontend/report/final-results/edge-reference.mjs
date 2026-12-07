import { escapeHtml as e } from './presentation.mjs';
import { formatSpanishNumber } from './format.mjs';

const labels = {
  net_profit: 'Beneficio neto · divisa del informe', max_drawdown_percent: 'DD máximo (%)', profit_factor: 'Factor de beneficio',
  stagnation_trades: 'Estancamiento (operaciones)', stagnation_days: 'Estancamiento (días)',
  win_rate_percent: 'Aciertos (%)', return_to_drawdown: 'Ret/DD', sqn: 'SQN',
  average_trade: 'Resultado medio por operación · divisa del informe', max_consecutive_losses: 'Pérdidas consecutivas máximas (operaciones)',
  payout_ratio: 'Ratio ganancia / pérdida', expectancy: 'Esperanza matemática · divisa del informe', max_loss: 'Pérdida máxima · divisa del informe',
  stability_r_squared: 'Estabilidad (R²)', trade_count: 'Número de operaciones',
};
const mcFields = ['net_profit', 'max_drawdown_percent', 'profit_factor', 'stagnation_trades', 'win_rate_percent', 'return_to_drawdown', 'sqn', 'average_trade', 'max_consecutive_losses', 'payout_ratio', 'expectancy', 'max_loss'];
const shortLabels = ['Beneficio', 'DD máx.', 'Factor benef.', 'Estanc.', 'Aciertos', 'Ret/DD', 'SQN', 'Prom. trade', 'Rachas pérd.', 'Payout', 'Esperanza', 'Pérd. máx.'];
const integers = new Set(['stagnation_trades', 'stagnation_days', 'max_consecutive_losses', 'trade_count']);
const percentages = new Set(['max_drawdown_percent', 'win_rate_percent', 'percent']);
const signed = new Set(['net_profit', 'average_trade', 'expectancy', 'max_loss']);
const note = '<p>Valores de referencia descriptivos: no son un criterio ni un veredicto y no autorizan gasto OOS ni exportación.</p>';
const number = (value, field, median = false) => new Intl.NumberFormat('es-ES', { minimumFractionDigits: integers.has(field) ? (median && !Number.isInteger(value) ? 1 : 0) : 2, maximumFractionDigits: integers.has(field) ? (median ? 1 : 0) : 2, useGrouping: 'always' }).format(value) + (percentages.has(field) ? ' %' : '');
const cell = (value, reason, field, median = false) => Number.isFinite(value)
  ? `<td class="num${signed.has(field) && value !== 0 ? (value > 0 ? ' sign-positive' : ' sign-negative') : ''}">${e(number(value, field, median))}</td>`
  : `<td class="num cell-null" title="${e(reason || 'La evidencia no proporciona este valor')}">No disponible</td>`;
const unavailable = (block) => `<p class="unavailable">No disponible: ${e(block?.reason || 'evidencia no disponible')}</p>`;
const counts = (row) => `Vecinos disponibles: ${e(row.available_neighbours)} · no disponibles: ${e(row.unavailable_neighbours)}`;

export function renderSensitivityReference(block) {
  if (!block?.available) return `<section class="edge-reference"><h4>Referencia de sensibilidad</h4>${note}${unavailable(block)}</section>`;
  const data = block.rows || [];
  const shared = data.length && data.every((row) => row.available_neighbours === data[0].available_neighbours && row.unavailable_neighbours === data[0].unavailable_neighbours);
  const rows = data.map((row) => `<tr><th scope="row">${e(labels[row.metric] || row.metric)}${shared ? '' : `<small>${counts(row)}</small>`}</th>${cell(row.original, row.original_reason, row.metric)}${cell(row.median, row.median_reason, row.metric, true)}${cell(row.median_as_percent_of_original, row.percent_reason, 'percent')}</tr>`).join('');
  return `<section class="edge-reference"><h4>Referencia de sensibilidad</h4><div class="edge-notes">${note}<p>Punto base: ${e(block.baseline_point)} (sensitivity:0) · Vecinos: ${e(block.neighbour_count)}</p><p>Cómo leer esta tabla: compara el valor original con la mediana de los vecinos y su porcentaje respecto al original.</p>${shared ? `<p>${counts(data[0])}</p>` : ''}</div><table class="data-table edge-sensitivity-table"><colgroup><col><col><col><col></colgroup><thead><tr><th>Métrica</th><th class="num">Original</th><th class="num">Mediana</th><th class="num" title="Mediana como % del original">% del original</th></tr></thead><tbody>${rows}</tbody></table></section>`;
}

function bandChart(bands) {
  if (!Array.isArray(bands) || !bands.length || !bands.every((p) => ['trade_index', 'original', 'p5', 'p25', 'p50', 'p75', 'p95'].every((k) => Number.isFinite(p[k])))) return '<p class="unavailable">Curvas de balance no disponibles.</p>';
  const values = bands.flatMap((p) => [p.original, p.p5, p.p25, p.p50, p.p75, p.p95]);
  const min = Math.min(...values), max = Math.max(...values), first = bands[0].trade_index, last = bands[bands.length - 1].trade_index;
  const x = (v) => 105 + (last === first ? 0 : (v - first) / (last - first) * 675);
  const y = (v) => 215 - (max === min ? 0.5 : (v - min) / (max - min)) * 175;
  const points = (key, seq = bands) => seq.map((p) => `${x(p.trade_index).toFixed(2)},${y(p[key]).toFixed(2)}`);
  const line = (key) => `M${points(key).join(' L')}`;
  const area = (low, high) => `M${[...points(high), ...points(low, [...bands].reverse())].join(' L')} Z`;
  const yTicks = (max === min ? [max] : Array.from({ length: 5 }, (_, i) => max - (max - min) * i / 4)).map((value) => `<line class="edge-gridline" x1="105" y1="${y(value)}" x2="780" y2="${y(value)}"/><text class="edge-y-tick" x="98" y="${y(value)}" text-anchor="end" dominant-baseline="middle">${e(number(value, 'money'))}</text>`).join('');
  const xValues = [...new Set([first, Math.round((first + last) / 2), last])];
  const xTicks = xValues.map((value) => `<text class="edge-x-tick" x="${x(value)}" y="235" text-anchor="${value === first ? 'start' : value === last ? 'end' : 'middle'}">${e(formatSpanishNumber(value))}</text>`).join('');
  return `<figure class="edge-chart"><figcaption>Balance original y bandas simuladas</figcaption><div class="edge-legend"><span class="legend-original">Original</span><span class="legend-median">P50</span><span class="legend-inner">P25–P75</span><span class="legend-outer">P5–P95</span></div><svg viewBox="0 0 800 260" role="img" aria-label="Balance original y bandas percentiles por operación">${yTicks}<path class="edge-band-outer" d="${area('p5', 'p95')}"/><path class="edge-band-inner" d="${area('p25', 'p75')}"/><path class="edge-median" d="${line('p50')}"/><path class="edge-original" d="${line('original')}"/><line x1="105" y1="215" x2="780" y2="215"/><line x1="105" y1="40" x2="105" y2="215"/>${xTicks}<text x="442" y="255" text-anchor="middle">Operación #</text><text x="8" y="25">Balance</text></svg></figure>`;
}
export function renderMonteCarloReference(block) {
  if (!block?.available) return `<section class="edge-reference"><h4>Referencia Monte Carlo</h4>${note}${unavailable(block)}</section>`;
  const rows = (block.rows || []).map((row) => `<tr data-confidence="${e(row.confidence ?? 'original')}" class="${row.confidence === 95 ? 'edge-highlight' : row.confidence == null ? 'edge-original-row' : ''}"><th scope="row">${row.confidence == null ? 'Original' : `${e(row.confidence)} %`}</th>${mcFields.map((field) => cell(row[field], 'Métrica no definida para la evidencia o alguna simulación', field)).join('')}</tr>`).join('');
  return `<section class="edge-reference"><h4>Referencia Monte Carlo</h4><div class="edge-notes">${note}<p>Cómo leer esta tabla: cada nivel indica el valor que ese porcentaje de simulaciones iguala o supera; las columnas son distribuciones independientes.</p><p class="edge-scroll-cue">Desliza horizontalmente para ver todas las columnas →</p></div><div class="edge-scroll data-table-wrap edge-mc-scroll" role="region" tabindex="0" aria-label="Tabla de referencia Monte Carlo"><table class="data-table"><thead><tr><th>Confianza</th>${mcFields.map((key, i) => `<th class="num" title="${e(labels[key])}">${e(shortLabels[i])}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table></div><aside class="edge-methods"><h5>Métodos de simulación</h5><p>${(block.methods || []).map(e).join(' · ') || 'No disponible'} · Simulaciones: ${Number.isFinite(block.simulation_count) ? e(formatSpanishNumber(block.simulation_count)) : 'No disponible'}</p></aside>${bandChart(block.bands)}</section>`;
}

export async function mountEdgeReference(root, url, fetcher = fetch) {
  const panels = ['sensitivity', 'monte_carlo'].map((key) => root.querySelector(`#stage-panel-${key}`));
  const slots = panels.map((panel) => { if (!panel) return null; const slot = root.ownerDocument.createElement('div'); (panel.querySelector('.journey-entry > .panel') || panel.querySelector('.panel') || panel).append(slot); slot.textContent = 'Cargando referencias…'; return slot; });
  try {
    const response = await fetcher(url, { headers: { Accept: 'application/json' } });
    if (!response.ok) throw new Error('request failed');
    const payload = await response.json();
    if (slots[0]) slots[0].innerHTML = renderSensitivityReference(payload.sensitivity);
    if (slots[1]) slots[1].innerHTML = renderMonteCarloReference(payload.monte_carlo);
  } catch {
    slots.forEach((slot) => { if (slot) slot.textContent = 'No fue posible cargar los valores de referencia.'; });
  }
}
