import { formatDisplayNumber, formatParameterNumber } from './format.mjs';
import { escapeHtml as e, parameterLabel, sortHead, result } from './presentation.mjs';

const finite = Number.isFinite;
const fmt = value => finite(value) ? formatDisplayNumber(value) : 'No disponible';
const emptyInfo = '<p>Enfoque o señale un punto para comparar sus parámetros con la base y las finalistas. Use ← → para recorrer los puntos</p>';
const pointsOf = s => Array.isArray(s?.points) ? s.points : [];
const axesOf = s => Array.isArray(s?.plan?.axes) ? s.plan.axes.filter(a => a && typeof a.name === 'string') : [];
const measured = p => p.status === 'PASS';
const coverage = (p,total) => p>0 && p/total*100<0.01 ? '< 0,01 %' : `${fmt(p/total*100)} %`;
export function median(values) { const a = values.filter(finite).sort((x,y) => x-y); const n = a.length; return n ? (n % 2 ? a[(n-1)/2] : (a[n/2-1]+a[n/2])/2) : null; }
export function rankPoints(points) { return new Map(points.filter(p => finite(p.objective)).slice().sort((a,b) => b.objective-a.objective || a.ordinal-b.ordinal).map((p,i) => [p.ordinal,i+1])); }
export function observationRange(s) { const counts = axesOf(s).flatMap(a => (Array.isArray(a.values) ? a.values : []).map(v => pointsOf(s).filter(p => measured(p) && p.parameters?.[a.name] === v).length)); return counts.length ? {min:Math.min(...counts),max:Math.max(...counts)} : null; }
export function healthFacts(s) { const p = pointsOf(s).filter(measured), scores = p.map(x=>x.objective).filter(finite), trades = p.map(x=>x.total_trades).filter(finite), profits = p.filter(x=>finite(x.net_profit)); return { measured:p.length, profitable:profits.length ? profits.filter(x=>x.net_profit>0).length : null, profitObserved:profits.length, best:scores.length ? Math.max(...scores) : null, median:median(scores), minTrades:trades.length ? Math.min(...trades) : null }; }
function unsampledText(s,p) { const total=s.plan?.possible_combinations, planned=s.plan?.planned_points; if(!Number.isSafeInteger(total) || !Number.isSafeInteger(planned) || planned<p || planned>total) return ''; const missing=planned-p; return `${fmt(total-planned)} combinaciones no muestreadas${missing ? ` · ${fmt(missing)} planificada${missing===1?'':'s'} sin resultado` : ''}`; }
export function funnelText(s) { const plan=s.plan || {}, p=pointsOf(s).filter(measured).length, total=plan.possible_combinations, segments=[]; if(finite(total)) segments.push(`${fmt(total)} combinaciones posibles`); const selection=plan.selection === 'sampled' ? 'muestra al azar' : ['full','complete','grid'].includes(plan.selection) ? 'grilla completa' : null; const pct=finite(total) && total>0 ? coverage(p,total) : null; segments.push(`${fmt(p)} medidas${selection || pct ? ` (${[selection,pct].filter(Boolean).join(', ')})` : ''}`); if(s.selection?.recorded!==false && Array.isArray(s.finalists)) segments.push(`${s.finalists.length} finalista${s.finalists.length===1?'':'s'}`); const reval=Array.isArray(s.revalidation) ? s.revalidation.filter(r=>r.available !== false && r.verdict === 'PASS') : []; if(s.selection?.recorded!==false && reval.length) segments.push(`${reval.length} confirmada${reval.length===1?'':'s'} en Model4${finite(reval[0].model1_objective) && finite(reval[0].model4_objective) ? ` (${fmt(reval[0].model1_objective)} → ${fmt(reval[0].model4_objective)})` : ''}`); return `${segments.join(' → ')}${finite(total) ? `. ${fmt(p)} medidas de ${fmt(total)} posibles${unsampledText(s,p) ? `; ${unsampledText(s,p)}` : ''}.` : ''}`; }
const EXTRA_LABELS = {profit_factor:'Factor de beneficio',max_drawdown_percent:'DD máx. %',expected_payoff:'Esperanza',max_stagnation_days:'Estancamiento (días)'};
export function extraMetrics(points) { return [...new Set(points.flatMap(p=>Object.entries(p.metrics || {}).filter(([,v])=>finite(v)).map(([k])=>k)))].sort((a,b)=>Object.keys(EXTRA_LABELS).indexOf(a)-Object.keys(EXTRA_LABELS).indexOf(b)); }
const label = (p, finalists) => { const f=finalists.find(x=>x.ordinal===p.ordinal); return f ? `Finalista ${f.shortlist_position}` : p.isBaseline ? 'Base' : ''; };
const paramValue = value => typeof value === 'number' ? (finite(value) ? formatParameterNumber(value) : 'No disponible') : value == null ? 'No disponible' : typeof value === 'object' ? JSON.stringify(value) : String(value);
function pointInfo(p, axes, finalists, currency) { return `${label(p,finalists) || 'Configuración'} número ${p.ordinal}. Puntuación: ${fmt(p.objective)}. Beneficio neto: ${fmt(p.net_profit)} ${currency}. DD máximo: ${fmt(p.max_drawdown)} ${currency}. Operaciones: ${fmt(p.total_trades)}. Parámetros: ${axes.map(a=>`${parameterLabel(a.name)}: ${paramValue(p.parameters?.[a.name])}`).join(', ')}.`; }
const overlap = (a,b) => a.x < b.x+b.width && a.x+a.width > b.x && a.y < b.y+b.height && a.y+a.height > b.y;
export function placeLabels(points, finalists, bounds) {
  const occupied=points.map(p=>({x:p.x-7,y:p.y-7,width:14,height:14})), placed=[];
  for(const p of points.filter(p=>label(p,finalists))) {
    const text=label(p,finalists), width=text.length*6.4+4, height=14;
    let found=null;
    for(const distance of [10,20,32,48,68,95,130,180,240,320]) {
      const candidates=[[p.x+distance,p.y-height/2],[p.x-distance-width,p.y-height/2],[p.x-width/2,p.y-distance-height],[p.x-width/2,p.y+distance]];
      found=candidates.map(([x,y])=>({x,y,width,height,point:p,text})).find(b=>b.x>=bounds.left && b.y>=bounds.top && b.x+b.width<=bounds.right && b.y+b.height<=bounds.bottom && ![...occupied,...placed].some(o=>overlap(b,o)));
      if(found) break;
    }
    if(found) placed.push(found);
  }
  return placed;
}
export function niceTicks(values, desired=4) {
  const valid=values.filter(finite); if(!valid.length) return [];
  let low=Math.min(...valid), high=Math.max(...valid);
  if(low===high) { const delta=Math.abs(low)*0.25 || 1; low-=delta; high+=delta; }
  const raw=(high-low)/(desired-1), magnitude=10**Math.floor(Math.log10(raw)), fraction=raw/magnitude;
  const step=(fraction<=1?1:fraction<=2?2:fraction<=2.5?2.5:fraction<=5?5:10)*magnitude;
  const first=Math.floor(low/step), last=Math.ceil(high/step);
  return Array.from({length:last-first+1},(_,i)=>Number(((first+i)*step).toPrecision(12)));
}
function mark(p,x,y,axes,finalists, first=false, currency='divisa no documentada') {
  const markLabel=label(p,finalists), title=pointInfo(p,axes,finalists,currency), kind=markLabel === 'Finalista 1'?'finalist-one':markLabel === 'Finalista 2'?'finalist-two':markLabel === 'Base'?'baseline':'ordinary';
  const attrs=`class="og-point og-${kind}" data-grid-point="${e(p.ordinal)}" tabindex="${first ? 0 : -1}" role="img" aria-label="${e(title)}" data-detail="${e(JSON.stringify({title:markLabel || 'Configuración',ordinal:p.ordinal,parameters:axes.map(a=>[parameterLabel(a.name),paramValue(p.parameters?.[a.name])]),score:fmt(p.objective),profit:`${fmt(p.net_profit)} ${currency}`,drawdown:`${fmt(p.max_drawdown)} ${currency}`,trades:fmt(p.total_trades),extras:extraMetrics([p]).map(k=>[EXTRA_LABELS[k]||parameterLabel(k),fmt(p.metrics[k])])}))}"`;
  const base=p.isBaseline && kind!=='baseline' ? `<rect ${`class="og-point og-baseline" data-grid-point="${e(p.ordinal)}" aria-hidden="true"`} x="${x-8}" y="${y-8}" width="16" height="16"/>` : '';
  const shape=kind==='finalist-one' ? `<path d="M ${x} ${y-6} l 6 11 h -12 Z"/>` : kind==='finalist-two' ? `<path d="M ${x} ${y-6} l 6 6 -6 6 -6 -6 Z"/>` : kind==='baseline' ? `<rect x="${x-5}" y="${y-5}" width="10" height="10"/>` : `<circle class="og-hit" cx="${x}" cy="${y}" r="9"/><circle class="og-dot" cx="${x}" cy="${y}" r="3"/>`;
  return `${base}<g ${attrs}><circle class="og-focus-halo" cx="${x}" cy="${y}" r="11"/>${shape}<title>${e(title)}</title></g>`;
}
function scale(values, start, end) { const lo=Math.min(...values), hi=Math.max(...values); return v => lo===hi ? (start+end)/2 : start+(v-lo)/(hi-lo)*(end-start); }
function scatter(points, axes, finalists, currency, narrow=false) {
  const valid=points.filter(p=>finite(p.net_profit)&&finite(p.max_drawdown)); if(!valid.length) return '<p>No hay datos comparables disponibles.</p>';
  valid.sort((a,b)=>a.max_drawdown-b.max_drawdown || a.net_profit-b.net_profit || a.ordinal-b.ordinal);
  const right=narrow?290:620, bottom=narrow?200:220, width=narrow?320:700, height=narrow?240:270;
  const xt=niceTicks(valid.map(p=>p.max_drawdown)), yt=niceTicks(valid.map(p=>p.net_profit)), x=scale(xt,65,right), y=scale(yt,bottom,32);
  const positioned=valid.map(p=>({...p,x:x(p.max_drawdown),y:y(p.net_profit)}));
  const labels=narrow ? [] : placeLabels(positioned,finalists,{left:65,top:15,right:690,bottom:235});
  const unit=` (${currency})`;
  return `<svg class="${narrow ? 'og-scatter-narrow' : 'og-scatter-wide'}" viewBox="0 0 ${width} ${height}" role="group" aria-label="${e(`Beneficio neto frente a DD máximo${unit}`)}"><text x="65" y="13">${e(`Beneficio neto${unit}`)}</text><text x="${(65+right)/2}" y="${height-5}" text-anchor="middle">${e(`DD máx.${unit}`)}</text>${yt.map(v=>`<line class="og-gridline" x1="65" y1="${y(v)}" x2="${right}" y2="${y(v)}"/><text x="59" y="${y(v)+4}" text-anchor="end">${e(fmt(v))}</text>`).join('')}${xt.map(v=>`<line class="og-gridline" x1="${x(v)}" y1="32" x2="${x(v)}" y2="${bottom}"/><text x="${x(v)}" y="${bottom+20}" text-anchor="middle">${e(fmt(v))}</text>`).join('')}${positioned.map((p,i)=>mark(p,p.x,p.y,axes,finalists,i===0,currency)).join('')}${labels.map(b=>`<line class="og-leader" x1="${b.point.x}" y1="${b.point.y}" x2="${Math.max(b.x,Math.min(b.point.x,b.x+b.width))}" y2="${Math.max(b.y,Math.min(b.point.y,b.y+b.height))}"/><text class="og-direct-label" x="${b.x+2}" y="${b.y+11}">${e(b.text)}</text>`).join('')}</svg>`;
}
function multiples(points, axes, finalists, currency) {
  const ticks=niceTicks(points.map(p=>p.objective),3), y=ticks.length ? scale(ticks,100,20) : null;
  return axes.map(a=>{ const valid=points.filter(p=>finite(p.objective) && p.parameters?.[a.name]!=null), levels=(Array.isArray(a.values)?[...a.values]:[...new Set(valid.map(p=>p.parameters[a.name]))]).sort((a,b)=>typeof a==='number' && typeof b==='number' ? a-b : String(a).localeCompare(String(b))), name=parameterLabel(a.name);
    if(!levels.length) return `<section><h4 title="${e(name)}">${e(name)}</h4><p>No disponible</p></section>`;
    if(!valid.length) return `<section><h4 title="${e(name)}">${e(name)}</h4>${levels.map(v=>`<p>${e(paramValue(v))}: sin datos</p>`).join('')}</section>`;
    valid.sort((p,q)=>levels.indexOf(p.parameters[a.name])-levels.indexOf(q.parameters[a.name]) || p.objective-q.objective || p.ordinal-q.ordinal);
    const x=i=>30+(levels.length===1?80:i*160/(levels.length-1));
    const medians=levels.map(v=>median(valid.filter(p=>p.parameters[a.name]===v).map(p=>p.objective)));
    const segments=[]; let segment=[]; medians.forEach((m,i)=>{ if(m===null) { if(segment.length) segments.push(segment); segment=[]; } else segment.push(`${x(i)},${y(m)}`); }); if(segment.length) segments.push(segment);
    return `<section><h4 title="${e(name)}">${e(name)}</h4><svg viewBox="0 0 230 140" role="group" aria-label="${e(name)}: puntuación por nivel">${ticks.map(v=>`<line class="og-gridline" x1="30" x2="195" y1="${y(v)}" y2="${y(v)}"/><text x="25" y="${y(v)+3}" text-anchor="end">${e(fmt(v))}</text>`).join('')}${segments.map(segment=>`<polyline class="og-median" points="${segment.join(' ')}"/>`).join('')}${levels.map((v,i)=>`<text x="${x(i)}" y="125" text-anchor="middle">${e(paramValue(v))}</text>${medians[i]===null?`<text x="${x(i)}" y="112" text-anchor="middle">sin datos</text>`:''}${valid.filter(p=>p.parameters[a.name]===v).map((p,j)=>mark(p,x(i)+(j%5-2)*3,y(p.objective),axes,finalists,p===valid[0],currency)).join('')}`).join('')}</svg></section>`;
  }).join('');
}
function funnel(s) {
  const p=pointsOf(s).filter(measured).length, total=s.plan?.possible_combinations, selection=s.plan?.selection === 'sampled'?'muestra al azar':['full','complete','grid'].includes(s.plan?.selection)?'grilla completa':null, reval=(s.revalidation||[]).filter(r=>r.available!==false && r.verdict==='PASS');
  const steps=[]; if(finite(total)) steps.push([fmt(total),'combinaciones posibles',null]);
  const pct=finite(total)&&total>0?coverage(p,total):null;
  steps.push([fmt(p),'medidas',[selection,pct].filter(Boolean).join(' · ')]);
  if(s.selection?.recorded!==false && Array.isArray(s.finalists)) steps.push([fmt(s.finalists.length),`finalista${s.finalists.length===1?'':'s'}`,null]);
  if(s.selection?.recorded!==false && reval.length) steps.push([fmt(reval.length),`confirmada${reval.length===1?'':'s'} en Model4`,finite(reval[0].model1_objective)&&finite(reval[0].model4_objective)?`${fmt(reval[0].model1_objective)} → ${fmt(reval[0].model4_objective)}`:null]);
  return `<div class="og-funnel"><ol class="og-funnel-steps" aria-label="${e(funnelText(s))}">${steps.map(([number,caption,detail],i)=>`<li class="og-funnel-step">${i?'<span class="og-arrow" aria-hidden="true">→</span>':''}<strong>${e(number)} </strong><span>${e(caption)}</span>${detail?`<small>${e(detail)}</small>`:''}</li>`).join('')}</ol>${finite(s.plan?.planned_points) && s.plan.planned_points>p ? `<p>${e(fmt(p))} medidas de ${e(fmt(s.plan.planned_points))} planificadas · ${e(fmt(s.plan.planned_points-p))} sin resultado</p>` : ''}${finite(total)?`<p>${e(fmt(p))} medidas de ${e(fmt(total))} posibles${unsampledText(s,p) ? `; ${e(unsampledText(s,p))}` : ''}.</p>`:''}</div>`;
}
function legend(points, finalists) { const shown=points.filter(p=>finite(p.net_profit)&&finite(p.max_drawdown)||finite(p.objective)); return `<ul class="og-legend" aria-label="Leyenda">${shown.some(p=>finalists.some(f=>f.ordinal===p.ordinal && f.shortlist_position===1))?'<li><svg viewBox="0 0 20 20" aria-hidden="true"><path class="og-point og-finalist-one" d="M 10 4 l 6 11 h -12 Z"/></svg>Finalista 1</li>':''}${shown.some(p=>finalists.some(f=>f.ordinal===p.ordinal && f.shortlist_position===2))?'<li><svg viewBox="0 0 20 20" aria-hidden="true"><path class="og-point og-finalist-two" d="M 10 4 l 6 6 -6 6 -6 -6 Z"/></svg>Finalista 2</li>':''}${shown.some(p=>p.isBaseline)?'<li><svg viewBox="0 0 20 20" aria-hidden="true"><rect class="og-point og-baseline" x="5" y="5" width="10" height="10"/></svg>Base</li>':''}${shown.some(p=>!label(p,finalists))?'<li><svg viewBox="0 0 20 20" aria-hidden="true"><circle class="og-point og-ordinary" cx="10" cy="10" r="3"/></svg>Configuración medida</li>':''}</ul>`; }
function cell(value, numeric=false, money=false) { const raw=typeof value==='number' && finite(value) || typeof value==='string' && value!==''; return `<td${numeric?' class="og-number"':''}${raw ? ` data-sort-value="${e(value)}"` : ''}>${e(money ? fmt(value) : paramValue(value))}</td>`; }
function tableMark(p,finalists) {
  const name=label(p,finalists), kind=name==='Finalista 1'?'finalist-one':name==='Finalista 2'?'finalist-two':name==='Base'?'baseline':null;
  const shape=kind==='finalist-one'?'<path d="M 10 4 l 6 11 h -12 Z"/>':kind==='finalist-two'?'<path d="M 10 4 l 6 6 -6 6 -6 -6 Z"/>':kind==='baseline'?'<rect x="5" y="5" width="10" height="10"/>':'';
  return `<td class="og-mark" data-sort-value="${e(name)}">${kind?`<svg class="og-point og-${kind}" viewBox="0 0 20 20" aria-hidden="true">${shape}</svg><span class="og-mark-label" title="${e(name)}">${e(name)}</span>`: '—'}</td>`;
}
export function renderOptimizationGrid(s, currency = s?.currency) {
  currency = typeof currency === 'string' && currency.trim() ? currency.trim() : 'divisa no documentada';
  if(!s || s.available===false) return '<p class="unavailable">Evidencia de optimización no disponible.</p>';
  const points=pointsOf(s).map(p=>({...p,isBaseline:s.plan?.baseline_ordinal!=null && p.ordinal===s.plan.baseline_ordinal})), axes=axesOf(s), finalists=s.selection?.recorded!==false && Array.isArray(s.finalists)?s.finalists:[], ranks=rankPoints(points), health=healthFacts(s), range=observationRange(s), extras=extraMetrics(points);
  const ordered=[...points].sort((a,b)=>(ranks.get(a.ordinal)??Infinity)-(ranks.get(b.ordinal)??Infinity)||a.ordinal-b.ordinal);
  const fixedKeys=[...new Set(points.flatMap(p=>Object.keys(p.parameters||{})))].filter(k=>!axes.some(a=>a.name===k));
  const fixed=fixedKeys.map(k=>[k,[...new Set(points.map(p=>p.parameters?.[k]))]]).filter(([,v])=>v.length===1);
  const cards=finalists.map(f=>{
    const p=points.find(p=>p.ordinal===f.ordinal), r=(s.revalidation||[]).find(r=>r.shortlist_position===f.shortlist_position);
    const verdict=r ? (r.available===false ? 'No disponible' : r.verdict==='PASS' ? result(true) : r.verdict==='FAIL' ? result(false) : r.verdict==='INCONCLUSIVE' ? 'No concluyente' : result(null)) : 'no medida en Model4';
    const comparison=r && r.available!==false && finite(r.model1_objective) && finite(r.model4_objective) ? ` · ${fmt(r.model1_objective)} → ${fmt(r.model4_objective)}` : '';
    return `<article class="og-finalist"><h4>Finalista ${e(f.shortlist_position)}</h4><dl><div><dt>N.º de configuración</dt><dd>${e(f.ordinal)}</dd></div><div><dt>Puesto</dt><dd>${e(fmt(ranks.get(f.ordinal)))} de ${e(fmt(health.measured))}</dd></div><div><dt>Puntuación Model1</dt><dd>${e(fmt(p?.objective))}</dd></div><div><dt>Model4</dt><dd>${e(verdict+comparison)}</dd></div></dl>${s.selection?.plateau_version==='zone-median-v2' ? (f.shortlist_position===1 ? '<p>Elegida por la mejor mediana de su zona (radio 0,5), priorizando configuraciones con vecinos</p>' : f.shortlist_position===2 ? '<p>La más distinta a la finalista 1 entre las que alcanzan el 50 % de su puntuación</p>' : '') : (f.shortlist_position===2 && (!s.selection?.plateau_version || s.selection.plateau_version==='plateau-v1') && s.selection?.diversity_version==='normalized-farthest-v1' ? '<p>Elegida por ser la más distinta a la finalista 1</p>' : '')}</article>`;
  }).join('');
  const headings=['Puesto','Marca','Puntuación','Beneficio neto','DD máx.','Operaciones',...extras.map(k=>EXTRA_LABELS[k]||parameterLabel(k))];
  const profitNote=health.profitObserved !== health.measured ? ` (${fmt(health.profitObserved)} con beneficio conocido)` : '';
  const nonSelectable=points.filter(p=>measured(p) && p.selectable===false).length;
  return `<div class="optimization-grid">${funnel(s)}<section><h3>Salud de la zona</h3><p>La salud de la zona es informativa, no es un filtro.</p><div class="og-facts"><div><span>Con beneficio</span><strong>${e(fmt(health.profitable))} de ${e(fmt(health.measured))}</strong><small>${e(profitNote)}</small></div><div><span>Mejor puntuación</span><strong>${e(fmt(health.best))}</strong><small>mediana ${e(fmt(health.median))}</small></div><div><span>Mínimo de operaciones</span><strong>${e(fmt(health.minTrades))}</strong><small>Exigido ${e(fmt(s.plan?.minimum_trades_per_point))}</small></div></div>${nonSelectable ? `<p>${e(fmt(nonSelectable))} no seleccionables: sin resultado positivo o por debajo del mínimo de operaciones</p>` : ''}</section>${legend(points,finalists)}<div class="og-charts"><section><h3>¿Cuánto se ganó y cuánto se arriesgó?</h3>${scatter(points,axes,finalists,currency)}${scatter(points,axes,finalists,currency,true)}</section><section><h3>¿La puntuación se sostiene al mover cada parámetro?</h3><div class="og-multiples">${multiples(points,axes,finalists,currency)}</div><p>La línea une la mediana de cada nivel: plana = meseta; diente aislado = pico</p>${range ? `<p>Entre ${e(fmt(range.min))} y ${e(fmt(range.max))} observaciones por nivel${range.min<30 ? ': lectura orientativa' : ''}</p>` : ''}</section></div><div class="og-point-info" aria-live="polite">${emptyInfo}</div><div class="og-finalists">${s.selection?.recorded===false ? '<p>Selección de finalistas no registrada</p>' : s.finalists === null ? '<p>Finalistas y revalidación no disponibles.</p>' : cards}</div><details><summary>Ver ${points.length===1?'la':'las'} ${e(fmt(points.length))} ${points.length===1?'configuración':'configuraciones'}</summary><p>Desplace la tabla horizontalmente para ver todas las columnas.</p><div class="data-table-wrap og-table" role="region" tabindex="0" aria-label="Tabla de configuraciones; desplazamiento horizontal disponible"><table class="data-table" data-sortable><caption>Configuraciones medidas y planificadas · importes: ${e(currency)}</caption><thead><tr>${headings.map((h,i)=>`${i===2 ? sortHead(e(h)).replace('aria-sort="none"','aria-sort="descending"') : sortHead(e(h))}</th>`).join('')}${axes.map(a=>`${sortHead(`<abbr title="${e(parameterLabel(a.name))}">${e(parameterLabel(a.name))}</abbr>`, ` data-parameter-heading="${e(a.name)}"`)}</th>`).join('')}</tr></thead><tbody>${ordered.map(p=>`<tr${label(p,finalists)?` data-mark="${e(label(p,finalists))}"`: ''}>${cell(ranks.get(p.ordinal),true)}${tableMark(p,finalists).replace('</td>', `${p.selectable===false ? '<span> No seleccionable</span>' : ''}${!measured(p) ? `<span> ${e(p.status === 'FAIL' ? 'Sin resultado válido' : 'Pendiente')}</span>` : ''}</td>`)}${[p.objective,p.net_profit,p.max_drawdown,p.total_trades,...extras.map(k=>p.metrics?.[k]),...axes.map(a=>p.parameters?.[a.name])].map((v,i)=>cell(v,true,i<4+extras.length)).join('')}</tr>`).join('')}</tbody></table></div></details><details><summary>Parámetros fijos</summary>${fixed.length?`<dl>${fixed.map(([k,v])=>`<dt>${e(parameterLabel(k))}</dt><dd>${e(paramValue(v[0]))}</dd>`).join('')}</dl>`:'<p>No disponibles.</p>'}</details>${extras.length?'':'<p>Factor de beneficio, DD %, esperanza y estancamiento no se conservan por punto en esta ejecución.</p>'}<p>Model1 es selección, no aprobación.</p></div>`;
}
export function nextPointIndex(index,key,count) {
  if (!count) return 0;
  if (key==='Home') return 0;
  if (key==='End') return count-1;
  if (key==='ArrowRight' || key==='ArrowDown') return Math.min(count-1,index+1);
  if (key==='ArrowLeft' || key==='ArrowUp') return Math.max(0,index-1);
  return index;
}
const bound = new WeakSet();
export function bindOptimizationGrid(root) {
  if(!root || bound.has(root)) return; bound.add(root);
  const states=new WeakMap();
  const stateFor=grid=>{ if(!states.has(grid)) states.set(grid,{focus:null,hover:null,selection:null}); return states.get(grid); };
  function render(grid, announce=true) {
    const state=stateFor(grid), mark=state.hover || state.selection || state.focus, info=grid.querySelector('.og-point-info');
    grid.querySelectorAll('[data-grid-point]').forEach(p=>p.classList.toggle('is-active',!!mark && p.dataset.gridPoint===mark.dataset.gridPoint));
    info.setAttribute('aria-live',announce?'polite':'off');
    if(!mark) { info.innerHTML=emptyInfo; return; }
    const data=JSON.parse(mark.dataset.detail), rows=[...data.parameters,['Puntuación',data.score],['Beneficio neto',data.profit],['DD máx.',data.drawdown],['Operaciones',data.trades],...data.extras];
    info.innerHTML=`<strong>${e(data.title)} #${e(data.ordinal)}</strong><dl>${rows.map(([k,v])=>`<div><dt>${e(k)}</dt><dd>${e(v)}</dd></div>`).join('')}</dl>`;
  }
  function target(event) { const mark=event.target.closest?.('[data-grid-point][tabindex]'); return mark && root.contains(mark) ? mark : null; }
  root.addEventListener('focusin',event=>{ const mark=target(event); if(!mark) return; const grid=mark.closest('.optimization-grid'), state=stateFor(grid); state.focus=mark; state.selection=null; mark.closest('svg').querySelectorAll('[data-grid-point][tabindex]').forEach(p=>p.setAttribute('tabindex',p===mark?'0':'-1')); render(grid); });
  root.addEventListener('focusout',event=>{ const mark=target(event); if(!mark) return; const grid=mark.closest('.optimization-grid'); stateFor(grid).focus=null; render(grid); });
  root.addEventListener('mouseover',event=>{ const mark=target(event); if(!mark) return; const grid=mark.closest('.optimization-grid'); stateFor(grid).hover=mark; render(grid,false); });
  root.addEventListener('mouseout',event=>{ const mark=target(event); if(!mark || mark.contains(event.relatedTarget)) return; const grid=mark.closest('.optimization-grid'); stateFor(grid).hover=null; render(grid,false); grid.querySelector('.og-point-info').setAttribute('aria-live','polite'); });
  root.addEventListener('click',event=>{ const mark=target(event); if(!mark) return; const grid=mark.closest('.optimization-grid'), state=stateFor(grid); state.selection=mark; state.hover=null; render(grid); });
  root.addEventListener('keydown',event=>{ const mark=target(event); if(!mark) return; if(event.key==='Escape') { event.preventDefault(); const grid=mark.closest('.optimization-grid'), state=stateFor(grid); state.selection=null; state.hover=null; render(grid); return; } if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End'].includes(event.key)) return; const marks=[...mark.closest('svg').querySelectorAll('[data-grid-point][tabindex]')]; event.preventDefault(); marks[nextPointIndex(marks.indexOf(mark),event.key,marks.length)].focus(); });
}
