import { describe, expect, it } from "vitest";
import { renderSummary } from "./summary.mjs";

const metric = (value) => ({ status: "available", value });
const run = (profit, count, sharpe, month, change) => ({
  available: true, metrics: { total_net_profit: profit, total_trades: count },
  trade_metrics: { formula_version: "v1", sharpe_monthly_annualized: metric(sharpe),
    expectancy_r: { status: "unavailable", reason: '<bad "risk">' },
    monthly_returns: metric([{ year: 2025, month, net_change: change }]) },
});
const is = run(20, 10, 1, 10, 20), oos = run(30, 7, 2, 11, 30);

describe("summary rendering", () => {
  it("shows run metrics, unavailable reasons safely, and no removed metrics", () => {
    const html = renderSummary(is, oos, "oos");
    expect(html).toContain("Indicadores principales");
    expect(html).toContain("No disponible");
    expect(html).toContain("&lt;bad &quot;risk&quot;&gt;");
    expect(html).not.toMatch(/beneficio diario medio|AHPR|canceladas/i);
    expect(html).toContain("Barras medias por operación");
  });
  it("renders percentage differences in points and integer trade counts", () => {
    const a = { ...is, summaryData: { values: [{ field: 'win_rate_percent', status: 'available', value: 25 }] } };
    const b = { ...oos, summaryData: { values: [{ field: 'win_rate_percent', status: 'available', value: 31 }] } };
    const html = renderSummary(a, b, 'comparativo');
    expect(html).toContain('6 pp');
    expect(html).toContain('-3');
  });
  it("compares independent runs and combines monthly results without summing them", () => {
    const html = renderSummary(is, oos, "comparativo");
    expect(html).toContain("Diferencia (OOS − IS)");
    expect(html).toContain("-3");
    expect(html).toContain("IS +20");
    expect(html).toContain("OOS +30");
    expect(html).toContain("boundary");
    expect(html).toContain("independientes");
  });
});
