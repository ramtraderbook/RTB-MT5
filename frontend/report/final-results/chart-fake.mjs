// Recording stand-in for the Lightweight Charts exports, injected through
// `configureCharts()`. jsdom has no canvas, so the real library cannot run in unit
// tests; this fake records every call the renderer makes so tests can assert on the
// chart composition instead of on pixels. It is test support, not a served asset.

export function createFakeCharts({ failOnCreate = false } = {}) {
  const charts = [];
  const AreaSeries = { kind: "Area" };
  const LineSeries = { kind: "Line" };
  const LineStyle = { Solid: 0, Dotted: 1, Dashed: 2, LargeDashed: 3, SparseDotted: 4 };

  function fakeSeries(chart, type, options, paneIndex) {
    const series = {
      type, options: { ...options }, paneIndex, data: [], setDataCalls: 0, optionCalls: [], priceLines: [], primitives: [], markers: null,
      setData(data) { series.data = data; series.setDataCalls += 1; },
      applyOptions(next) { series.optionCalls.push(next); series.options = { ...series.options, ...next }; },
      createPriceLine(lineOptions) {
        const line = { options: { ...lineOptions }, optionCalls: [], applyOptions(next) { line.optionCalls.push(next); line.options = { ...line.options, ...next }; } };
        series.priceLines.push(line);
        return line;
      },
      attachPrimitive(primitive) {
        series.primitives.push(primitive);
        primitive.attached?.({ chart, series, requestUpdate() { primitive.updates = (primitive.updates || 0) + 1; } });
      },
      priceScale() { return series.scale; },
      priceToCoordinate: () => null,
      scale: { optionCalls: [], applyOptions(next) { series.scale.optionCalls.push(next); } },
    };
    return series;
  }

  function createChart(container, options) {
    if (failOnCreate) throw new Error("canvas is not available");
    const chart = {
      container, options, optionCalls: [], series: [], paneList: [], removed: false,
      crosshairHandlers: [], clickHandlers: [], sizeHandlers: [], crosshairCalls: [], clearedCrosshair: 0, fitCalls: 0, priceScaleCalls: [],
      applyOptions(next) { chart.optionCalls.push(next); },
      addSeries(type, seriesOptions, paneIndex = 0) {
        while (chart.paneList.length <= paneIndex) {
          const pane = { height: null, stretch: null, setHeight(value) { pane.height = value; }, setStretchFactor(value) { pane.stretch = value; } };
          chart.paneList.push(pane);
        }
        const series = fakeSeries(chart, type, seriesOptions, paneIndex);
        chart.series.push(series);
        return series;
      },
      panes: () => chart.paneList,
      priceScale: (id, paneIndex = 0) => ({ applyOptions(options) { chart.priceScaleCalls.push({ id, paneIndex, options }); } }),
      timeScale: () => ({
        fitContent() { chart.fitCalls += 1; },
        subscribeSizeChange(handler) { chart.sizeHandlers.push(handler); },
        unsubscribeSizeChange() {},
        applyOptions() {},
        timeToCoordinate: () => null,
      }),
      subscribeCrosshairMove(handler) { chart.crosshairHandlers.push(handler); },
      unsubscribeCrosshairMove() {},
      subscribeClick(handler) { chart.clickHandlers.push(handler); },
      unsubscribeClick() {},
      setCrosshairPosition(price, time, series) { chart.crosshairCalls.push({ price, time, series }); },
      clearCrosshairPosition() { chart.clearedCrosshair += 1; },
      remove() { chart.removed = true; },
      // Test drivers: what the library would report to the subscribers.
      moveCrosshair(time, point = { x: 40, y: 20 }) { chart.crosshairHandlers.forEach((handler) => handler(time === undefined ? { seriesData: new Map() } : { time, point, seriesData: new Map() })); },
      click(time, point = { x: 40, y: 20 }) { chart.clickHandlers.forEach((handler) => handler(time === undefined ? { seriesData: new Map() } : { time, point, seriesData: new Map() })); },
    };
    charts.push(chart);
    return chart;
  }

  const markers = [];
  function createSeriesMarkers(series, list) {
    const plugin = { series, list, setCalls: [], setMarkers(next) { plugin.setCalls.push(next); plugin.list = next; series.markers = next; } };
    series.markers = list;
    markers.push(plugin);
    return plugin;
  }

  return { api: { createChart, AreaSeries, LineSeries, LineStyle, createSeriesMarkers }, charts, markers, AreaSeries, LineSeries, LineStyle };
}

// Theme tokens as the page stylesheet would declare them: plain hex literals, set on
// the document element so `getComputedStyle` reads them like the real page does.
export const FAKE_TOKENS = {
  dark: { "--balance": "#00a8a8", "--comparison": "#9c72de", "--drawdown": "#da6f54", "--axis": "#aebccc", "--heading": "#f1f4f8", "--grid": "#354658", "--muted": "#bcc7d2", "--text": "#e3ebf3", "--paper": "#142131" },
  light: { "--balance": "#00866e", "--comparison": "#7a4aba", "--drawdown": "#c13e2e", "--axis": "#636f7b", "--heading": "#142c42", "--grid": "#deddd9", "--muted": "#506070", "--text": "#303b48", "--paper": "#ffffff" },
};

export function applyFakeTokens(document, theme = "dark") {
  document.documentElement.setAttribute("data-theme", theme);
  for (const [name, value] of Object.entries(FAKE_TOKENS[theme])) document.documentElement.style.setProperty(name, value);
}
