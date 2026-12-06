import { escapeHtml as e } from './presentation.mjs';
import { formatSpanishNumber } from './format.mjs';

const labels = {
  net_profit: 'Beneficio neto', max_drawdown_percent: 'DD máximo (%)', profit_factor: 'Factor de beneficio',
  stagnation_trades: 'Estancamiento (operaciones)', stagnation_days: 'Estancamiento (días)',
  win_rate_percent: 'Aciertos (%)', return_to_drawdown: 'Ret/DD', sqn: 'SQN',
  average_trade: 'Resultado medio por operación', max_consecutive_losses: 'Pérdidas consecutivas máximas',
  payout_ratio: 'Ratio ganancia / pérdida', expectancy: 'Esperanza matemática', max_loss: 'Pérdida máxima',
  stability_r_squared: 'Estabilidad (R²)', trade_count: 'Número de operaciones',
};
const mcFields = ['net_profit', 'max_drawdown_percent', 'profit_factor', 'stagnation_trades', 'win_rate_percent', 'return_to_drawdown', 'sqn', 'average_trade', 'max_consecutive_losses', 'payout_ratio', 'expectancy', 'max_loss'];
const note = '<p>Valores de referencia descriptivos: no son un criterio ni un veredicto y no autorizan gasto OOS ni exportación.</p>';
const cell = (value, reason) => Number.isFinite(value)
  ? `<td>${e(formatSpanishNumber(value))}</td>`
  : `<td class="cell-null" title="${e(reason || 'La evidencia no proporciona este valor')}" >No disponible</td>`;
const unavailable = (block) => `<p class="unavailable">No disponible: ${e(block?.reason || 'evidencia no disponible')}</p>`;

export function renderSensitivityReference(block) {
  if (!block?.available) return `<section class="edge-reference"><h4>Referencia de sensibilidad</h4>${note}${unavailable(block)}</section>`;
  const rows = (block.rows || []).map((row) => `<tr><th scope="row">${e(labels[row.metric] || row.metric)}<small>Vecinos disponibles: ${e(row.available_neighbours)} · no disponibles: ${e(row.unavailable_neighbours)}</small></th>${cell(row.original, row.original_reason)}${cell(row.median, row.median_reason)}${cell(row.median_as_percent_of_original, row.percent_reason)}</tr>`).join('');
  return `<section class="edge-reference"><h4>Referencia de sensibilidad</h4>${note}<p>Punto base: ${e(block.baseline_point)} (sensitivity:0) · Vecinos: ${e(block.neighbour_count)}</p><div class="edge-scroll" role="region" tabindex="0" aria-label="Tabla de referencia de sensibilidad"><table class="data-table"><thead><tr><th>Métrica</th><th>Original</th><th>Mediana</th><th>Mediana como % del original</th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
}

function bandChart(bands) {
  if (!Array.isArray(bands) || !bands.length || !bands.every((p) => ['trade_index', 'original', 'p5', 'p25', 'p50', 'p75', 'p95'].every((k) => Number.isFinite(p[k])))) return '<p class="unavailable">Curvas de balance no disponibles.</p>';
  const values = bands.flatMap((p) => [p.original, p.p5, p.p25, p.p50, p.p75, p.p95]);
  const min = Math.min(...values), max = Math.max(...values), first = bands[0].trade_index, last = bands[bands.length - 1].trade_index;
  const x = (v) => 55 + (last === first ? 0 : (v - first) / (last - first) * 520);
  const y = (v) => 190 - (max === min ? 0.5 : (v - min) / (max - min)) * 150;
  const points = (key, seq = bands) => seq.map((p) => `${x(p.trade_index).toFixed(2)},${y(p[key]).toFixed(2)}`);
  const line = (key) => `M${points(key).join(' L')}`;
  const area = (low, high) => `M${[...points(high), ...points(low, [...bands].reverse())].join(' L')} Z`;
  return `<figure class="edge-chart"><figcaption>Balance original y bandas simuladas · P5–P95 · P25–P75 · P50</figcaption><svg viewBox="0 0 600 235" role="img" aria-label="Balance original y bandas percentiles por operación"><path class="edge-band-outer" d="${area('p5', 'p95')}"/><path class="edge-band-inner" d="${area('p25', 'p75')}"/><path class="edge-median" d="${line('p50')}"/><path class="edge-original" d="${line('original')}"/><line x1="55" y1="190" x2="575" y2="190"/><line x1="55" y1="40" x2="55" y2="190"/><text x="55" y="210">${e(formatSpanishNumber(first))}</text><text x="575" y="210" text-anchor="end">${e(formatSpanishNumber(last))}</text><text x="50" y="45" text-anchor="end">${e(formatSpanishNumber(max))}</text><text x="50" y="190" text-anchor="end">${e(formatSpanishNumber(min))}</text><text x="315" y="230" text-anchor="middle">Operación #</text><text x="8" y="25">Balance</text></svg><p>Original · P50 · bandas P25–P75 y P5–P95</p></figure>`;
}
export function renderMonteCarloReference(block) {
  if (!block?.available) return `<section class="edge-reference"><h4>Referencia Monte Carlo</h4>${note}${unavailable(block)}</section>`;
  const rows = (block.rows || []).map((row) => `<tr data-confidence="${e(row.confidence ?? 'original')}"${row.confidence === 95 ? ' class="edge-highlight"' : ''}><th scope="row">${row.confidence == null ? 'Original' : `${e(row.confidence)} %`}</th>${mcFields.map((field) => cell(row[field], 'Métrica no definida para la evidencia o alguna simulación')).join('')}</tr>`).join('');
  return `<section class="edge-reference"><h4>Referencia Monte Carlo</h4>${note}<p>Cada nivel representa el valor que ese porcentaje de simulaciones iguala o supera; las columnas son distribuciones independientes.</p><div class="edge-scroll" role="region" tabindex="0" aria-label="Tabla de referencia Monte Carlo"><table class="data-table"><thead><tr><th>Confianza</th>${mcFields.map((key) => `<th>${e(labels[key])}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table></div><aside class="edge-methods"><h5>Métodos de simulación</h5><p>${(block.methods || []).map(e).join(' · ') || 'No disponible'} · Simulaciones: ${Number.isFinite(block.simulation_count) ? e(formatSpanishNumber(block.simulation_count)) : 'No disponible'}</p></aside>${bandChart(block.bands)}</section>`;
}

export async function mountEdgeReference(root, url, fetcher = fetch) {
  const panels = ['sensitivity', 'monte_carlo'].map((key) => root.querySelector(`#stage-panel-${key}`));
  const slots = panels.map((panel) => { if (!panel) return null; const slot = root.ownerDocument.createElement('div'); panel.append(slot); slot.textContent = 'Cargando referencias…'; return slot; });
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
