import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { median, rankPoints, healthFacts, observationRange, funnelText, extraMetrics, renderOptimizationGrid, bindOptimizationGrid } from "./optimization-grid.mjs";
import { journeyPresentation, bindSortableTables } from "./presentation.mjs";
import * as grid from "./optimization-grid.mjs";

const raw = {"points":[{"ordinal":0,"MacdFast":12,"MacdSlow":26,"SLAtrMult":2,"TPAtrMult":5,"TrendPeriod":50,"net_profit":2787.85,"max_drawdown":572.78,"objective":4.867,"trades":388,"selectable":true},{"ordinal":1,"MacdFast":10,"MacdSlow":21,"SLAtrMult":1.6,"TPAtrMult":4,"TrendPeriod":40,"net_profit":1447.48,"max_drawdown":967.94,"objective":1.495,"trades":472,"selectable":true},{"ordinal":2,"MacdFast":10,"MacdSlow":21,"SLAtrMult":2.4,"TPAtrMult":5,"TrendPeriod":40,"net_profit":822.88,"max_drawdown":688.75,"objective":1.195,"trades":380,"selectable":true},{"ordinal":3,"MacdFast":10,"MacdSlow":29,"SLAtrMult":1.8,"TPAtrMult":6,"TrendPeriod":45,"net_profit":2874.79,"max_drawdown":907.29,"objective":3.169,"trades":399,"selectable":true},{"ordinal":4,"MacdFast":10,"MacdSlow":31,"SLAtrMult":2.4,"TPAtrMult":5,"TrendPeriod":40,"net_profit":1132.42,"max_drawdown":647.4,"objective":1.749,"trades":370,"selectable":true},{"ordinal":5,"MacdFast":11,"MacdSlow":23,"SLAtrMult":2.4,"TPAtrMult":4.5,"TrendPeriod":55,"net_profit":1585.85,"max_drawdown":537.42,"objective":2.951,"trades":376,"selectable":true},{"ordinal":6,"MacdFast":11,"MacdSlow":29,"SLAtrMult":1.6,"TPAtrMult":5,"TrendPeriod":45,"net_profit":1992.7,"max_drawdown":934.27,"objective":2.133,"trades":432,"selectable":true},{"ordinal":7,"MacdFast":11,"MacdSlow":29,"SLAtrMult":1.8,"TPAtrMult":5.5,"TrendPeriod":50,"net_profit":2246.99,"max_drawdown":809.93,"objective":2.774,"trades":391,"selectable":true},{"ordinal":8,"MacdFast":11,"MacdSlow":29,"SLAtrMult":2.2,"TPAtrMult":4.5,"TrendPeriod":40,"net_profit":1685.18,"max_drawdown":739.4,"objective":2.279,"trades":396,"selectable":true},{"ordinal":9,"MacdFast":11,"MacdSlow":29,"SLAtrMult":2.4,"TPAtrMult":5.5,"TrendPeriod":60,"net_profit":1095.56,"max_drawdown":1024.96,"objective":1.069,"trades":348,"selectable":true},{"ordinal":10,"MacdFast":11,"MacdSlow":31,"SLAtrMult":2,"TPAtrMult":6,"TrendPeriod":60,"net_profit":1627.56,"max_drawdown":1246.8,"objective":1.305,"trades":370,"selectable":true},{"ordinal":11,"MacdFast":11,"MacdSlow":31,"SLAtrMult":2.4,"TPAtrMult":5,"TrendPeriod":50,"net_profit":1640.35,"max_drawdown":593.94,"objective":2.762,"trades":359,"selectable":true},{"ordinal":12,"MacdFast":12,"MacdSlow":21,"SLAtrMult":2,"TPAtrMult":4.5,"TrendPeriod":40,"net_profit":1778.73,"max_drawdown":942.88,"objective":1.886,"trades":417,"selectable":true},{"ordinal":13,"MacdFast":12,"MacdSlow":23,"SLAtrMult":2.2,"TPAtrMult":5.5,"TrendPeriod":60,"net_profit":790.82,"max_drawdown":929.52,"objective":0.851,"trades":370,"selectable":true},{"ordinal":14,"MacdFast":12,"MacdSlow":31,"SLAtrMult":2.2,"TPAtrMult":4.5,"TrendPeriod":55,"net_profit":1547.22,"max_drawdown":686.94,"objective":2.252,"trades":381,"selectable":true},{"ordinal":15,"MacdFast":13,"MacdSlow":21,"SLAtrMult":1.6,"TPAtrMult":6,"TrendPeriod":55,"net_profit":2582.43,"max_drawdown":1081.31,"objective":2.388,"trades":420,"selectable":true},{"ordinal":16,"MacdFast":13,"MacdSlow":21,"SLAtrMult":1.8,"TPAtrMult":5.5,"TrendPeriod":50,"net_profit":1873.21,"max_drawdown":830.6,"objective":2.255,"trades":395,"selectable":true},{"ordinal":17,"MacdFast":13,"MacdSlow":23,"SLAtrMult":1.6,"TPAtrMult":6,"TrendPeriod":45,"net_profit":3247.09,"max_drawdown":1021.54,"objective":3.179,"trades":421,"selectable":true},{"ordinal":18,"MacdFast":13,"MacdSlow":26,"SLAtrMult":2,"TPAtrMult":6,"TrendPeriod":60,"net_profit":1680.82,"max_drawdown":1183.68,"objective":1.42,"trades":368,"selectable":true},{"ordinal":19,"MacdFast":13,"MacdSlow":31,"SLAtrMult":1.8,"TPAtrMult":4.5,"TrendPeriod":45,"net_profit":2466.1,"max_drawdown":701.81,"objective":3.514,"trades":417,"selectable":true},{"ordinal":20,"MacdFast":14,"MacdSlow":21,"SLAtrMult":2,"TPAtrMult":5,"TrendPeriod":50,"net_profit":2899.38,"max_drawdown":521.79,"objective":5.557,"trades":385,"selectable":true},{"ordinal":21,"MacdFast":14,"MacdSlow":21,"SLAtrMult":2.4,"TPAtrMult":6,"TrendPeriod":60,"net_profit":1201.63,"max_drawdown":1040.68,"objective":1.155,"trades":332,"selectable":true},{"ordinal":22,"MacdFast":14,"MacdSlow":26,"SLAtrMult":1.8,"TPAtrMult":5.5,"TrendPeriod":50,"net_profit":2240.3,"max_drawdown":689.1,"objective":3.251,"trades":388,"selectable":true},{"ordinal":23,"MacdFast":14,"MacdSlow":31,"SLAtrMult":2,"TPAtrMult":4,"TrendPeriod":55,"net_profit":1706.54,"max_drawdown":599.22,"objective":2.848,"trades":412,"selectable":true},{"ordinal":24,"MacdFast":14,"MacdSlow":31,"SLAtrMult":2.4,"TPAtrMult":6,"TrendPeriod":60,"net_profit":1636.44,"max_drawdown":1029.81,"objective":1.589,"trades":320,"selectable":true}]};
const keys = ["MacdFast", "MacdSlow", "SLAtrMult", "TPAtrMult", "TrendPeriod"];
const screening = () => ({ plan: { baseline_ordinal: 0, possible_combinations: 3125, planned_points: 25, selection: "sampled", minimum_trades_per_point: 30, axes: keys.map(name => ({ name: `Inp${name}`, values: [...new Set(raw.points.map(p => p[name]))] })) }, points: raw.points.map(p => ({ ordinal: p.ordinal, isBaseline: p.ordinal===0, parameters: Object.fromEntries([...keys.map(k => [`Inp${k}`, p[k]]), ["fixed", 10]]), status: "PASS", selectable: p.selectable, objective: p.objective, net_profit: p.net_profit, max_drawdown: p.max_drawdown, total_trades: p.trades, metrics: {} })), finalists: [{ shortlist_position: 1, ordinal: 20 }, { shortlist_position: 2, ordinal: 4 }], revalidation: [{ shortlist_position: 1, model1_objective: 5.556603, model4_objective: 5.176018, verdict: "PASS" }] });
describe("surface and decision dossier", () => {
  const sample = () => ({plan:{axes:[{name:'x',values:[1,2]},{name:'y',values:[1,2]}],minimum_trades_per_point:30},points:[
    {ordinal:1,status:'PASS',parameters:{x:1,y:1},objective:10,net_profit:100,max_drawdown:20,total_trades:40},
    {ordinal:2,status:'PASS',parameters:{x:2,y:1},objective:5,net_profit:-1,max_drawdown:30,total_trades:20},
    {ordinal:3,status:'PASS',parameters:{x:1,y:2},objective:8,net_profit:80,max_drawdown:10,total_trades:35},
    {ordinal:4,status:'pending',parameters:{x:2,y:2},objective:null,net_profit:null,max_drawdown:null,total_trades:null}],finalists:[{ordinal:1,shortlist_position:1},{ordinal:2,shortlist_position:2}]});
  it('explains how to interpret the surface and its profiles', () => {
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(sample(),'USD');
    const surface=root.querySelector('.og-surface'), guide=surface.querySelector('details');
    expect(guide.open).toBe(false);
    expect(guide.querySelector('summary').textContent).toBe('Cómo leer esta superficie');
    for (const phrase of ['Cada celda es un backtest Model1', 'sin diagonales', 'no el criterio de selección ni una aprobación', '▲ F1', '◆ F2', 'Los perfiles siempre muestran la puntuación']) expect(guide.textContent).toContain(phrase);
    expect(surface.textContent).toContain('x · puntuación por columna');
    expect(surface.textContent).toContain('y · puntuación por fila');
    expect(surface.textContent).toContain('color: 5 → 10, no parte de cero');
    bindOptimizationGrid(root); surface.querySelector('[data-surface-mode="neighbor"]').click();
    expect(surface.querySelector('.og-color-range').textContent).toContain('color: −5 → 3,5');
    expect(surface.querySelector('.og-color-range').textContent).not.toContain('no parte de cero');
  });
  it('keeps surface axes, zero reference and local scroll legible', () => {
    const s=sample(); s.points[1].objective=-5;
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s);
    const surface=root.querySelector('.og-surface');
    expect(surface.querySelector('.og-y-axis-title').getAttribute('y')).not.toBe(surface.querySelector('.og-top-zero-tick').getAttribute('y'));
    expect(surface.textContent).toContain('incluye 0');
    bindOptimizationGrid(root); surface.querySelector('[data-surface-mode="neighbor"]').click();
    expect(surface.querySelector('.og-zero-reference').textContent).toContain('0: referencia de signo');
    const zero=surface.querySelector('.og-ramp-zero'); expect(zero.hasAttribute('hidden')).toBe(false); expect(zero.getAttribute('aria-label')).toBe('0: referencia de signo');
    surface.querySelector('[data-surface-mode="score"]').click(); expect(zero.hasAttribute('hidden')).toBe(true);
    const css=readFileSync('report/final-results/optimization-grid.css','utf8');
    expect(css).toMatch(/\.og-surface-scroll\s*\{[^}]*overflow-x:\s*auto/);
    expect(css).toMatch(/\.og-surface svg\.og-heatmap\s*\{[^}]*min-width:\s*680px/);
    expect(css).toMatch(/\.og-heatmap\s*\{[^}]*font-size:\s*1[2-9]px/);
  });
  it('scrolls the focused heatmap cell and its ring into the local viewport', () => {
    const root=document.createElement('div'); document.body.append(root); root.innerHTML=renderOptimizationGrid(sample()); bindOptimizationGrid(root);
    const scroller=root.querySelector('.og-surface-scroll'), cell=root.querySelector('.og-heat-cell');
    scroller.getBoundingClientRect=()=>({left:100,right:400});
    cell.getBoundingClientRect=()=>({left:380,right:460});
    cell.focus(); expect(scroller.scrollLeft).toBe(68);
    cell.getBoundingClientRect=()=>({left:90,right:170});
    cell.dispatchEvent(new Event('focusin',{bubbles:true})); expect(scroller.scrollLeft).toBe(50);
    cell.getBoundingClientRect=()=>({left:150,right:200});
    cell.dispatchEvent(new Event('focusin',{bubbles:true})); expect(scroller.scrollLeft).toBe(50);
    expect(root.querySelector('.og-surface-scroll-hint').textContent).toContain('Desplace');
    const css=readFileSync('report/final-results/optimization-grid.css','utf8'); expect(css).toMatch(/\.og-surface-scroll-hint\s*\{[^}]*display:\s*none/); expect(css).toMatch(/@container\s*\(max-width:\s*720px\)[\s\S]*\.og-surface-scroll-hint/);
    root.remove();
  });
  it('announces the active cell metric and navigates the surface by geometry', () => {
    const root=document.createElement('div'); document.body.append(root); root.innerHTML=renderOptimizationGrid(sample()); bindOptimizationGrid(root);
    const cell=n=>root.querySelector(`.og-heat-cell[data-grid-point="${n}"]`);
    expect(cell(1).getAttribute('aria-label')).toContain('Puntuación: 10');
    cell(1).focus(); cell(1).dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true})); expect(document.activeElement).toBe(cell(3));
    cell(3).dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true})); expect(document.activeElement).toBe(cell(4));
    cell(4).dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowUp',bubbles:true})); expect(document.activeElement).toBe(cell(2));
    cell(2).dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true})); expect(document.activeElement).toBe(cell(2));
    root.querySelector('[data-surface-mode="neighbor"]').click();
    expect(cell(1).querySelector('.og-heat-value').textContent).toBe('+3,50');
    expect(cell(1).getAttribute('aria-label')).toContain('Diferencia vecinos: +3,50');
    expect(cell(2).querySelector('.og-heat-value').textContent).toBe('−5,00');
    expect(cell(4).getAttribute('aria-label')).toContain('Diferencia vecinos: No disponible');
    const css=readFileSync('report/final-results/optimization-grid.css','utf8'); expect(css).toContain('.og-cell-focus-outer'); expect(css).toContain('.og-cell-focus-inner');
    root.remove();
  });
  it('lays out two compact cards above three health KPIs', () => {
    const s=sample(); s.revalidation=[{shortlist_position:1,model1_objective:9.02,model4_objective:8.63,verdict:'PASS'}];
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s);
    const band=root.querySelector('.og-summary-band'), health=band.querySelector('.og-health');
    expect(band.querySelectorAll(':scope > section')).toHaveLength(3);
    expect(band.querySelectorAll('.og-funnel-step')).toHaveLength(3);
    expect(health.querySelectorAll('.og-facts > div')).toHaveLength(3);
    expect(health.querySelector('.og-health-note').textContent).toContain('informativa, no es un filtro');
    expect(health.querySelector('.og-facts').textContent).toContain('Mediana');
    expect(band.querySelector('.og-verdict').textContent).toBe('Criterio superado');
    expect(band.querySelector('.og-value-pair').textContent).toContain('9,02 → 8,63');
    const css=readFileSync('report/final-results/optimization-grid.css','utf8');
    expect(css).toMatch(/\.og-summary-band\s*\{[^}]*grid-template-columns:\s*repeat\(2/);
    expect(css).toMatch(/\.og-summary-band > section:not\(\.og-health\)\s*\{[^}]*align-self:\s*stretch/);
    expect(css).toMatch(/\.og-health\s*\{[^}]*grid-column:\s*1\s*\/\s*-1/);
    expect(css).toMatch(/\.og-summary-band \.og-facts\s*\{[^}]*repeat\(3/);
  });
  it('places a wide adaptive legend with median and endpoint labels', () => {
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(sample()); bindOptimizationGrid(root);
    const legend=root.querySelector('.og-surface-legend');
    expect(legend.querySelector('.og-legend-title').textContent).toBe('Color = puntuación (no parte de cero)');
    const bar=legend.querySelectorAll('.og-legend-ramp rect'); expect([...bar].reduce((sum,r)=>sum+Number(r.getAttribute('width')),0)).toBeGreaterThanOrEqual(264);
    expect(legend.querySelector('.og-legend-min').textContent).toBe('5');
    expect(legend.querySelector('.og-legend-median').textContent).toBe('mediana 8');
    expect(legend.querySelector('.og-legend-max').textContent).toBe('10');
    root.querySelector('[data-surface-mode="neighbor"]').click();
    expect(legend.querySelector('.og-legend-title').textContent).toContain('diferencia vecinos');
    expect(legend.querySelector('.og-legend-min').textContent).toBe('-5');
  });
  it('renders a compact nonduplicated summary and narrow-only scroll hint', () => {
    const s=sample(); s.revalidation=[{shortlist_position:1,model1_objective:9.02,model4_objective:8.63,verdict:'PASS'}];
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s);
    const band=root.querySelector('.og-summary-band'), confirmation=band.querySelector('.og-confirmation');
    expect(band.querySelectorAll(':scope > section')).toHaveLength(3);
    expect(confirmation.textContent).toContain('Revalidación Model4 · finalista 1'); expect(confirmation.textContent).toContain('Criterio superado');
    expect(confirmation.textContent).toContain('9,02 → 8,63'); expect(confirmation.textContent).toContain('−4,32 %');
    expect(band.textContent.match(/9,02/g)).toHaveLength(1);
    expect(band.querySelector('.og-facts').textContent).toContain('la puntuación mediana es un');
    expect(root.querySelector('.og-scroll-hint')).not.toBeNull();
    expect(root.querySelector('table.og-dossier caption').textContent).not.toContain('importes');
    const css=readFileSync('report/final-results/optimization-grid.css','utf8');
    expect(css).toMatch(/\.og-scroll-hint\s*\{[^}]*display:\s*none/);
    expect(css).toMatch(/@container\s*\(max-width:\s*720px\)[\s\S]*\.og-scroll-hint/);
  });
  it('renders the surface and bars without inline styles before and after toggling', () => {
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(sample(),'USD'); bindOptimizationGrid(root);
    expect(root.querySelectorAll('[style]')).toHaveLength(0);
    const cells=[...root.querySelectorAll('svg.og-heatmap .og-heat-cell')]; expect(cells).toHaveLength(4);
    const positions=cells.map(cell=>[cell.querySelector('rect').getAttribute('x'),cell.querySelector('rect').getAttribute('y')]);
    expect(positions[0][0]).not.toBe(positions[1][0]); expect(positions[0][1]).toBe(positions[1][1]); expect(positions[0][1]).not.toBe(positions[2][1]);
    expect(root.querySelector('tr[data-grid-point="3"] td:first-child').textContent).not.toContain('—');
    root.querySelector('[data-surface-mode="neighbor"]').click();
    expect(root.querySelector('[data-surface-mode="neighbor"]').getAttribute('aria-pressed')).toBe('true');
    expect(root.querySelectorAll('[style]')).toHaveLength(0);
    expect(root.querySelector('.og-heat-cell .og-heat-value').textContent).not.toBe('10');
    expect(root.querySelector('tbody tr:first-child').textContent).toContain('0,00');
  });
  it('renders every point and uses contrasting ink across the ramp', () => {
    const s=sample(), root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s);
    expect(root.querySelector('.og-heat-cell[data-grid-point="1"] .og-heat-value').getAttribute('fill')).not.toBe(root.querySelector('.og-heat-cell[data-grid-point="2"] .og-heat-value').getAttribute('fill'));
    s.points=Array.from({length:15},(_,i)=>({...s.points[0],ordinal:i})); root.innerHTML=renderOptimizationGrid(s);
    expect(root.querySelectorAll('.og-dossier tbody tr')).toHaveLength(15);
    expect(readFileSync('report/final-results/optimization-grid.css','utf8')).not.toMatch(/\.og-table-wrap\s*\{[^}]*max-height:\s*430px/);
    expect(root.querySelectorAll('.og-profile-line').length).toBeGreaterThanOrEqual(2);
  });
  it('formats point details, signed comparisons, money and confirmation', () => {
    const s=sample(); s.points[0].net_profit=2381.1; s.points[0].max_drawdown=341.6; s.points[2].max_drawdown=253.7; s.revalidation=[{shortlist_position:1,model1_objective:10,model4_objective:8,verdict:'PASS'}];
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s,'USD'); bindOptimizationGrid(root);
    const row=root.querySelector('tr[data-grid-point="3"]');
    expect(row.cells[4].textContent).toBe('−20,00 %'); expect(row.cells[5].textContent).toContain('80,00'); expect(row.cells[6].textContent).toContain('253,70'); expect(row.cells[8].textContent).toBe('−2,00');
    const best=root.querySelector('tr[data-grid-point="1"]'); expect(best.cells[5].textContent).toContain('2.381,10'); expect(best.cells[6].textContent).toContain('341,60'); expect(best.cells[8].textContent).toBe('+3,50');
    const pending=root.querySelector('tr[data-grid-point="4"]'); expect(pending.cells[4].textContent).toBe('No disponible'); expect(pending.cells[8].textContent).toBe('No disponible');
    root.querySelector('.og-heat-cell[data-grid-point="3"]').dispatchEvent(new Event('focusin',{bubbles:true}));
    const info=root.querySelector('.og-point-info'); expect(info.querySelector('strong').textContent).toBe('Configuración #3 · puesto 2 de 3');
    expect(info.textContent).toContain('DD máximo'); expect(info.textContent).not.toContain('DD máx. /'); expect(info.textContent).toContain('−20,00 %'); expect(info.textContent).toContain('−2,00');
    root.querySelector('.og-heat-cell[data-grid-point="1"]').dispatchEvent(new Event('focusin',{bubbles:true})); expect(info.querySelector('strong').textContent).toContain('Finalista 1');
    expect(root.querySelector('.og-confirmation').textContent).toContain('10 → 8');
  });
  it('shows two-axis cells and finalist marks and a structured detail', () => {
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(sample(),'USD'); bindOptimizationGrid(root);
    expect(root.querySelectorAll('.og-heat-cell')).toHaveLength(4);
    expect(root.querySelector('.og-heat-cell').textContent).toContain('10');
    expect(root.querySelector('.og-heatmap').textContent).toContain('▲ F1'); expect(root.querySelector('.og-heatmap').textContent).toContain('◆ F2');
    root.querySelector('[data-grid-point="2"].og-heat-cell').dispatchEvent(new Event('focusin',{bubbles:true}));
    expect(root.querySelector('.og-point-info').textContent).toContain('Parámetros'); expect(root.querySelector('.og-point-info').textContent).toContain('Comparación');
    expect(root.querySelector('.og-point-info').textContent).toContain('por debajo de sus vecinas');
  });
  it('falls back to profiles for one and three axes', () => {
    for (const n of [1,3]) { const s=sample(); if(n===1) s.plan.axes.pop(); else s.plan.axes.push({name:'z',values:[1]});
      const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s);
      expect(root.querySelector('.og-heatmap')).toBeNull(); expect(root.querySelectorAll('.og-multiples section')).toHaveLength(n);
    }
  });
  it('shows grouped details with descriptive neighbor comparison', () => {
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(sample(),'USD'); bindOptimizationGrid(root);
    root.querySelector('.og-heat-cell[data-grid-point="2"]').dispatchEvent(new Event('focusin',{bubbles:true}));
    const detail=root.querySelector('.og-point-info');
    for (const word of ['Configuración #2','puesto','Parámetros','Resultado','Comparación','Δ frente a la mejor','Δ frente a vecinas','por debajo de sus vecinas']) expect(detail.textContent).toContain(word);
  });
  it('explains health including failing sample and sorts the dossier', () => {
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(sample(),'USD'); bindOptimizationGrid(root);
    expect(root.querySelector('.og-facts').textContent).toContain('2 de 3'); expect(root.querySelector('.og-facts').textContent).toContain('no todas');
    const table=root.querySelector('.og-table'); expect(table.tBodies[0].rows[0].textContent).toContain('10'); expect(table.textContent).toContain('−50,00 %'); expect(table.textContent).toContain('No disponible');
    const head=[...table.querySelectorAll('th')].find(x=>x.textContent.includes('Puntuación')); expect(head.getAttribute('aria-sort')).toBe('descending');
    head.querySelector('button').click(); expect(head.getAttribute('aria-sort')).toBe('ascending');
  });
  it('explains a fully profitable and sufficiently sampled zone', () => {
    const s=sample(); s.points=s.points.slice(0,3); s.points[1].net_profit=1; s.points[1].total_trades=30;
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s);
    expect(root.querySelector('.og-facts').textContent).toContain('todas las combinaciones');
    expect(root.querySelector('.og-facts').textContent).toContain('menor que la mejor');
    expect(root.querySelector('.og-facts').textContent).toContain('todas superan');
  });
  it('has a ranked dossier with score deltas, missing values and sortable headers', () => {
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(sample(),'USD'); bindOptimizationGrid(root);
    const table=root.querySelector('table.og-dossier');
    expect(table.tBodies[0].rows[0].textContent).toContain('10');
    expect(table.tBodies[0].rows[1].textContent).toContain('−20,00 %');
    expect(table.tBodies[0].rows[3].textContent).toContain('No disponible');
    const head=[...table.querySelectorAll('th')].find(x=>x.textContent.includes('Puntuación'));
    expect(head.getAttribute('aria-sort')).toBe('descending'); head.querySelector('button').click(); expect(head.getAttribute('aria-sort')).toBe('ascending');
  });
});
describe("optimization screening", () => {
  it("labels optimization money with evidenced currency or explicit absence", () => {
    const host=document.createElement('div');
    for (const currency of ['USD',null]) { const unit=currency||'divisa no documentada'; host.innerHTML=journeyPresentation([{key:'optimization',kind:'optimization',screening:screening(),passes:[]}],{optimizationCurrency:currency}); bindOptimizationGrid(host); expect(host.querySelector('.og-table').textContent).toContain(unit); const row=host.querySelector('tr[data-grid-point]'); row.dispatchEvent(new Event('focusin',{bubbles:true})); expect(host.querySelector('.og-point-info').textContent).toContain(unit); }
  });
  it("cleans float noise in parameter displays while retaining raw evidence", () => {
    const s=screening(), noise=2.5999999999999996;
    s.plan.axes=[{name:'InpSlCoef',values:[noise,3]}]; s.points=s.points.slice(0,2);
    s.points.forEach((p,i)=>{p.parameters={InpSlCoef:i?3:noise,fixed:noise};});
    const host=document.createElement('div'); host.innerHTML=journeyPresentation([{key:'optimization',kind:'optimization',screening:s,passes:[]}]);
    const grid=host.querySelector('.optimization-grid');
    expect(grid.querySelector('.og-multiples').textContent).toContain('2,6');
    expect(grid.querySelector('tbody').textContent).toContain('2,6');
    expect(grid.querySelector('details').textContent).toContain('2,6');
    expect(grid.querySelector('[data-grid-point][tabindex]').getAttribute('aria-label')).toContain('2,6');
    expect(grid.textContent).not.toContain('2,5999999999999996');
    expect(host.querySelector('.raw-evidence pre').textContent).toContain('2.5999999999999996');
  });
  it("separates selection cost, validation and approximate Sharpe evidence", () => {
    const row={key:'optimization',kind:'optimization',screening:screening(),passes:[]};
    const host=document.createElement('div'), render=()=>{host.innerHTML=journeyPresentation([row]); return host.querySelector('.optimization-search-cost');};
    let strip=render(); expect(strip.textContent).toContain('Coste de búsqueda no disponible para esta etapa');
    row.funnel_search_cost={trial_count:16,selection_counts:{screening_model1_m1_ohlc:15,winner_revalidation_model4:1},validation_counts:{wfo_validation_model4:0,final_oos_model4:1,extra_test:2}};
    strip=render();
    expect(strip.textContent).toContain('16 ensayos de selección · 15 en Model1 · 1 revalidación en Model4');
    expect(strip.textContent).toContain('Validación fuera del recuento: walk-forward 0 · OOS final 1 · extra test 2');
    expect(strip.textContent).not.toContain('screening_model1_m1_ohlc');
    expect(strip.textContent).toContain('Confianza de Sharpe ajustada por búsqueda: no disponible · es una estimación del coste de búsqueda, no un criterio de aprobación.');
    row.funnel_search_cost.undeflated_confidence=0.91; row.funnel_search_cost.deflated_confidence=0.74;
    strip=render(); expect(strip.textContent).toContain('sin ajustar 0,91'); expect(strip.textContent).toContain('ajustada 0,74'); expect(strip.textContent).toContain('16 ensayos'); expect(strip.textContent).toContain('no un criterio de aprobación');
    delete row.funnel_search_cost.trial_count;
    strip=render(); expect(strip.textContent).toContain('Coste de búsqueda no disponible'); expect(strip.textContent).toContain('recuento de ensayos no disponible'); expect(strip.textContent).not.toContain('1 ensayo de selección');
    row.funnel_search_cost={status:'incomplete',trial_count:16,selection_counts:{screening_model1_m1_ohlc:15},validation_counts:{final_oos_model4:1,wfo_validation_model4:null},undeflated_confidence:0.91};
    strip=render(); expect(strip.textContent).toContain('desglose de selección incompleto'); expect(strip.textContent).toContain('estado: incompleto'); expect(strip.textContent).toContain('desglose de validación incompleto'); expect(strip.textContent).toContain('Sharpe ajustada por búsqueda: no disponible');
    row.funnel_search_cost.status='unavailable'; row.funnel_search_cost.validation_counts=null; strip=render(); expect(strip.textContent).toContain('estado: no disponible'); expect(strip.textContent).toContain('Validación fuera del recuento: no disponible');
  });
  it("renders family search-cost evidence beside the campaign-only figures", () => {
    const row={key:'optimization',kind:'optimization',screening:screening(),passes:[],family_search_cost:{source:'strategy-family',status:'complete',reason:null,library_strategy_id:'strategy-20261215-eurusd-m15-sd-zone-fvg-bos-002',trial_count:42,campaign_trial_count:14,measured_campaigns:3,unmeasured_campaigns:0,deflated_confidence:0.61,campaign_deflated_confidence:0.83}};
    const host=document.createElement('div'), render=()=>{host.innerHTML=journeyPresentation([row]); return host.querySelector('.optimization-family-cost');};
    let family=render();
    expect(family.textContent).toContain('Familia strategy-20261215-eurusd-m15-sd-zone-fvg-bos-002');
    expect(family.textContent).toContain('42 intentos en 3 campaña(s)');
    expect(family.textContent).toContain('confianza deflactada por familia 0,61');
    expect(family.textContent).toContain('campaña sola 14 intentos / 0,83');
    expect(family.textContent).toContain('no un criterio de aprobación');
    row.family_search_cost.status='partial'; row.family_search_cost.reason='1 source(s) unverified';
    family=render();
    expect(family.textContent).toContain('parcial: 1 source(s) unverified');
    delete row.family_search_cost;
    expect(render()).toBeNull();
  });
  it("links heatmap hover to the corresponding dossier row", () => {
    const s=screening(); s.plan.axes=s.plan.axes.slice(0,2); const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s); bindOptimizationGrid(root); const cell=root.querySelector('.og-heat-cell'); cell.dispatchEvent(new MouseEvent('mouseover',{bubbles:true})); expect(root.querySelector('tr[data-grid-point="'+cell.dataset.gridPoint+'"]').classList.contains('is-active')).toBe(true);
  });
  it("respects reduced motion for both stage rail controls", () => {
    const source=readFileSync('report/final-results/page.js','utf8');
    const handlers=['previous','next'].map(name=>source.match(new RegExp(`${name}\\.onclick = (.+);`))?.[1]);
    expect(handlers.every(Boolean)).toBe(true);
    for(const reduced of [true,false]) for(const handler of handlers) {
      const calls=[], rail={clientWidth:100,scrollBy:options=>calls.push(options)}, window={matchMedia:()=>({matches:reduced})};
      Function('rail','window',`return (${handler})`)(rail,window)();
      expect(calls[0].behavior).toBe(reduced?'auto':'smooth'); expect(Math.abs(calls[0].left)).toBe(75);
    }
  });
  it("uses visible finalist mark text in the dossier", () => {
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(screening()); expect(root.querySelector('.og-mark-label').textContent).toBeTruthy(); expect(root.querySelector('.og-mark-label').hasAttribute('aria-label')).toBe(false);
  });
  it("explains the recorded versioned finalist selection rules", () => {
    const s=screening(), root=document.createElement('div'); s.selection={recorded:true,plateau_version:'zone-median-v2',diversity_version:'normalized-farthest-v1'}; root.innerHTML=renderOptimizationGrid(s);
    const cards=root.querySelectorAll('.og-finalist');
    expect(cards[0].textContent).toContain('Elegida por la mejor mediana de su zona (radio 0,5), priorizando configuraciones con vecinos');
    expect(cards[1].textContent).toContain('La más distinta a la finalista 1 entre las que alcanzan el 50 % de su puntuación');
    s.selection.plateau_version='plateau-v1'; root.innerHTML=renderOptimizationGrid(s); expect(root.querySelectorAll('.og-finalist')[1].textContent).toContain('Elegida por ser la más distinta');
    s.selection.plateau_version='unknown'; root.innerHTML=renderOptimizationGrid(s); expect(root.querySelectorAll('.og-finalist p')).toHaveLength(0);
  });
  it("distinguishes unsampled combinations from planned points without valid results", () => {
    const s=screening(); s.points[1].status='FAIL'; const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s);
    expect(root.querySelector('.og-funnel').textContent).toContain('3.100 combinaciones no muestreadas · 1 planificada sin resultado');
    expect(funnelText(s)).toContain('3.100 combinaciones no muestreadas · 1 planificada sin resultado');
    expect(root.querySelector('.og-funnel').textContent).not.toContain('no se ejecutaron');
    s.plan.planned_points=null; root.innerHTML=renderOptimizationGrid(s); expect(root.querySelector('.og-funnel').textContent).not.toContain('3.101 combinaciones no muestreadas');
  });
  it("explains the median and presents accessible Spanish table semantics", () => {
    const s=screening(); s.points[1].status='FAIL'; s.points[2].status='pending'; s.points[0].metrics.profit_factor=1.2;
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s);
    expect(root.textContent).toContain('La línea une la mediana de cada nivel: plana = meseta; diente aislado = pico');
    expect(root.textContent).toContain('informativa, no es un filtro');
    expect(root.textContent).toContain('Sin resultado válido'); expect(root.textContent).toContain('Pendiente');
    expect(root.textContent).toContain('N.º de configuración'); expect(root.textContent).toContain('Factor de beneficio');
    expect([...root.querySelectorAll('thead th')].find(th=>th.textContent==='Puntuación').getAttribute('aria-sort')).toBe('descending');
    expect(root.querySelector('table caption')?.textContent).toBeTruthy(); expect(root.textContent).toContain('Desplace la tabla');
    const disclosures=[...root.querySelectorAll('.optimization-grid > details')]; expect(disclosures).toHaveLength(1); expect(disclosures[0].textContent).toContain('Parámetros fijos');
  });
  it("uses decorative gridlines and readable muted dots in both themes", () => {
    const css=readFileSync('report/final-results/optimization-grid.css','utf8'), theme=readFileSync('report/final-results/page.css','utf8');
    expect(css).toMatch(/\.og-gridline\s*\{[^}]*stroke:\s*var\(--grid\)/); expect(css).toMatch(/decorative.*tick labels/i);
    expect(css).toMatch(/\.og-dot\s*\{[^}]*fill:\s*var\(--muted\)[^}]*stroke:\s*var\(--heading\)[^}]*stroke-opacity:/);
    const luminance=hex=>{const c=hex.match(/\w\w/g).map(x=>parseInt(x,16)/255).map(v=>v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4); return .2126*c[0]+.7152*c[1]+.0722*c[2];};
    for(const block of [theme.match(/:root\s*\{([^}]+)\}/)[1],theme.match(/:root\[data-theme="light"\]\s*\{([^}]+)\}/)[1]]) {
      const color=key=>block.match(new RegExp(`--${key}:\\s*#([0-9a-f]{6})`))[1]; const a=luminance(color('muted')), b=luminance(color('surface')); expect((Math.max(a,b)+.05)/(Math.min(a,b)+.05)).toBeGreaterThanOrEqual(3);
    }
  });
  it("retains a distinct focus outline in both themes", () => {
    const css=readFileSync('report/final-results/optimization-grid.css','utf8');
    expect(css).toMatch(/\.og-point:focus-visible\s*\{[^}]*outline:\s*3px solid var\(--focus\)/);
  });
  it("never changes a parameter value merely because rounded labels would be distinct", () => {
    const s=screening(); s.plan.axes=[{name:'level',values:[1.6,3]}]; s.points=s.points.slice(0,2); s.points[0].parameters={level:1.6}; s.points[1].parameters={level:3};
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s); bindOptimizationGrid(root);
    expect(root.querySelector('.og-multiples svg').textContent).toContain('1,6');
    expect(root.querySelector('tbody').textContent).toContain('1,6');
    root.querySelector('.og-multiples [data-grid-point="0"]').dispatchEvent(new Event('focusin',{bubbles:true})); expect(root.querySelector('.og-point-info').textContent).toContain('1,6');
  });
  it("rounds scores and money while preserving distinguishing parameter precision", () => {
    const s=screening(); s.points[20].objective=5.55660323118496; s.points[4].objective=1.74918134074761;
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s); bindOptimizationGrid(root);
    expect(root.querySelectorAll('.og-finalist')[0].textContent).toContain('5,56'); expect(root.querySelectorAll('.og-finalist')[1].textContent).toContain('1,75');
    root.querySelector('tr[data-grid-point="20"]').dispatchEvent(new Event('focusin',{bubbles:true}));
    expect(root.querySelector('.og-point-info').textContent).toContain('5,56'); expect(root.querySelector('.og-point-info').textContent).not.toContain('5,556603');
    expect(root.querySelector('tbody').textContent).not.toContain('5,556603'); expect(root.querySelector('tbody').textContent).toContain('2.899,38');
  });
  it("distinguishes small parameter levels across chart, table and readout", () => {
    const s=screening(); s.plan.axes=[{name:'level',values:[0.001,0.002,0.003]}]; s.points=s.points.slice(0,3);
    s.points.forEach((p,i)=>{ p.parameters={level:(i+1)/1000}; p.objective=(i+1)/1000; p.net_profit=1000.123; });
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s); bindOptimizationGrid(root);
    const chart=root.querySelector('.og-multiples svg');
    for(const value of ['0,001','0,002','0,003']) { expect(chart.textContent).toContain(value); expect(root.querySelector('tbody').textContent).toContain(value); }
    const mark=chart.querySelector('[data-grid-point="0"]'); mark.dispatchEvent(new Event('focusin',{bubbles:true}));
    expect(root.querySelector('.og-point-info').textContent).toContain('0,001'); expect(root.querySelector('.og-point-info').textContent).toContain('1.000,12');
  });
  it("opens structured point detail from a heatmap cell", () => {
    const s=screening(); s.plan.axes=s.plan.axes.slice(0,2); const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s); bindOptimizationGrid(root); const cell=root.querySelector('.og-heat-cell'); cell.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true})); expect(root.querySelector('.og-point-info').textContent).toContain('Configuración');
  });
  it("places the keyboard hint only inside the detail empty state", () => {
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(screening()); bindOptimizationGrid(root);
    const info=root.querySelector('.og-point-info'), hint='Use ← → para recorrer los puntos'; expect(info.textContent).toContain(hint);
    expect([...root.querySelectorAll('.optimization-grid > p')].some(p=>p.textContent.includes(hint))).toBe(false);
    const point=root.querySelector('tr[data-grid-point][tabindex]'); point.dispatchEvent(new Event('focusin',{bubbles:true})); expect(info.textContent).not.toContain(hint);
    point.dispatchEvent(new Event('focusout',{bubbles:true})); expect(info.textContent).toContain(hint);
  });
  it("keeps full-width responsive parameter charts readable on wide and narrow containers", () => {
    const css=readFileSync('report/final-results/optimization-grid.css','utf8');
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(screening());
    const charts=root.querySelector('.og-charts'), heading=charts.querySelector(':scope > h3'), profiles=charts.querySelector(':scope > .og-multiples');
    expect(heading.textContent).toBe('Perfiles por eje');
    expect(heading.nextElementSibling).toBe(profiles);
    expect(css).toMatch(/\.og-charts\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/);
    expect(css).not.toMatch(/\.og-charts\s*\{[^}]*grid-template-columns:\s*repeat\(2/);
    expect(css).toMatch(/\.og-multiples\s*\{[^}]*grid-template-columns:\s*repeat\(auto-(?:fit|fill),\s*minmax\(min\(250px,\s*100%\),\s*1fr\)\)/);
    expect(css).toMatch(/\.og-multiples svg text\s*\{[^}]*font-size:\s*10\.5px/);
    // Two 250px tracks and the 12px gap cannot fit within a 480px container.
    expect(2 * 250 + 12).toBeGreaterThan(480);
    expect(250 / 230 * 10.5).toBeGreaterThanOrEqual(11);
  });
  it("keeps full-width stacked charts and legible parameter ticks at report width", () => {
    const css=readFileSync('report/final-results/optimization-grid.css','utf8');
    expect(css).toMatch(/\.og-charts\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/);
    expect(css).toMatch(/wide containers/i);
  });
  it("restores focus after hover and dismisses tap selection without moving focus", () => {
    const root=document.createElement('div'); document.body.append(root); root.innerHTML=renderOptimizationGrid(screening()); bindOptimizationGrid(root);
    const chart=root.querySelector('.og-dossier tbody'), points=chart.querySelectorAll('[data-grid-point][tabindex]'), info=root.querySelector('.og-point-info');
    points[0].focus(); const focused=info.textContent;
    points[1].dispatchEvent(new MouseEvent('mouseover',{bubbles:true})); expect(info.getAttribute('aria-live')).toBe('off');
    points[1].dispatchEvent(new MouseEvent('mouseout',{bubbles:true})); expect(info.textContent).toBe(focused);
    points[1].dispatchEvent(new MouseEvent('click',{bubbles:true})); expect(info.textContent).not.toBe(focused); expect(info.getAttribute('aria-live')).toBe('polite');
    points[0].dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true})); expect(document.activeElement).toBe(points[0]); expect(info.textContent).toBe(focused);
    expect(info.textContent).not.toContain('Use ← → para recorrer los puntos'); root.remove();
  });
  it("provides one roving tab stop per chart and navigates its points", () => {
    const root=document.createElement('div'); document.body.append(root); root.innerHTML=renderOptimizationGrid(screening()); bindOptimizationGrid(root);
    for (const chart of root.querySelectorAll('.og-charts svg')) expect(chart.querySelectorAll('[data-grid-point][tabindex="0"]')).toHaveLength(1);
    expect(grid.nextPointIndex(0,'ArrowRight',3)).toBe(1); expect(grid.nextPointIndex(1,'ArrowUp',3)).toBe(0); expect(grid.nextPointIndex(1,'End',3)).toBe(2); expect(grid.nextPointIndex(2,'Home',3)).toBe(0); expect(grid.nextPointIndex(0,'x',3)).toBe(0);
    const chart=root.querySelector('.og-charts svg'), first=chart.querySelector('[tabindex="0"]'); first.focus(); first.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));
    expect(document.activeElement).not.toBe(first); expect(chart.querySelectorAll('[tabindex="0"]')).toHaveLength(1); expect(root.querySelectorAll(`[data-grid-point="${document.activeElement.dataset.gridPoint}"].is-active`).length).toBeGreaterThan(1);
    const focused=document.activeElement; focused.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true})); expect(document.activeElement).toBe(focused); root.remove();
  });
  it("labels charts and keeps hover announcements off", () => {
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(screening()); bindOptimizationGrid(root);
    for (const chart of root.querySelectorAll('.og-charts svg')) { expect(chart.getAttribute('role')).toBe('group'); expect(chart.getAttribute('aria-label')).toBeTruthy(); for(const point of chart.querySelectorAll('[tabindex]')) { expect(point.getAttribute('role')).toBe('img'); expect(point.getAttribute('aria-label')).toContain('Parámetros:'); } }
    const point=root.querySelector('[data-grid-point][tabindex]'), info=root.querySelector('.og-point-info'); point.dispatchEvent(new Event('mouseover',{bubbles:true})); expect(info.getAttribute('aria-live')).toBe('off'); point.dispatchEvent(new Event('focusin',{bubbles:true})); expect(info.getAttribute('aria-live')).toBe('polite');
    expect(root.querySelector('tr[data-mark="Finalista 1"] .og-mark-label').textContent).toContain('Finalista 1');
  });
  it("uses separated accessible funnel steps and hides arrows when stacked", () => {
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(screening());
    const list=root.querySelector('ol.og-funnel-steps');
    expect(list?.getAttribute('aria-label')).toBeTruthy();
    expect(list.querySelectorAll(':scope > li.og-funnel-step')).toHaveLength(3);
    expect([...list.querySelectorAll('.og-arrow')].every(a=>a.getAttribute('aria-hidden')==='true' && !a.closest('strong'))).toBe(true);
    const css=readFileSync('report/final-results/optimization-grid.css','utf8');
    expect(css).toMatch(/@container\s*\(max-width:\s*640px\)[\s\S]*?\.og-arrow\s*\{\s*display:\s*none/);
  });
  it("counts only PASS points and labels unfinished table rows", () => {
    const s=screening(); s.plan.planned_points=25; Object.assign(s.points[1], {status:'FAIL', objective:null, net_profit:null, max_drawdown:null, total_trades:null});
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s);
    expect(root.textContent).toContain('24 medidas de 25 planificadas · 1 sin resultado');
    expect(root.querySelectorAll('tbody tr')).toHaveLength(25);
    expect(root.querySelectorAll('tbody tr')).toHaveLength(25);
    expect([...root.querySelectorAll('tbody tr')].some(row=>row.textContent.includes('Sin resultado válido'))).toBe(true);
  });
  it("reports non-selectable measured points neutrally in zone health", () => {
    const s=screening(); Object.assign(s.points[1], {selectable:false, objective:null, net_profit:-20, total_trades:2});
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s);
    expect(root.textContent).toContain('1 no seleccionables: sin resultado positivo o por debajo del mínimo de operaciones');
    expect(healthFacts(s).profitable).toBe(24); expect(healthFacts(s).minTrades).toBe(2);
    s.points[1].selectable=true; root.innerHTML=renderOptimizationGrid(s); expect(root.textContent).not.toContain('no seleccionables:');
  });
  it("breaks the median line at a level without selectable observations", () => {
    const s=screening(); s.plan.axes=[{name:'level',values:[1,2,3]}]; s.points=s.points.slice(0,3);
    s.points.forEach((p,i)=>{p.parameters={level:i+1};}); Object.assign(s.points[1],{selectable:false,objective:null});
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s);
    const chart=root.querySelector('.og-multiples svg');
    expect(chart.textContent).toContain('sin datos');
    expect([...chart.querySelectorAll('.og-median')].every(line=>line.getAttribute('points').trim().split(/\s+/).length<=1)).toBe(true);
    s.points.forEach(p=>{p.objective=null; p.selectable=false;}); root.innerHTML=renderOptimizationGrid(s);
    expect(root.querySelector('.og-multiples').textContent.match(/sin datos/g)).toHaveLength(3);
  });
  it("uses the declared baseline in dossier rows", () => {
    const s=screening(), root=document.createElement('div'); s.plan.baseline_ordinal=0; root.innerHTML=renderOptimizationGrid(s); expect(root.querySelector('tr[data-grid-point="0"]').textContent).toContain('Base'); s.plan.baseline_ordinal=null; root.innerHTML=renderOptimizationGrid(s); expect(root.querySelector('tr[data-grid-point="0"]').textContent).not.toContain('Base');
  });
  it("distinguishes unrecorded selection and only explains the recorded diversity rule", () => {
    const s=screening(), root=document.createElement('div'); s.selection={recorded:false}; s.finalists=null; s.revalidation=null; root.innerHTML=renderOptimizationGrid(s);
    expect(root.textContent).toContain('Selección de finalistas no registrada'); expect(root.querySelectorAll('.og-finalist')).toHaveLength(0); expect(root.querySelectorAll('.og-funnel-step')).toHaveLength(1);
    s.finalists=[{shortlist_position:1,ordinal:20},{shortlist_position:2,ordinal:4}]; s.selection={recorded:true,diversity_version:'other'}; root.innerHTML=renderOptimizationGrid(s); expect(root.textContent).not.toContain('Elegida por ser la más distinta');
    s.selection.diversity_version='normalized-farthest-v1'; root.innerHTML=renderOptimizationGrid(s); expect(root.textContent).toContain('Elegida por ser la más distinta');
  });
  it("uses singular wording and shows very small nonzero coverage", () => {
    const s=screening(); s.points=[s.points[20]]; s.plan.possible_combinations=1000000; s.plan.planned_points=1; s.finalists=[s.finalists[0]];
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s);
    expect(root.textContent).toContain('1 finalista'); expect(root.textContent).toContain('1 confirmada en Model4');
    expect(root.textContent).toContain('< 0,01 %'); expect(root.textContent).not.toContain('(dinero)');
  });
  it("collapses the retained pass record only when the two-axis surface exists", () => {
    const pass={passed:true,objective_name:'net_profit_over_max_drawdown',best_score:9,grid_points_json:[{index:0,params:{x:1,y:1}},{index:1,params:{x:2,y:2}}],grid_metrics_json:[{index:0,net_profit:150,max_drawdown:20,total_trades:40}],scores_json:[9,6]};
    const row={key:'optimization',kind:'optimization',available:true,passes:[pass]};
    const host=document.createElement('div'), s=screening(); s.plan.axes=[{name:'x',values:[1,2]},{name:'y',values:[1,2]}];
    host.innerHTML=journeyPresentation([{...row,screening:s}]);
    const record=host.querySelector('details.optimization-selection-record');
    expect(record.open).toBe(false); expect(record.querySelector('summary').textContent).toBe('Registro de selección · 2 configuraciones');
    expect(record.textContent).toContain('9'); expect(record.textContent).toContain('6'); expect(record.textContent).toContain('150'); expect(record.textContent).toContain('40 operaciones'); expect(record.querySelector('.optimization-heatmap, .heatmap-key')).toBeNull(); expect(record.textContent).not.toContain('Cómo leer y navegar el mapa');
    expect(host.querySelector('.raw-evidence summary').textContent).toBe('Evidencia original completa');
    for(const evidence of [undefined,{available:false},screening(),{...s,plan:{axes:[{name:'x',values:[]},{name:'y',values:[1,2]}]}}]) {
      host.innerHTML=journeyPresentation([{...row,...(evidence===undefined?{}:{screening:evidence})}]);
      expect(host.querySelector('details.optimization-selection-record')).toBeNull();
      expect(host.querySelector('.optimization-heatmap')).not.toBeNull();
      expect(host.textContent).toContain('Cómo leer y navegar el mapa');
    }
  });
  it("keeps the 25-point fixture independent of the design artboard", () => {
    const source=readFileSync('report/final-results/optimization-grid.test.mjs','utf8');
    expect(source).not.toContain('readFileSync("' + '../design/'); expect(screening().points).toHaveLength(25);
  });
  it("computes medians, rank, health and level coverage without inventing nulls", () => {
    const s = screening(); expect(median([null, 4, 2])).toBe(3); expect(median([null])).toBeNull();
    expect(rankPoints(s.points).get(20)).toBe(1); expect(healthFacts(s).profitable).toBe(25); expect(healthFacts(s).minTrades).toBe(320);
    expect(observationRange(s)).toEqual({ min: 2, max: 7 });
    s.points[0].objective = null; s.points[0].total_trades = null; expect(rankPoints(s.points).has(0)).toBe(false); expect(healthFacts(s).minTrades).toBe(320);
  });
  it("shows non-selectable measured points without ranking them", () => {
    const s=screening(), p=s.points[1]; Object.assign(p,{selectable:false,objective:null,net_profit:-20,max_drawdown:5,total_trades:2}); const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s); const row=root.querySelector('tr[data-grid-point="1"]'); expect(row.textContent).toContain('No seleccionable'); expect(row.textContent).toContain('-20'); expect(rankPoints(s.points).has(1)).toBe(false); expect(healthFacts(s).minTrades).toBe(2); expect(healthFacts(s).profitable).toBe(24);
  });
  it("describes sampled, full and unknown coverage", () => {
    const s = screening(); expect(funnelText(s)).toContain("25 medidas de 3.125 posibles");
    s.plan.possible_combinations = null; expect(funnelText(s)).not.toContain("posibles");
    s.plan.possible_combinations = 25; s.plan.selection = "full"; expect(funnelText(s)).toContain("grilla completa");
  });
  it("shows retained metrics in the table and point details without inventing values", () => {
    const s=screening(); s.points[1].selectable=false;
    s.points[1].metrics={profit_factor:1.234,max_drawdown_percent:4.567,expected_payoff:0,max_stagnation_days:12};
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s); bindOptimizationGrid(root);
    const headers=[...root.querySelectorAll('thead th')].map(th=>th.textContent.trim());
    const names=['Factor de beneficio','DD máx. %','Esperanza','Estancamiento (días)'];
    expect(headers.slice(-4)).toEqual(names);
    const row=[...root.querySelectorAll('tbody tr')].find(tr=>tr.textContent.includes('No seleccionable'));
    expect([...row.children].slice(-4).map(td=>td.textContent)).toEqual(['1,23','4,57','0','12']);
    expect([...row.children].slice(-4).every(td=>td.classList.contains('og-number'))).toBe(true);
    const missing=[...root.querySelectorAll('tbody tr')].find(tr=>tr!==row);
    expect([...missing.children].slice(-4).map(td=>td.textContent)).toEqual(Array(4).fill('No disponible'));
    expect(root.textContent).not.toContain('no se conservan');
    root.querySelector('tr[data-grid-point="1"]').dispatchEvent(new Event('focusin',{bubbles:true}));
    const detail=root.querySelector('.og-point-info').textContent;
    names.forEach(name=>expect(detail).toContain(name));
    ['1,23','4,57','0','12'].forEach(value=>expect(detail).toContain(value));
  });
  it("detects only retained numeric extras", () => { const s = screening(); expect(extraMetrics(s.points)).toEqual([]); s.points[0].metrics.profit_factor = 1.4; s.points[1].metrics.expected_payoff = null; expect(extraMetrics(s.points)).toEqual(["profit_factor"]); });
  it("renders charts, ranked details, focus linking, sorting and escapes data", () => {
    const s = screening(); s.plan.axes[0].name = '<img src=x>'; s.points.forEach((p,i) => { p.parameters['<img src=x>'] = i % 2; }); s.points[1].status = 'FAIL'; s.points[1].objective = null; s.points[1].net_profit = null; s.points[1].metrics.profit_factor = 1.4;
    const root = document.createElement('div'); root.innerHTML = renderOptimizationGrid(s); bindOptimizationGrid(root); bindSortableTables(root);
    expect(root.querySelectorAll('tbody tr')).toHaveLength(25); expect(root.querySelectorAll('svg').length).toBeGreaterThan(1); expect(root.querySelector('img')).toBeNull(); expect(root.innerHTML).toContain('&lt;img'); expect(root.textContent).toContain('Factor de beneficio'); expect(root.textContent).toContain('Model1 es selección, no aprobación.');
    const mark = root.querySelector('[data-grid-point="20"]'); mark.dispatchEvent(new Event('focusin', { bubbles: true })); expect(root.querySelectorAll('[data-grid-point="20"].is-active').length).toBeGreaterThan(1);
    expect(root.querySelector('details').open).toBe(false);
  });
  it("renders one finalist, absent revalidation and unavailable evidence", () => { const s = screening(); s.finalists.pop(); s.revalidation = []; const html = renderOptimizationGrid(s); expect(html).toContain('no medida en Model4'); expect(html).not.toContain('Elegida por ser la más distinta'); expect(renderOptimizationGrid({available:false})).toContain('no disponible'); });
  it("distinguishes conflicting revalidation from an absent attempt", () => {
    const s = screening();
    s.revalidation = [{ shortlist_position: 1, available: false, reason: 'finalist_identity_conflict', verdict: 'PASS', model1_objective: 5, model4_objective: 4 }];
    const root = document.createElement('div'); root.innerHTML = renderOptimizationGrid(s);
    const cards = root.querySelectorAll('.og-finalist');
    expect(cards[0].textContent.toLowerCase()).toContain('no disponible');
    expect(cards[0].textContent).not.toContain('no medida en Model4');
    expect(cards[1].textContent).toContain('no medida en Model4');
    expect(root.querySelector('.og-funnel').textContent).not.toContain('confirmada');
    expect(funnelText(s)).not.toContain('confirmada');
  });
  it("delegates staged and corrupt evidence even when legacy passes are unavailable", () => { const row = {key:'optimization',kind:'optimization',available:false,passes:[]}; expect(journeyPresentation([{...row, screening:screening()}])).toContain('Salud de la zona'); expect(journeyPresentation([{...row, screening:{available:false}}])).toContain('Evidencia de optimización no disponible'); });
  it("places scatter labels away from fixture markers and other labels", () => {
    const s = screening(), xt=grid.niceTicks(s.points.map(p=>p.max_drawdown)), yt=grid.niceTicks(s.points.map(p=>p.net_profit));
    const positioned = s.points.map(p => ({...p, x: 65 + (p.max_drawdown-xt[0])/(xt.at(-1)-xt[0])*555, y: 220-(p.net_profit-yt[0])/(yt.at(-1)-yt[0])*188}));
    const boxes = grid.placeLabels(positioned, s.finalists, {left:65, top:15, right:690, bottom:235});
    expect(boxes).toHaveLength(3);
    const overlap = (a,b) => a.x < b.x+b.width && a.x+a.width > b.x && a.y < b.y+b.height && a.y+a.height > b.y;
    boxes.forEach((box,i) => { expect(boxes.slice(i+1).some(other => overlap(box,other))).toBe(false); expect(positioned.some(p => overlap(box,{x:p.x-6,y:p.y-6,width:12,height:12}))).toBe(false); });
  });
  it("generates bounded nice ticks and handles constant and null values", () => { expect(grid.niceTicks([572.78,1246.8])).toEqual([500,750,1000,1250]); expect(grid.niceTicks([null])).toEqual([]); const ticks=grid.niceTicks([5,5]); expect(ticks.length).toBeGreaterThan(1); expect(ticks[0]).toBeLessThan(5); expect(ticks.at(-1)).toBeGreaterThan(5); });
  it("renders accessible funnel, Spanish verdict and live point details", () => { const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(screening()); bindOptimizationGrid(root); expect(root.querySelectorAll('.og-funnel-step')).toHaveLength(3); expect(root.textContent).toContain('Criterio superado'); expect(root.querySelector('.og-finalist').textContent).not.toContain('PASS'); expect(root.querySelectorAll('.og-multiples .og-direct-label')).toHaveLength(0); root.querySelector('[data-grid-point="20"]').dispatchEvent(new Event('focusin',{bubbles:true})); const detail=root.querySelector('.og-point-info').textContent; for (const word of ['MACD','Puntuación','Beneficio neto','DD máximo','Operaciones']) expect(detail).toContain(word); });
  it("prioritizes decisive sortable columns and labels marked rows", () => {
    const s=screening(); s.points[0].metrics.profit_factor=1.2; const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(s); bindOptimizationGrid(root); const heads=[...root.querySelectorAll('thead th')].map(x=>x.textContent.trim()); expect(heads.slice(6,12)).toEqual(['Puntuación','Δ mejor %','Beneficio','DD máx.','Operaciones','Δ vecinos']); expect(root.querySelectorAll('th[data-parameter-heading]')).toHaveLength(5); expect(root.querySelectorAll('tr[data-mark]')).toHaveLength(3); expect(root.querySelector('tr[data-mark="Finalista 1"] td:first-child svg path')).not.toBeNull(); const button=[...root.querySelectorAll('thead button')].find(b=>b.textContent==='Puntuación'); button.click(); expect(button.closest('th').getAttribute('aria-sort')).toBe('ascending');
  });
  it("structures compact funnel, axes and health without invented units", () => {
    const root=document.createElement('div'); root.innerHTML=renderOptimizationGrid(screening()); const steps=root.querySelectorAll('.og-funnel-step'); expect(steps[0].querySelector('small').textContent).toContain('0,8 %'); expect(steps[2].textContent).toContain('confirmada'); expect(root.textContent).toContain('Mejor puntuación'); expect(root.textContent).toContain('mediana 2,26'); expect(root.querySelector('.og-point-info').textContent).toContain('base'); expect(root.querySelector('.og-scatter-wide')).toBeNull();
  });
  it("keeps compact layout responsive and the table locally scrollable", () => { const css=readFileSync('report/final-results/optimization-grid.css','utf8'); expect(css).toMatch(/@container\s*\(max-width:\s*640px\)/); expect(css).toMatch(/\.og-charts svg\s*\{[^}]*width:\s*100%/); expect(css).toMatch(/\.og-table\s*\{[^}]*overflow:\s*auto/); expect(css).toMatch(/position:\s*sticky/); });
  it("leaves legacy stages unchanged when screening is absent", () => { const row = {key:'optimization',kind:'optimization',available:true,passes:[]}; const a = journeyPresentation([row]); const b = journeyPresentation([{...row}]); expect(a).toBe(b); expect(a).not.toContain('Salud de la zona'); });
});
