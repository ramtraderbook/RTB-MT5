import { it, expect } from 'vitest';
import { JSDOM } from 'jsdom';
import { configureCharts, renderCombinedChart } from './charts.mjs';
import { createFakeCharts, applyFakeTokens } from './chart-fake.mjs';

// S39 + S1/S16: shuffled input, exact ties, subsecond ties, zero and missing values.
it('retains every finite measurement and shares one total order with phase readout', () => {
  const dom = new JSDOM('<main><div id="host"></div></main>');
  const old = globalThis.document;
  globalThis.document = dom.window.document;
  const fake = createFakeCharts();
  configureCharts(fake.api);
  try {
    applyFakeTokens(document);
    const point = (time_utc, balance, drawdown) => ({time_utc, balance, drawdown});
    const run = (label, samples) => ({label, balance:{available:true,samples}});
    const tie = '2020-01-01T12:30:00.100Z';
    const left = run('IS', [
      point('2020-01-01T12:30:00.900Z', 0, null),
      point(tie, 103, -7), point(tie, null, -31),
    ]);
    const right = run('OOS', [
      point('2025-07-01T00:00:00Z', 98, -5), point(tie, 101, 0),
    ]);
    const before = JSON.stringify([left,right]);
    const host = document.querySelector('#host');
    renderCombinedChart(host, left, right, {
      reportedCalendar:false, clockLabel:'UTC', dateFormatter:t=>`real:${t}`,
    });
    const chart = fake.charts[0];
    expect(chart.series.map(s=>s.data)).toEqual([
      [{time:1,value:103},{time:2},{time:4,value:0}],
      [{time:3,value:101},{time:5,value:98}],
      [{time:1,value:-7},{time:2,value:-31},{time:4}],
      [{time:3,value:0},{time:5,value:-5}],
    ]);
    expect(fake.markers[0].list[0]).toMatchObject({time:3,text:'Inicio OOS'});
    const frame=host.querySelector('.chart-frame'), output=host.querySelector('output');
    const expected=[['IS',tie],['IS',tie],['OOS',tie],['IS',left.balance.samples[0].time_utc],['OOS',right.balance.samples[0].time_utc]];
    expected.forEach(([phase,time],i)=>{
      frame.dispatchEvent(new dom.window.KeyboardEvent('keydown',{key:i?'ArrowRight':'Home'}));
      expect(output.dataset.sampleTime).toBe(time);
      expect(output.textContent.startsWith(`${phase} ·`)).toBe(true);
      chart.moveCrosshair(i+1);
      expect(output.textContent.startsWith(`${phase} ·`)).toBe(true);
      expect(chart.options.timeScale.tickMarkFormatter(i+1)).toBe(`real:${time} ${time.slice(11, 16)}`);
      expect(chart.options.localization.timeFormatter(i+1)).toBe(`real:${time} · ${time} UTC`);
    });
    expect(JSON.stringify([left,right])).toBe(before);
  } finally {
    configureCharts(null); globalThis.document=old; dom.window.close();
  }
});
