import {readFileSync} from 'node:fs';
import {describe,it,expect} from 'vitest';
import {JSDOM} from 'jsdom';
import {journeyPresentation,bindSortableTables,bindHeatmapNavigation} from './presentation.mjs';
import {deltaReading} from './comparability.mjs';
const mount=rows=>{const e=document.createElement('div');e.innerHTML=journeyPresentation(rows);return e;};
const sens=values=>({key:'sensitivity',available:true,baseline_net_profit:10,grid_points_json:{value:values.map((_,index)=>({index,offset:index,params:{p:index}}))},grid_metrics_json:{value:values.map((net_profit,index)=>({index,net_profit}))}});
describe('independent slice 2 probes',()=>{
 it('S20: exact-value stable sorting, null last in both directions, original restoration',()=>{
 const row=sens([0.30000000000000004,null,0.3,-0,0.3]);const before=JSON.stringify(row);const e=mount([row]);bindSortableTables(e);const b=[...e.querySelectorAll('thead button')].find(x=>x.textContent==='Beneficio neto');const ids=()=>[...e.querySelectorAll('.sensitivity-point-table tbody tr')].map(x=>Number(x.dataset.pointIndex));
 b.click();expect(ids()).toEqual([3,2,4,0,1]);b.click();expect(ids()).toEqual([0,2,4,3,1]);b.click();expect(ids()).toEqual([0,1,2,3,4]);expect(JSON.stringify(row)).toBe(before);
 });
 it('S25: all-null sensitivity slots remain unavailable while the evidenced baseline remains visible',()=>{
 const e=mount([sens([null,null])]);const cells=e.querySelectorAll('[data-matrix-field="net_profit"] [data-matrix-point]');expect(cells).toHaveLength(2);for(const cell of cells)expect(cell.textContent).toContain('No disponible');expect(e.querySelectorAll('.sensitivity-kpis > div')[1].textContent).toContain('10,00');
 });
 it('S21: undeclared directions stay neutral, including a positive risk delta',()=>{
 expect(deltaReading('max_drawdown',5)).toEqual({sign:'positive',judgment:null});expect(deltaReading('max_drawdown',5,{max_drawdown:'lower_is_better'})).toEqual({sign:'positive',judgment:'worse'});expect(deltaReading('profit_factor',0)).toEqual({sign:'zero',judgment:null});
 });
 it('S23/S36: mixed-state grid uses rendered extremes, one tab stop, safe text and unchanged input',()=>{
 const key='<script>alert(1)</script>';const pass={best_index:2,objective_name:'net_profit_over_max_drawdown',grid_points_json:{value:[0,1,2,3].map(index=>({index,params:{[key]:index%2,b:Math.floor(index/2)}}))},grid_metrics_json:{value:[{index:0,net_profit:-1},{index:1,net_profit:0},{index:2,net_profit:4},{index:3}]},scores_json:{value:[null,null,2,null]}};const input=[{kind:'optimization',available:true,passes:[pass]}],before=JSON.stringify(input);const e=mount(input);expect(e.querySelector('script')).toBeNull();expect(e.textContent).toContain(key);expect(e.querySelector('[data-scale-min]').textContent).toBe('2 ×');expect(e.querySelector('[data-scale-max]').textContent).toBe('2 ×');expect(e.querySelectorAll('.heatmap-cell[tabindex="0"]')).toHaveLength(1);expect(e.querySelectorAll('[style]')).toHaveLength(0);bindHeatmapNavigation(e);expect(e.querySelector('[data-magnitude]').style.getPropertyValue('--magnitude')).toBe('1');expect(JSON.stringify(input)).toBe(before);
 });
 it('S28/S37: actual small-label ink passes at the maximum rendered score tint in both layouts',()=>{
 const css=readFileSync('report/final-results/page.css','utf8');const rgb=h=>{h=h.slice(1);if(h.length===3)h=[...h].map(c=>c+c).join('');return[0,2,4].map(i=>parseInt(h.slice(i,i+2),16)/255);};const lum=a=>a.reduce((s,x,i)=>s+(x<=.04045?x/12.92:((x+.055)/1.055)**2.4)*[.2126,.7152,.0722][i],0);const ratio=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
 for(const theme of ['dark','light'])for(const grid of [false,true]){const points=Array.from({length:4},(_,index)=>({index,params:grid?{a:index%2,b:Math.floor(index/2)}:{a:index}}));const html=journeyPresentation([{kind:'optimization',available:true,passes:[{best_index:3,grid_points_json:{value:points},grid_metrics_json:{value:points.map(p=>({index:p.index,net_profit:10}))},scores_json:{value:[1,2,3,4]}}]}]);const dom=new JSDOM(`<html data-theme="${theme}"><head><style>${css}</style></head><body>${html}</body></html>`);const w=dom.window,root=w.getComputedStyle(w.document.documentElement),selected=w.document.querySelector('[data-selected="true"]');const mix=rgb(root.getPropertyValue('--paper').trim()).map((c,i)=>c*.72+rgb(root.getPropertyValue('--scored-hue').trim())[i]*.28);const label=selected.querySelector(grid?'.cell-figures > span':'small');let ink=w.getComputedStyle(label).color;ink=ink.replace(/var\((--[^)]+)\)/g,(_,token)=>root.getPropertyValue(token).trim());expect(ratio(rgb(ink),mix),`${theme}/${grid?'grid':'list'}`).toBeGreaterThanOrEqual(4.5);}
 });
});
