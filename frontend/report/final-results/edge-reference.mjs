import { escapeHtml as e } from './presentation.mjs';
import { formatSpanishDate, formatSpanishNumber } from './format.mjs';

const labels = {
  net_profit: 'Beneficio neto · divisa del informe', max_drawdown_percent: 'DD máximo (%)', profit_factor: 'Factor de beneficio',
  stagnation_trades: 'Estancamiento (operaciones)', stagnation_days: 'Estancamiento (días)',
  win_rate_percent: 'Aciertos (%)', return_to_drawdown: 'Ret/DD', sqn: 'SQN',
  average_trade: 'Resultado medio por operación · divisa del informe', max_consecutive_losses: 'Pérdidas consecutivas máximas (operaciones)',
  payout_ratio: 'Ratio ganancia / pérdida', expectancy: 'Esperanza matemática · divisa del informe', max_loss: 'Pérdida máxima · divisa del informe',
  stability_r_squared: 'Estabilidad (R²)', trade_count: 'Número de operaciones',
};
const mcFields = ['net_profit', 'average_trade', 'max_drawdown_percent', 'stagnation_trades', 'max_consecutive_losses', 'max_loss', 'profit_factor', 'win_rate_percent', 'return_to_drawdown', 'sqn', 'payout_ratio'];
const shortLabels = ['Benef.', 'Media', 'DD máx.', 'Estanc.', 'Racha', 'Pérd. máx.', 'Factor', 'Acierto', 'Ret/DD', 'SQN', 'Payout'];
const mcUnits = ['divisa', 'divisa', '% inicial', 'oper.', 'oper.', 'divisa', 'ratio', '%', 'ratio', 'ratio', 'ratio'];
const keyLevels = new Set([null, 50, 80, 90, 95, 99, 100]);
const integers = new Set(['stagnation_trades', 'stagnation_days', 'max_consecutive_losses', 'trade_count']);
const percentages = new Set(['max_drawdown_percent', 'win_rate_percent', 'percent']);
const signed = new Set(['net_profit', 'average_trade', 'expectancy', 'max_loss']);
const note = '<p>Valores de referencia descriptivos: no son un criterio ni un veredicto y no autorizan gasto OOS ni exportación.</p>';
const number = (value, field, median = false) => new Intl.NumberFormat('es-ES', { minimumFractionDigits: integers.has(field) ? (median && field !== 'stagnation_days' && !Number.isInteger(value) ? 1 : 0) : 2, maximumFractionDigits: integers.has(field) ? (median && field !== 'stagnation_days' ? 1 : 0) : 2, useGrouping: 'always' }).format(value) + (percentages.has(field) ? ' %' : '');
const cell = (value, reason, field, median = false) => Number.isFinite(value)
  ? `<td class="num${signed.has(field) && value !== 0 ? (value > 0 ? ' sign-positive' : ' sign-negative') : ''}">${e(number(value, field, median))}</td>`
  : `<td class="num cell-null" title="${e(reason || 'La evidencia no proporciona este valor')}">—</td>`;
const unavailable = (block) => `<p class="unavailable">No disponible: ${e(block?.reason || 'evidencia no disponible')}</p>`;
const capitalNumber = (value) => new Intl.NumberFormat('es-ES', { maximumFractionDigits: 2, useGrouping: 'always' }).format(value);
const counts = (row) => `Vecinos disponibles: ${e(row.available_neighbours)} · no disponibles: ${e(row.unavailable_neighbours)}`;
const provenanceLine = (provenance, monteCarlo) => {
  const p = provenance || {};
  const parts = [];
  if (p.stage) parts.push(`${monteCarlo ? 'simulaciones sobre ' : ''}${p.stage === 'sensitivity:0' ? 'Sensibilidad · punto base' : p.stage}`);
  if (Number.isFinite(p.model)) parts.push(`Modelo ${formatSpanishNumber(p.model)}`);
  if (p.from_utc && p.to_utc) parts.push(`${formatSpanishDate(p.from_utc)} → ${formatSpanishDate(p.to_utc)}`);
  else if (p.from_utc) parts.push(`Desde ${formatSpanishDate(p.from_utc)}`);
  else if (p.to_utc) parts.push(`Hasta ${formatSpanishDate(p.to_utc)}`);
  if (Number.isFinite(p.trade_count)) parts.push(`${formatSpanishNumber(p.trade_count, 0, true)} operaciones`);
  if (Number.isFinite(p.deal_count)) parts.push(`${formatSpanishNumber(p.deal_count, 0, true)} deals`);
  if (Number.isFinite(p.grid_points)) parts.push(`${formatSpanishNumber(p.grid_points, 0, true)} puntos de la cuadrícula`);
  if (p.backtest_id != null && !p.stage) parts.push(`Backtest ${p.backtest_id}`);
  return `<p class="edge-provenance">${e(parts.length ? `Fuente: ${parts.join(' · ')}` : 'Fuente no registrada en la evidencia')}</p>`;
};

const sensitivityMetrics = {
  net_profit: ['Rentabilidad', 'Beneficio neto', 'divisa del informe', 1],
  return_to_drawdown: ['Rentabilidad', 'Ret/DD', 'ratio', 1],
  average_trade: ['Rentabilidad', 'Resultado medio por operación', 'divisa del informe', 1],
  payout_ratio: ['Rentabilidad', 'Ratio ganancia / pérdida', 'ratio', 1],
  profit_factor: ['Rentabilidad', 'Factor de beneficio', 'ratio', 1],
  expectancy: ['Rentabilidad', 'Esperanza matemática', 'divisa del informe', 1],
  max_drawdown_percent: ['Riesgo', 'DD máximo', '%', -1],
  stagnation_trades: ['Riesgo', 'Estancamiento (operaciones)', 'operaciones', -1],
  stagnation_days: ['Riesgo', 'Estancamiento (días)', 'días', -1],
  max_consecutive_losses: ['Riesgo', 'Pérdidas consecutivas máximas', 'operaciones', -1],
  max_loss: ['Riesgo', 'Pérdida máxima', 'divisa del informe', 1],
  sqn: ['Consistencia', 'SQN', 'ratio', 1],
  stability_r_squared: ['Consistencia', 'Estabilidad (R²)', 'ratio', 1],
  win_rate_percent: ['Consistencia', 'Aciertos', '%', 1],
  trade_count: ['Consistencia', 'Número de operaciones', 'recuento', 0],
};

export function renderSensitivityReference(block, headingLevel = 4) {
  if (!block?.available) return `<section class="edge-reference"><h${headingLevel === 3 ? 3 : 4} class="edge-reference-heading">Referencia de sensibilidad</h${headingLevel === 3 ? 3 : 4}>${provenanceLine(block?.provenance, false)}${note}${unavailable(block)}</section>`;
  const data = block.rows || [];
  const shared = data.length && data.every((row) => row.available_neighbours === data[0].available_neighbours && row.unavailable_neighbours === data[0].unavailable_neighbours);
  const groups = ['Rentabilidad', 'Riesgo', 'Consistencia'];
  const rows = groups.map((group) => {
    const members = data.filter((row) => (sensitivityMetrics[row.metric]?.[0] || 'Consistencia') === group);
    if (!members.length) return '';
    return `<tr class="edge-group"><th colspan="4" scope="rowgroup">${group}</th></tr>` + members.map((row) => {
      const [, label, unit, metricDirection] = sensitivityMetrics[row.metric] || ['Consistencia', labels[row.metric] || row.metric, 'unidad no declarada', 0];
      const value = row.median_as_percent_of_original;
      const direction = (value > 100 ? 1 : value < 100 ? -1 : 0) * (row.original < 0 ? -1 : 1) * metricDirection;
      const quality = direction > 0 ? 'edge-good' : direction < 0 ? 'edge-bad' : 'edge-neutral';
      const reading = direction > 0 ? '✓ Favorable' : direction < 0 ? '! Adverso' : '— Neutral';
      const glyph = Number.isFinite(value) && value >= 0 ? `<span class="edge-glyph" aria-hidden="true"><i data-edge-width="${Math.min(value / 2, 100)}"></i></span>` : '';
      const percent = Number.isFinite(value) ? `<td class="num"><span class="edge-delta ${quality}">${e(number(value, 'percent'))} · ${reading}</span>${glyph}</td>` : cell(value, row.percent_reason, 'percent');
      return `<tr><th scope="row">${e(label)}<small>${e(unit)}</small>${shared ? '' : `<small class="edge-counts">${counts(row)}</small>`}</th>${cell(row.original, row.original_reason, row.metric)}${cell(row.median, row.median_reason, row.metric, true)}${percent}</tr>`;
    }).join('');
  }).join('');
  return `<section class="edge-reference"><h${headingLevel === 3 ? 3 : 4} class="edge-reference-heading">Referencia de sensibilidad</h${headingLevel === 3 ? 3 : 4}>${provenanceLine(block.provenance, false)}<p class="edge-subtitle">Punto original y mediana de ${e(block.neighbour_count)} vecinos</p><p class="edge-note">Comparación descriptiva de parámetros vecinos.</p><details class="edge-read"><summary>ⓘ Cómo leer</summary><p>La mediana se expresa como porcentaje del original; 100 % equivale al original. ✓ Favorable y ! Adverso dependen de la dirección de cada métrica: menor DD y estancamiento son favorables; el número de operaciones es — Neutral. La barra tiene escala de 0 a 200 %, con marca en 100 %; se limita en los extremos y no se muestra para porcentajes negativos. Son comparaciones descriptivas, no un criterio ni un veredicto; no autorizan gasto OOS ni exportación.${shared ? ` ${counts(data[0])}` : ''}</p></details><div class="edge-sensitivity-scroll" role="region" tabindex="0" aria-label="Referencia de sensibilidad"><table class="data-table edge-sensitivity-table"><colgroup><col><col><col><col></colgroup><thead><tr><th scope="col">Métrica</th><th scope="col" class="num">Original</th><th scope="col" class="num">Mediana</th><th scope="col" class="num" title="Mediana como % del original">% del original · lectura</th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
}

function bandChart(bands, capital, width = 900) {
  if (!Array.isArray(bands) || !bands.length || !bands.every((p) => ['trade_index', 'original', 'p5', 'p25', 'p50', 'p75', 'p95'].every((k) => Number.isFinite(p[k])))) return '<p class="unavailable">Curvas de balance no disponibles.</p>';
  const values = bands.flatMap((p) => [p.original, p.p5, p.p25, p.p50, p.p75, p.p95]);
  if (Number.isFinite(capital)) values.push(capital);
  const rawMin = Math.min(...values), rawMax = Math.max(...values);
  const rough = Math.max((rawMax - rawMin) / 4, 1);
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const step = magnitude * ([1, 2, 5, 10].find((factor) => factor * magnitude >= rough) || 10);
  const min = Math.floor(rawMin / step) * step, max = Math.max(min + step, Math.ceil(rawMax / step) * step);
  const first = bands[0].trade_index, last = bands[bands.length - 1].trade_index;
  const end = bands[bands.length - 1];
  const left = Math.max(number(min, 'trade_count').length, number(max, 'trade_count').length) * 7 + 7;
  const compact = width < 850;
  const endText = ['p95', 'p75', 'p50', 'original', 'p25', 'p5'].map((key) => ({ key, text: `${key === 'original' ? 'Original' : key.toUpperCase()} ${number(end[key], 'money')}` }));
  if (Number.isFinite(capital)) endText.push({ key: 'capital', text: `Capital inicial ${capitalNumber(capital)}` });
  const right = compact ? 10 : Math.max(...endText.map(({ key, text }) => text.length * (key === 'original' ? 7 : key === 'capital' ? 5.5 : 6))) + 10;
  const plotEnd = Math.max(left + 30, width - right);
  const x = (v) => left + (last === first ? 0 : (v - first) / (last - first) * (plotEnd - left));
  const y = (v) => 410 - (v - min) / (max - min) * 370;
  const points = (key, seq = bands) => seq.map((p) => `${x(p.trade_index).toFixed(2)},${y(p[key]).toFixed(2)}`);
  const line = (key) => `M${points(key).join(' L')}`;
  const area = (low, high) => `M${[...points(high), ...points(low, [...bands].reverse())].join(' L')} Z`;
  const yTicks = Array.from({ length: Math.round((max - min) / step) + 1 }, (_, i) => max - step * i).map((value) => `<line class="edge-gridline" x1="${left}" y1="${y(value)}" x2="${plotEnd}" y2="${y(value)}"/><text class="edge-y-tick" x="${left - 7}" y="${y(value)}" text-anchor="end" dominant-baseline="middle">${e(number(value, 'trade_count'))}</text>`).join('');
  const xValues = [...new Set([first, Math.round((first + last) / 2), last])];
  const xTicks = xValues.map((value) => `<text class="edge-x-tick" x="${x(value)}" y="430" text-anchor="${value === first ? 'start' : value === last ? 'end' : 'middle'}">${e(formatSpanishNumber(value))}</text>`).join('');
  const endpoints = ['p95', 'p75', 'p50', 'original', 'p25', 'p5'].map((key) => ({ key, value: end[key], pos: y(end[key]) })).sort((a, b) => a.pos - b.pos);
  endpoints.forEach((point, i) => { point.pos = Math.max(point.pos, i ? endpoints[i - 1].pos + 18 : 20); });
  if (endpoints.at(-1).pos > 420) { const shift = endpoints.at(-1).pos - 420; endpoints.forEach((point) => { point.pos -= shift; }); }
  if (Number.isFinite(capital)) {
    const capitalY = y(capital);
    const belowCapacity = Math.max(0, Math.floor((420 - capitalY - 4) / 18));
    const aboveCapacity = Math.max(0, Math.floor((capitalY - 24) / 18));
    const naturalAbove = endpoints.filter((p) => p.pos < capitalY).length;
    const split = Math.max(endpoints.length - belowCapacity, Math.min(aboveCapacity, naturalAbove));
    const above = endpoints.slice(0, split), below = endpoints.slice(split);
    for (let i = above.length - 1, limit = capitalY - 22; i >= 0; i--) { above[i].pos = Math.min(above[i].pos, limit); limit = above[i].pos - 18; }
    for (let i = 0, limit = capitalY + 22; i < below.length; i++) { below[i].pos = Math.max(below[i].pos, limit); limit = below[i].pos + 18; }
  }
  const endLabels = compact ? '' : endpoints.map((p) => `<text class="edge-end-label${p.key === 'original' ? ' edge-end-original' : ''}" x="${plotEnd + 8}" y="${p.pos}">${e(p.key === 'original' ? 'Original' : p.key.toUpperCase())} ${e(number(p.value, 'money'))}</text>`).join('');
  const capitalLine = Number.isFinite(capital) ? `<line class="edge-capital" x1="${left}" x2="${plotEnd}" y1="${y(capital)}" y2="${y(capital)}"/>${compact ? '' : `<text class="edge-capital-label" x="${plotEnd + 8}" y="${y(capital)}" dominant-baseline="middle">Capital inicial ${e(capitalNumber(capital))}</text>`}` : '';
  const legendValues = compact ? `<span class="edge-final-values">${endText.map(({ text }) => e(text)).join(' · ')}</span>` : '';
  return `<figure class="edge-chart" data-plot-left="${left}" data-plot-right="${width - plotEnd}"><figcaption>Balance original y bandas simuladas</figcaption><div class="edge-legend"><span class="legend-original">Original</span><span class="legend-median">P50</span><span class="legend-inner">P25–P75</span><span class="legend-outer">P5–P95</span>${legendValues}</div><svg viewBox="0 0 ${width} 455" role="img" aria-label="Balance original y bandas percentiles por operación">${yTicks}${capitalLine}<path class="edge-band-outer" d="${area('p5', 'p95')}"/><path class="edge-band-inner" d="${area('p25', 'p75')}"/>${['p5', 'p95', 'p25', 'p75'].map((key) => `<path class="edge-band-edge ${key === 'p5' || key === 'p95' ? 'edge-band-edge-outer' : 'edge-band-edge-inner'}" d="${line(key)}"/>`).join('')}<path class="edge-median" d="${line('p50')}"/><path class="edge-original" d="${line('original')}"/>${endLabels}${xTicks}<text class="edge-axis-unit" x="0" y="20">Balance · divisa del informe</text><text x="${(left + plotEnd) / 2}" y="450" text-anchor="middle">Operación #</text></svg><label class="edge-slider">Operación <input type="range" min="0" max="${bands.length - 1}" value="${bands.length - 1}" data-edge-operation></label><p class="edge-readout" data-edge-readout aria-live="polite"></p></figure>`;
}
export function renderMonteCarloReference(block, headingLevel = 4) {
  if (!block?.available) return `<section class="edge-reference"><h${headingLevel === 3 ? 3 : 4} class="edge-reference-heading">Referencia Monte Carlo</h${headingLevel === 3 ? 3 : 4}>${provenanceLine(block?.provenance, true)}${note}${unavailable(block)}</section>`;
  const rows = (block.rows || []).map((row) => `<tr data-confidence="${e(row.confidence ?? 'original')}"${keyLevels.has(row.confidence) ? '' : ' hidden'} class="${row.confidence === 95 ? 'edge-highlight' : row.confidence == null ? 'edge-original-row' : ''}"><th scope="row">${row.confidence == null ? 'Original' : row.confidence === 100 ? 'Peor' : `${e(row.confidence)} %`}</th>${mcFields.map((field) => cell(row[field], field === 'max_drawdown_percent' ? block.max_drawdown_percent_reason : 'Métrica no definida para la evidencia o alguna simulación', field)).join('')}</tr>`).join('');
  const methods = { cost: 'costes', reorder: 'reordenación', bootstrap: 'remuestreo', dropout: 'exclusión', shuffle: 'reordenación' };
  const methodText = (block.methods || []).map((method) => methods[method] || method).join(', ') || 'métodos no disponibles';
  const capitalText = Number.isFinite(block.initial_capital) ? capitalNumber(block.initial_capital) : 'no disponible';
  return `<section class="edge-reference"><h${headingLevel === 3 ? 3 : 4} class="edge-reference-heading">Referencia Monte Carlo</h${headingLevel === 3 ? 3 : 4}>${provenanceLine(block.provenance, true)}<div class="edge-scroll-frame" data-overflow="false"><div class="edge-scroll data-table-wrap edge-mc-scroll" role="region" tabindex="0" aria-label="Tabla de referencia Monte Carlo"><table class="data-table"><thead><tr class="edge-groups"><th rowspan="3" scope="col">Nivel</th><th colspan="2" scope="colgroup">Resultado</th><th colspan="4" scope="colgroup">Riesgo</th><th colspan="5" scope="colgroup">Calidad</th></tr><tr>${mcFields.map((key, i) => `<th scope="col" class="num" title="${e(labels[key])}">${e(shortLabels[i])}</th>`).join('')}</tr><tr class="edge-units">${mcUnits.map((unit) => `<th class="num">${e(unit)}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table></div><span class="edge-scroll-cue" aria-hidden="true">Desliza →</span></div><button type="button" data-edge-levels aria-expanded="false">Ver todos los niveles</button><p class="edge-note">DD sobre capital inicial de ${e(capitalText)} · ${Number.isFinite(block.simulation_count) ? e(number(block.simulation_count, 'trade_count')) : '—'} simulaciones: ${e(methodText)} · estancamiento en operaciones</p>${bandChart(block.bands, block.initial_capital)}</section>`;
}

const referenceCaches = new WeakMap();
export async function mountEdgeReference(root, url, fetcher = fetch) {
  if (!referenceCaches.has(fetcher)) referenceCaches.set(fetcher, new Map());
  const referenceCache = referenceCaches.get(fetcher);
  const panels = ['sensitivity', 'monte_carlo'].map((key) => root.querySelector(`#stage-panel-${key}`));
  const slots = panels.map((panel, i) => { const result = []; if (panel) { const slot = root.ownerDocument.createElement('div'); (panel.querySelector('.journey-entry > .panel') || panel.querySelector('.panel') || panel).append(slot); result.push(slot); } const summary = root.querySelector(`[data-edge-summary="${i ? 'monte_carlo' : 'sensitivity'}"]`); if (summary) result.push(summary); result.forEach((slot) => { slot.textContent = 'Cargando referencias…'; }); return result; });
  try {
    if (!referenceCache.has(url)) {
      const request = fetcher(url, { headers: { Accept: 'application/json' } }).then((response) => { if (!response.ok) throw new Error('request failed'); return response.json(); });
      referenceCache.set(url, request);
      request.catch(() => { if (referenceCache.get(url) === request) referenceCache.delete(url); });
    }
    const payload = await referenceCache.get(url);
    slots[0].forEach((slot) => {
      slot.innerHTML = renderSensitivityReference(payload.sensitivity, slot.hasAttribute('data-edge-summary') ? 3 : 4);
      slot.querySelectorAll('[data-edge-width]').forEach((bar) => { bar.style.width = `${bar.dataset.edgeWidth}%`; });
    });
    slots[1].forEach((slot) => {
      slot.innerHTML = renderMonteCarloReference(payload.monte_carlo, slot.hasAttribute('data-edge-summary') ? 3 : 4);
      if (payload.monte_carlo?.available) {
        const oldDistribution = panels[1]?.querySelector('.mc-distribution');
        if (oldDistribution) oldDistribution.hidden = true;
        const scroller = slot.querySelector('.edge-mc-scroll');
        const updateOverflow = () => { scroller.parentElement.dataset.overflow = String(scroller.scrollWidth > scroller.clientWidth); };
        scroller.addEventListener('scroll', updateOverflow);
        updateOverflow();
        if (typeof ResizeObserver !== 'undefined') {
          const overflowObserver = new ResizeObserver(() => {
            if (!scroller.isConnected && root.isConnected) { overflowObserver.disconnect(); return; }
            updateOverflow();
          });
          overflowObserver.observe(scroller);
        }
        const chart = slot.querySelector('.edge-chart');
        if (chart && typeof ResizeObserver !== 'undefined') {
          const observer = new ResizeObserver((entries) => {
            const width = Math.round(entries[0].contentRect.width);
            if (!width || !chart.isConnected && root.isConnected) { if (!chart.isConnected && root.isConnected) observer.disconnect(); return; }
            const replacement = root.ownerDocument.createElement('div');
            replacement.innerHTML = bandChart(payload.monte_carlo.bands, payload.monte_carlo.initial_capital, Math.max(300, width));
            const next = replacement.querySelector('.edge-chart');
            chart.style.setProperty('--edge-plot-left', `${next.dataset.plotLeft}px`);
            chart.style.setProperty('--edge-plot-right', `${next.dataset.plotRight}px`);
            chart.querySelector('svg').replaceWith(next.querySelector('svg'));
            chart.querySelector('.edge-legend').replaceWith(next.querySelector('.edge-legend'));
          });
          observer.observe(chart);
        }
        const slider = slot.querySelector('[data-edge-operation]');
        const readout = slot.querySelector('[data-edge-readout]');
        if (slider && readout) {
          const update = () => { const p = payload.monte_carlo.bands[Number(slider.value)]; readout.textContent = `Operación ${formatSpanishNumber(p.trade_index)} · Original ${number(p.original, 'money')} · P5 ${number(p.p5, 'money')} · P25 ${number(p.p25, 'money')} · P50 ${number(p.p50, 'money')} · P75 ${number(p.p75, 'money')} · P95 ${number(p.p95, 'money')}`; };
          slider.addEventListener('input', update); update();
        }
        const toggle = slot.querySelector('[data-edge-levels]');
        toggle?.addEventListener('click', () => {
          const expanded = toggle.getAttribute('aria-expanded') !== 'true';
          toggle.setAttribute('aria-expanded', String(expanded));
          toggle.textContent = expanded ? 'Ver niveles principales' : 'Ver todos los niveles';
          slot.querySelectorAll('tr[data-confidence]').forEach((row) => {
            const level = row.dataset.confidence === 'original' ? null : Number(row.dataset.confidence);
            row.hidden = !expanded && !keyLevels.has(level);
          });
        });
      }
    });
  } catch {
    slots.flat().forEach((slot) => { slot.textContent = 'No fue posible cargar los valores de referencia.'; });
  }
}
