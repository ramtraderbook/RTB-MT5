import { buildBreakdowns } from './trade-breakdowns.mjs';
import { formatSpanishNumber } from './format.mjs';

function niceTicks(low, high, count = 4) {
  const span = high - low || 1;
  const raw = span / count, power = 10 ** Math.floor(Math.log10(raw));
  const fraction = raw / power;
  const step = (fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 2.5 ? 2.5 : fraction <= 5 ? 5 : 10) * power;
  const start = Math.floor(low / step), end = Math.ceil(high / step);
  return Array.from({ length: end - start + 1 }, (_, i) => (start + i) * step);
}

export function mountBreakdowns(container, payload) {
  const doc = container.ownerDocument;
  const node = (tag, text, className) => { const el = doc.createElement(tag); if (text != null) el.textContent = text; if (className) el.className = className; return el; };
  const svgNode = (tag, attrs = {}) => { const el = doc.createElementNS('http://www.w3.org/2000/svg', tag); for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, String(value)); return el; };
  const root = node('section', null, 'breakdowns');
  const header = node('header', null, 'breakdowns__header');
  const controls = node('div', null, 'seg breakdowns__selector'); controls.setAttribute('role', 'group'); controls.setAttribute('aria-label', 'Muestra');
  header.append(node('h2', 'Análisis de resultados'), controls);
  const caption = node('p', 'Desglose descriptivo, no es una validación. PF neto: Factor de beneficio (neto) tras comisión y swap. Hora del tester/bróker; años por cierre y períodos por apertura.', 'breakdowns__caption');
  const content = node('div'); root.append(header, caption, content); container.append(root);
  let selected = 'complete'; const listeners = [];
  const resizeObserver = doc.defaultView?.ResizeObserver && new doc.defaultView.ResizeObserver(entries => {
    for (const entry of entries) entry.target._resizeBreakdown(entry.contentRect.width);
  });
  const fmt = value => value === Infinity ? 'Sin pérdidas' : value == null ? 'No disponible' : formatSpanishNumber(value, 2, true);
  const currencyFor = phase => {
    const run = payload?.[phase === 'is' ? 'selected_model4_is' : 'final_oos'];
    for (const currency of [run?.currency, run?.snapshot?.context?.currency, run?.receipt_context?.currency]) {
      if (currency?.status === 'available' && typeof currency.value === 'string' && currency.value.trim()) return currency.value.trim();
    }
    return '';
  };
  const money = value => {
    const currencies = selected === 'complete' ? [currencyFor('is'), currencyFor('oos')] : [currencyFor(selected)];
    const currency = currencies.every(item => item && item === currencies[0]) ? currencies[0] : '';
    return `${value > 0 ? '+' : ''}${fmt(value)}${currency ? ` ${currency}` : ''}`;
  };
  for (const [label, value] of [['Completa', 'complete'], ['IS', 'is'], ['OOS', 'oos']]) {
    const button = node('button', label, 'seg__btn'); button.type = 'button'; button.dataset.sample = value;
    const handler = () => { selected = value; render(); }; button.addEventListener('click', handler); listeners.push(() => button.removeEventListener('click', handler)); controls.append(button);
  }
  function table(title, headings, rows, netIndex, sampleIndex = -1) {
    const section = node('section', null, 'breakdowns__table'); section.append(node('h3', title));
    const wrap = node('div', null, 'breakdowns__scroll'); wrap.tabIndex = 0; wrap.setAttribute('role', 'region'); wrap.setAttribute('aria-label', title);
    const table = node('table'); const head = node('thead'), tr = node('tr');
    const shortHeaders = { 'Factor de beneficio (neto)': 'PF neto', 'Operaciones': 'Ops.', '% ganadoras': '% gan.' };
    headings.forEach(label => { const th = node('th', shortHeaders[label] || label); th.scope = 'col'; if (shortHeaders[label]) { th.title = label; th.setAttribute('aria-label', label); } tr.append(th); });
    head.append(tr); table.append(head); const body = node('tbody');
    const max = Math.max(0, ...rows.map(row => Math.abs(row[netIndex])));
    const diverging = rows.some(row => row[netIndex] < 0);
    for (const row of rows) {
      const line = node('tr'); row.forEach((value, i) => {
        const cell = node(i ? 'td' : 'th'); if (!i) cell.scope = 'row';
        if (i === netIndex) {
          const mini = svgNode('svg', { viewBox: '0 0 56 10', class: 'breakdowns__mini-track', 'aria-hidden': 'true' });
          mini.append(svgNode('rect', { x: 0, y: 1, width: 56, height: 8, rx: 2, class: 'breakdowns__mini-bg' }));
          if (diverging) mini.append(svgNode('line', { x1: 28, x2: 28, y1: 0, y2: 10, class: 'breakdowns__zero' }));
          const width = max ? Math.abs(value) / max * (diverging ? 27 : 55) : 0;
          mini.append(svgNode('rect', { x: diverging ? (value < 0 ? 28 - width : 28) : 0, y: 2, width, height: 6, class: value < 0 ? 'breakdowns__negative' : 'breakdowns__positive' }));
          cell.append(node('strong', money(value), value > 0 ? 'sign-positive' : value < 0 ? 'sign-negative' : ''), mini); cell.className = 'breakdowns__net';
        } else if (i === sampleIndex) {
          for (const sample of String(value).split('/')) cell.append(node('span', sample, `breakdowns__pill${sample === 'OOS' ? ' breakdowns__pill--oos' : ''}`));
        } else cell.textContent = String(value);
        line.append(cell);
      }); body.append(line);
    }
    table.append(body); wrap.append(table); section.append(wrap); return section;
  }
  function chart(title, rows, fullWidth = false) {
    const section = node('section', null, `breakdowns__chart${fullWidth ? ' breakdowns__chart--wide' : ''}`); section.append(node('h3', title));
    const width = 600, left = 10, right = 10, top = 12, bottom = 119, step = (width - left - right) / rows.length;
    const low = Math.min(0, ...rows.map(row => row.net)), high = Math.max(0, ...rows.map(row => row.net));
    const ticks = niceTicks(low, high), min = ticks[0], max = ticks.at(-1);
    const y = value => top + ((max || (min === 0 ? 1 : 0)) - value) / (max - min || 1) * (bottom - top), zero = y(0);
    const svg = svgNode('svg', { viewBox: `0 0 ${width} 140`, class: 'breakdowns__plot', preserveAspectRatio: 'none' });
    const labels = node('div', null, 'breakdowns__labels'); labels.setAttribute('aria-hidden', 'true');
    for (const tick of ticks) svg.append(svgNode('line', { x1: left, x2: width - right, y1: y(tick), y2: y(tick), class: tick === 0 ? 'breakdowns__zero' : 'breakdowns__gridline' }));
    rows.forEach((row, i) => {
      const x = left + i * step + step * 0.18, valueY = y(row.net);
      const bar = svgNode('g', { class: 'breakdowns__bar', role: 'group', tabindex: '0', 'aria-label': `${row.label}: ${money(row.net)}, ${row.count} operaciones` });
      const tip = svgNode('title'); tip.textContent = `${row.label}: ${money(row.net)} · ${row.count} operaciones`; bar.append(tip);
      bar.append(svgNode('rect', { x, y: Math.min(zero, valueY), width: step * 0.64, height: Math.max(1, Math.abs(zero - valueY)), class: row.net < 0 ? 'breakdowns__negative' : 'breakdowns__positive' }));
      const value = svgNode('text', { x: x + step * 0.32, y: row.net < 0 ? Math.min(129, valueY + 10) : Math.max(9, valueY - 3), 'text-anchor': 'middle', class: `breakdowns__value${rows.length === 24 ? ' breakdowns__value--hover' : ''}` });
      value.textContent = `${row.net > 0 ? '+' : ''}${formatSpanishNumber(Math.round(row.net), 0, true)}`; bar.append(value); svg.append(bar);
      const label = node('span'); label.append(node('span', rows.length === 24 ? row.label.slice(0, 2) : row.label), node('small', row.count)); labels.append(label);
    });
    const accessible = node('table', null, 'breakdowns__bucket-values'); const caption = node('caption', title); accessible.append(caption);
    const head = node('thead'), headRow = node('tr'); for (const label of ['Período', 'Neto', 'Operaciones']) { const th = node('th', label); th.scope = 'col'; headRow.append(th); } head.append(headRow); accessible.append(head);
    const body = node('tbody'); for (const row of rows) { const tr = node('tr'); const th = node('th', row.label); th.scope = 'row'; tr.append(th, node('td', money(row.net)), node('td', row.count)); body.append(tr); } accessible.append(body);
    const plotArea = node('div', null, 'breakdowns__plot-area');
    const axis = svgNode('svg', { viewBox: '0 0 66 140', class: 'breakdowns__axis', 'aria-hidden': 'true' });
    for (const tick of [...ticks].reverse()) {
      const label = svgNode('text', { x: 64, y: y(tick), 'text-anchor': 'end', 'dominant-baseline': 'middle' });
      label.textContent = formatSpanishNumber(tick, Number.isInteger(tick) ? 0 : 2, true); axis.append(label);
    }
    const plot = node('div', null, 'breakdowns__plot-content'); plot.append(svg, labels); plotArea.append(axis, plot);
    plot._resizeBreakdown = measured => {
      if (!measured) return;
      const step = (measured - left - right) / rows.length;
      svg.setAttribute('viewBox', `0 0 ${measured} 140`);
      svg.querySelectorAll(':scope > line').forEach(line => line.setAttribute('x2', measured - right));
      const maxLabelWidth = Math.max(...rows.map(row => Math.max((rows.length === 24 ? row.label.slice(0, 2) : row.label).length, String(row.count).length) * 7));
      let interval = Math.max(rows.length === 24 ? 2 : 1, Math.ceil((maxLabelWidth + 4) / step));
      if (rows.length === 24 && interval > 2) interval = interval <= 3 ? 3 : Math.ceil(interval / 6) * 6;
      labels.querySelectorAll(':scope > span').forEach((item, i) => item.classList.toggle('breakdowns__label--hidden', i % interval !== 0));
      let lastRight = -Infinity;
      svg.querySelectorAll('.breakdowns__bar').forEach((bar, i) => {
        const x = left + i * step + step * 0.18;
        const rect = bar.querySelector('rect'); rect.setAttribute('x', x); rect.setAttribute('width', step * 0.64);
        const value = bar.querySelector('text'), center = x + step * 0.32;
        value.setAttribute('x', center);
        const measuredWidth = value.getComputedTextLength?.() || 0;
        const textWidth = Math.max(measuredWidth, value.textContent.length * 6.6);
        const show = center - textWidth / 2 >= lastRight + 2;
        value.setAttribute('visibility', show ? 'visible' : 'hidden');
        if (show) lastRight = center + textWidth / 2;
      });
    };
    resizeObserver?.observe(plot);
    section.append(plotArea, accessible); return section;
  }
  function render() {
    controls.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.sample === selected)));
    resizeObserver?.disconnect();
    content.replaceChildren();
    const isCurrency = currencyFor('is'), oosCurrency = currencyFor('oos');
    if (selected === 'complete' && isCurrency && oosCurrency && isCurrency !== oosCurrency) { content.append(node('p', 'IS y OOS tienen monedas diferentes; seleccione una muestra para ver su desglose.', 'unavailable')); return; }
    const result = buildBreakdowns(payload, selected);
    if (!result.available) { content.append(node('p', `No disponible: ${result.reason}`, 'unavailable')); return; }
    if (result.fifoAssumed) content.append(node('p', 'La atribución de algunas operaciones supone FIFO.', 'breakdowns__caption'));
    if (result.sharedServerClock) content.append(node('p', 'IS y OOS combinados sobre reloj del servidor del bróker; desfase UTC desconocido.', 'breakdowns__caption'));
    if (!result.years.length) { content.append(node('p', 'Sin operaciones en la muestra.')); return; }
    const grid = node('div', null, 'breakdowns__grid');
    const years = table('Por año', ['Año', 'Neto', 'Factor de beneficio (neto)', 'Operaciones', '% ganadoras', 'Muestra'], result.years.map(r => [r.year, r.net, fmt(r.profitFactor), r.trades, fmt(r.winPercent), r.sample]), 1, 5); years.classList.add('breakdowns__years');
    const direction = table('Dirección y rachas', ['Dirección', 'Operaciones', 'Neto', 'Factor de beneficio (neto)', '% ganadoras'], [['Largos', result.directions.long], ['Cortos', result.directions.short]].map(([label, r]) => [label, r.trades, r.net, fmt(r.profitFactor), fmt(r.winPercent)]), 2); direction.classList.add('breakdowns__direction');
    const chips = node('div', null, 'breakdowns__chips'); for (const [label, value] of [['Máx. ganadoras consecutivas', result.streaks.winners], ['Máx. perdedoras consecutivas', result.streaks.losers]]) { const chip = node('div'); chip.append(node('span', label), node('strong', value)); chips.append(chip); } direction.append(chips);
    const month = chart('Mes de apertura', result.months), day = chart('Día de apertura', result.weekdays), hour = chart('Hora de apertura', result.hours, true), duration = chart('Duración', result.durations);
    month.classList.add('breakdowns__month'); day.classList.add('breakdowns__day'); hour.classList.add('breakdowns__hour'); duration.classList.add('breakdowns__duration');
    grid.append(years, direction, day, duration, month, hour);
    content.append(grid);
  }
  render();
  return { dispose() { resizeObserver?.disconnect(); listeners.forEach(remove => remove()); root.remove(); } };
}
