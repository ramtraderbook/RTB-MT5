import { escapeHtml } from './presentation.mjs';
import { readLedgers } from './trade-ledger.mjs';
import { formatSpanishNumber } from './format.mjs';

const columns = [
  ['sequence', '#', 'number'], ['symbol', 'Símbolo', 'text'], ['direction', 'Tipo', 'text'],
  ['open_time', 'Apertura', 'time'], ['open_price', 'Precio apertura', 'number'], ['volume', 'Volumen', 'number'],
  ['close_time', 'Cierre', 'time'], ['close_price', 'Precio cierre', 'number'], ['cost', 'Comisión+swap', 'number'],
  ['net', 'Resultado neto', 'number'], ['balance_after', 'Balance', 'number'], ['sample', 'Muestra', 'text'],
  ['close_comment', 'Comentario de cierre', 'text'], ['duration_seconds', 'Duración', 'number'],
];
const shortHeadings = { open_price: 'P. apertura', close_price: 'P. cierre', cost: 'Com.+swap', net: 'Neto', close_comment: 'Coment.' };
const number = (value, digits = 2, grouped = false) => Number.isFinite(value) ? formatSpanishNumber(value, digits, grouped) : 'No disponible';
const signed = value => Number.isFinite(value) ? `${value > 0 ? '+' : ''}${number(value, 2, true)}` : 'No disponible';
const time = value => typeof value === 'string' ? value.replace(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2}:\d{2}).*$/, '$1.$2.$3 $4') : 'No disponible';
const duration = value => {
  if (!Number.isFinite(value) || value < 0) return 'No disponible';
  const minutes = Math.floor(value / 60), days = Math.floor(minutes / 1440), hours = Math.floor(minutes / 60) % 24;
  return `${days ? `${days}d ` : ''}${hours}h ${String(minutes % 60).padStart(2, '0')}m`;
};
const type = row => row.direction === 'long' ? 'Compra' : row.direction === 'short' ? 'Venta' : 'No disponible';
const valueFor = (row, key) => key === 'cost' ? (Number.isFinite(row.commission) && Number.isFinite(row.swap) ? row.commission + row.swap : null) : key === 'direction' ? type(row) : row[key];
const decimals = value => {
  if (!Number.isFinite(value)) return 0;
  for (let n = 0; n < 5; n++) if (Math.abs(value - Number(value.toFixed(n))) < 1e-9) return n;
  return 5;
};

export function mountTradesTable(container, payload) {
  const ledgers = readLedgers(payload), all = [], missing = [];
  const live = container.ownerDocument.createElement('p'); live.className = 'trades-table__count'; live.setAttribute('aria-live', 'polite');
  const body = container.ownerDocument.createElement('div'); container.replaceChildren(live, body);
  for (const [phase, sample] of [['is', 'IS'], ['oos', 'OOS']]) {
    const ledger = ledgers[phase];
    if (ledger?.status !== 'available' || !Array.isArray(ledger.trades)) missing.push(`${sample} no disponible: ${ledger?.reason || 'registro de operaciones no disponible'}`);
    else ledger.trades.forEach(trade => all.push({ ...trade, sequence: all.length + 1, sample, origin: all.length }));
  }
  const precision = new Map();
  all.forEach(row => precision.set(row.symbol, Math.max(precision.get(row.symbol) || 2, decimals(row.open_price), decimals(row.close_price))));
  let sample = 'all', direction = 'all', sortKey = null, ascending = true;
  const view = container.ownerDocument.defaultView;
  const updateOverflow = () => {
    const scroll = body.querySelector('.trades-table__scroll'), note = body.querySelector('.trades-table__overflow-note');
    if (scroll && note) note.hidden = !scroll.querySelector('tbody tr') || scroll.scrollWidth <= scroll.clientWidth;
  };
  const observer = view?.ResizeObserver ? new view.ResizeObserver(updateOverflow) : null;
  view?.addEventListener('resize', updateOverflow);
  const collator = new Intl.Collator('es');
  const display = (row, key) => {
    const value = valueFor(row, key);
    if (key === 'open_time' || key === 'close_time') return time(value);
    if (key === 'duration_seconds') return duration(value);
    if (key === 'net' || key === 'cost') return signed(value);
    if (key === 'balance_after') return number(value, 2, true);
    if (key === 'open_price' || key === 'close_price') return number(value, precision.get(row.symbol));
    if (key === 'volume') return number(value, Math.max(2, decimals(value)));
    if (typeof value === 'number') return number(value, key === 'sequence' ? 0 : 2);
    return value ?? 'No disponible';
  };
  function render() {
    const visible = all.filter(row => (sample === 'all' || row.sample === sample) && (direction === 'all' || row.direction === direction));
    visible.sort((a, b) => {
      if (!sortKey) return (a.sample === b.sample ? String(a.close_time).localeCompare(String(b.close_time)) : a.sample === 'IS' ? -1 : 1) || a.origin - b.origin;
      const column = columns.find(item => item[0] === sortKey), x = valueFor(a, sortKey), y = valueFor(b, sortKey);
      if (x == null || y == null) return x == null && y == null ? a.origin - b.origin : x == null ? 1 : -1;
      const result = column[2] === 'number' ? x - y : column[2] === 'time' ? String(x).localeCompare(String(y)) : collator.compare(String(x), String(y));
      return result * (ascending ? 1 : -1) || a.origin - b.origin;
    });
    const controls = (label, key, current, choices) => `<div class="trades-table__group" role="group" aria-label="${label}"><span>${label}</span><div class="seg">${choices.map(([value, name]) => `<button class="seg__btn" type="button" data-filter="${key}" data-value="${value}" aria-pressed="${current === value}">${name}</button>`).join('')}</div></div>`;
    const total = visible.reduce ( (sum, row) => sum + row.net, 0);
    const available = ['IS', 'OOS'].filter(name => ledgers[name.toLowerCase()]?.status === 'available' && Array.isArray(ledgers[name.toLowerCase()].trades));
    const unavailable = sample !== 'all' && !available.includes(sample) || !available.length;
    const valid = visible.every(row => Number.isFinite(row.net));
    const currencyFor = phase => { const run = payload?.[phase === 'IS' ? 'selected_model4_is' : 'final_oos']; return [run?.currency, run?.snapshot?.context?.currency, run?.receipt_context?.currency].find(item => item?.status === 'available' && typeof item.value === 'string' && item.value.trim())?.value.trim() || ''; };
    const currencies = (sample === 'all' ? available : [sample]).map(currencyFor);
    const compatible = currencies.length < 2 || currencies.every(item => item && item === currencies[0]);
    live.textContent = unavailable ? 'Muestra no disponible' : `${visible.length} operaciones · neto ${valid && compatible ? signed(total) : 'No disponible'}${sample === 'all' && available.length === 1 ? ` · solo ${available[0]} disponible` : ''}`;
    const netText = !unavailable && valid && compatible ? `${total > 0 ? '+' : ''}${formatSpanishNumber(total, 2, true)}${currencies[0] ? ` ${currencies[0]}` : ''}` : 'No disponible';
    const wins = !unavailable && valid && visible.length ? `${formatSpanishNumber(visible.filter(row => row.net > 0).length / visible.length * 100, 2)} %` : 'No disponible';
    const cell = (row, key) => {
      const value = escapeHtml(display(row, key));
      const cls = key === 'net' ? ` class="${row.net > 0 ? 'trades-table__positive' : row.net < 0 ? 'trades-table__negative' : ''}"` : '';
      if (key === 'direction') return `<td data-column="${key}"><span class="trades-table__type trades-table__type--${row.direction === 'long' ? 'long' : row.direction === 'short' ? 'short' : 'unknown'}">${value}</span></td>`;
      if (key === 'sample') return `<td data-column="${key}"><span class="breakdowns__pill${row.sample === 'OOS' ? ' breakdowns__pill--oos' : ''}">${value}</span></td>`;
      return `<td data-column="${key}"${cls}${key === 'close_comment' ? ` title="${value}"` : ''}>${key === 'close_comment' ? `<span class="trades-table__comment">${value}</span>` : value}${key === 'close_comment' && row.fifo_assumed ? ' <span aria-label="FIFO asumido">*</span>' : ''}</td>`;
    };
    body.innerHTML = `<section class="trades-table"><header class="trades-table__header"><h2>Operaciones</h2><div class="trades-table__summary"><div><span>Operaciones</span><strong>${unavailable ? 'No disponible' : visible.length}</strong></div><div><span>Neto</span><strong class="${!unavailable && valid && compatible ? total > 0 ? 'trades-table__positive' : total < 0 ? 'trades-table__negative' : '' : ''}">${escapeHtml(netText)}</strong></div><div><span>% ganadoras</span><strong>${wins}</strong></div></div></header><div class="trades-table__controls">${controls('Muestra', 'sample', sample, [['all', 'Todas'], ['IS', 'IS'], ['OOS', 'OOS']])}${controls('Dirección', 'direction', direction, [['all', 'Todas'], ['long', 'Largos'], ['short', 'Cortos']])}</div>${missing.map(message => `<p class="unavailable">${escapeHtml(message)}</p>`).join('')}${all.some(row => row.fifo_assumed) ? '<p class="trades-table__note">FIFO: las filas marcadas usan atribución FIFO asumida.</p>' : ''}<p class="trades-table__note trades-table__overflow-note" hidden>Desplace horizontalmente para ver todas las columnas.</p><div class="trades-table__scroll" role="region" aria-label="Listado de operaciones" tabindex="0"><table><thead><tr>${columns.map(([key, label, kind]) => `<th scope="col" data-column="${key}" data-kind="${kind}" aria-sort="${sortKey === key ? ascending ? 'ascending' : 'descending' : 'none'}"><button type="button" data-sort="${key}" aria-label="${label}" title="${label}"><span>${shortHeadings[key] || label}</span><span class="trades-table__sort" aria-hidden="true">${sortKey === key ? ascending ? '▲' : '▼' : '↕'}</span></button></th>`).join('')}</tr></thead><tbody>${visible.map(row => `<tr>${columns.map(([key]) => cell(row, key)).join('')}</tr>`).join('')}</tbody></table></div></section>`;
    observer?.disconnect();
    observer?.observe(body.querySelector('.trades-table__scroll'));
    updateOverflow();
  }
  const click = event => {
    const button = event.target.closest('button');
    if (!button || !container.contains(button)) return;
    if (button.dataset.sort) { const key = button.dataset.sort; ascending = sortKey === key ? !ascending : true; sortKey = key; render(); container.querySelector(`[data-sort="${key}"]`)?.focus(); }
    else if (button.dataset.filter) { const key = button.dataset.filter, value = button.dataset.value; if (key === 'sample') sample = value; else direction = value; render(); container.querySelector(`[data-filter="${key}"][data-value="${value}"]`)?.focus(); }
  };
  container.addEventListener('click', click); render();
  return { dispose() { observer?.disconnect(); view?.removeEventListener('resize', updateOverflow); container.removeEventListener('click', click); container.innerHTML = ''; } };
}
