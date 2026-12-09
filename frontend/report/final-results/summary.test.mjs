import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { renderSummary } from "./summary.mjs";
import { JSDOM } from "jsdom";

const metric = (value) => ({ status: "available", value });
const run = (profit, count, sharpe, month, change) => ({
  available: true, metrics: { total_net_profit: profit, total_trades: count },
  trade_metrics: { formula_version: "v1", sharpe_monthly_annualized: metric(sharpe),
    expectancy_r: { status: "unavailable", reason: '<bad "risk">' },
    monthly_returns: metric([{ year: 2025, month, net_change: change }]) },
});
const is = run(20, 10, 1, 10, 20), oos = run(30, 7, 2, 11, 30);

const documentFor = (html) => new JSDOM(html).window.document;
const summaryItem = (field, value, currency = "USD") => ({ field, status: "available", value, currency });

describe("summary rendering", () => {
  it('warns about stagnation while preserving its comparison delta', () => {
    const a = { ...is, summaryData: { values: [summaryItem('max_stagnation_days', 173.6)] } };
    const b = { ...oos, summaryData: { values: [summaryItem('max_stagnation_days', 117.3)] } };
    const doc = documentFor(renderSummary(a, b, 'comparativo'));
    expect(doc.body.textContent).toContain('no comparar beneficios, recuentos ni días de estancamiento como tasas');
    const row = [...doc.querySelectorAll('tr')].find(item => item.cells[0]?.textContent === 'Estancamiento');
    expect(row.cells[3].textContent).toBe('-56,30 días');
  });
  it.each(['is', 'oos', 'comparativo'])('explains runs-test statistics without changing values in %s', (view) => {
    const sample = { ...oos, trade_metrics: { ...oos.trade_metrics, runs_z: metric(0), runs_probability_two_sided: metric(1) } };
    const doc = documentFor(renderSummary(sample, sample, view));
    const row = (label) => [...doc.querySelectorAll('tr')].find(item => item.cells[0]?.textContent === label);
    expect(row('Z-score (prueba de rachas)').cells[1].textContent).toBe('0,00');
    const probability = row('p-valor (prueba de rachas)');
    expect(probability.cells[1].textContent).toBe('100,00 %');
    expect(probability.cells[0].title).toContain('valor p bilateral de la prueba de rachas');
    expect(probability.cells[0].title).toContain('no es una probabilidad de éxito');
  });
  it('uses consistent precision in comparative human values without changing counts or absence', () => {
    const values = (pf, win, dd, days, streak) => ({ summaryData: { values: [summaryItem('profit_factor', pf), summaryItem('win_rate_percent', win), summaryItem('max_drawdown_percent', dd), summaryItem('max_stagnation_days', days), summaryItem('extremes.max_loss_streak', streak)] }, trade_metrics: { mean_bars_per_trade: { ...metric({ mean: pf === 3 ? 13.8 : 16.82 }), approximate: true } }, metrics: { total_trades: 11 } });
    const doc = documentFor(renderSummary(values(3, 50, 9.5, 3.67, 2), values(1.46, 36.22, 33.3, 4, 3), 'comparativo'));
    const row = (label) => [...doc.querySelectorAll('tbody tr')].find((item) => item.cells[0]?.textContent === label);
    expect(row('Factor de beneficio').cells[1].textContent).toBe('3,00 ×');
    expect(row('Factor de beneficio').cells[2].textContent).toBe('1,46 ×');
    expect(row('Acierto por deal de cierre').cells[1].textContent).toBe('50,00 %');
    expect(row('DD del evento monetario').cells[1].textContent).toBe('9,50 %');
    expect(row('DD del evento monetario').cells[3].textContent).toBe('+23,80 pp');
    expect(row('Estancamiento').cells[1].textContent).toBe('3,67 días');
    expect(row('Estancamiento').cells[2].textContent).toBe('4,00 días');
    expect(row('Barras medias por operación').cells[1].textContent).toBe('≈ 13,80');
    expect(row('Racha perdedora por tramo').cells[1].textContent).toBe('2');
    expect(row('Operaciones MT5').cells[1].textContent).toBe('11');
    expect(row('Beneficio neto').cells[1].textContent).toBe('No disponible');
    expect(doc.querySelector('table.summary-comparison-table')).not.toBeNull();
  });
  it('allocates comparable-table labels 40 percent without changing number alignment', () => {
    const css = readFileSync('report/final-results/polish.css', 'utf8');
    expect(css).toMatch(/\.summary-comparison-table[^}]*table-layout:\s*fixed/s);
    expect(css).toMatch(/\.summary-comparison-table[^}]*:first-child[^}]*width:\s*40%/s);
  });
  it.each(['is', 'oos'])('shows headline facts only in the indicators in %s', (view) => {
    const sample = { ...oos, metrics: { ...oos.metrics, max_drawdown: 12, profit_factor: 1.5, final_balance: 1030 }, model: 'M4', symbol: 'XAUUSD', timeframe: 'H1' };
    const doc = documentFor(renderSummary(sample, sample, view));
    const hero = doc.querySelector('.summary-hero');
    expect(Boolean(hero.querySelector('.summary-hero-facts'))).toBe(false);
    expect(hero.textContent).toContain('30,00');
    expect(hero.textContent).toContain('1.030,00');
    expect(hero.textContent).toContain('M4 · XAUUSD · H1');
    for (const label of ['Factor de beneficio', 'DD monetario máximo', 'Operaciones MT5']) {
      expect(hero.textContent).not.toContain(label);
      expect(doc.querySelector('.summary-kpis').textContent).toContain(label);
    }
  });
  it.each(['is', 'oos'])('keeps currency notes in their titles and the hero grid intact in %s', (view) => {
    const sample = { ...oos, metrics: { ...oos.metrics, max_drawdown: 179.9 }, summaryData: { values: [{ field: 'gross_profit', ...metric(48.18) }] } };
    const doc = documentFor(renderSummary(sample, sample, view));
    const hero = doc.querySelector('.summary-hero');
    expect(hero.children.length).toBe(1);
    expect(hero.firstElementChild.textContent).toContain('Beneficio neto');
    expect(hero.firstElementChild.querySelector('p .summary-currency-note')).not.toBeNull();
    expect(Boolean(hero.querySelector('.summary-hero-facts'))).toBe(false);
    const indicators = [...doc.querySelectorAll('section.panel')].find((section) => section.querySelector('h3')?.textContent.includes('Indicadores principales'));
    expect(indicators.querySelector('h3 .summary-currency-note')).not.toBeNull();
    const operations = [...doc.querySelectorAll('.summary-statistics section')].find((section) => section.querySelector('h4')?.textContent.includes('Operaciones'));
    expect(operations.firstElementChild.tagName).toBe('H4');
    expect(operations.querySelector('h4 .summary-currency-note')).not.toBeNull();
    expect(operations.querySelectorAll('.currency-unavailable')).toHaveLength(1);
  });
  it('aligns statistics independently and places the hero note at the card edge', () => {
    const css = readFileSync('report/final-results/polish.css', 'utf8');
    expect(css).toMatch(/\.summary-statistics\s*\{[^}]*align-items:\s*start/s);
    expect(css).toMatch(/\.summary-hero\s*\{[^}]*position:\s*relative/s);
    expect(css).toMatch(/\.summary-hero[^}]*\.summary-currency-note\s*\{[^}]*right:/s);
  });
  it('overrides summary money typography without styling the caveat like a value', () => {
    const css = readFileSync('report/final-results/polish.css', 'utf8');
    expect(css).toMatch(/\.summary-content[^}]*\.money-amount[^}]*font:\s*inherit/s);
    expect(css).toMatch(/\.summary-content[^}]*\.money-value[^}]*font:\s*inherit/s);
    expect(css).toMatch(/\.summary-currency-note[^}]*color:\s*var\(--muted\)/s);
  });
  it('separates absent currency from zero and leaves unavailable values unavailable', () => {
    const sample = { ...oos, metrics: { ...oos.metrics, total_net_profit: 0, max_drawdown: 12 }, summaryData: { values: [{ field: 'gross_profit', ...metric(0) }] } };
    const doc = documentFor(renderSummary(is, sample));
    const hero = doc.querySelector('.summary-hero');
    expect(hero.querySelector('.money-value').textContent).toBe('0,00');
    const badge = hero.querySelector('.currency-unavailable');
    expect(badge.textContent).toBe('n/d');
    expect(badge.title).toBe('Divisa no documentada en la evidencia');
    expect(badge.getAttribute('aria-label')).toBe(badge.title);
    expect(doc.querySelector('.summary-statistics .currency-unavailable')).not.toBeNull();
    expect(doc.body.textContent).toContain('No disponible');
  });
  it("marks signed economics and monthly magnitude while preserving neutral zero", () => {
    const sample = { ...oos, summaryData: { values: [summaryItem('net_profit', -30), summaryItem('gross_profit', 20), summaryItem('gross_loss', -10)] }, trade_metrics: { ...oos.trade_metrics, monthly_returns: metric([{ year: 2025, month: 1, net_change: 10 }, { year: 2025, month: 2, net_change: -100 }, { year: 2025, month: 3, net_change: 0 }]) } };
    const doc = documentFor(renderSummary(is, sample));
    expect(doc.querySelector('.summary-hero .sign-negative').textContent).toContain('-30,00');
    expect(doc.querySelector('.summary-statistics .sign-positive').textContent).toContain('+20,00');
    expect(doc.querySelector('.summary-statistics .sign-negative').textContent).toContain('-10,00');
    const entries = doc.querySelectorAll('.monthly-entry');
    expect(entries[0].className).toContain('sign-positive');
    expect(entries[1].className).toContain('sign-negative');
    expect(entries[0].dataset.magnitude).not.toBe(entries[1].dataset.magnitude);
    expect(entries[2].className).not.toMatch(/sign-positive|sign-negative/);
    expect(doc.querySelector('.monthly-ytd .sign-negative')).not.toBeNull();
  });
  it("keeps return to drawdown and event drawdown percentage differences neutral", () => {
    const a = { ...is, summaryData: { values: [summaryItem('return_to_max_drawdown', 1), summaryItem('max_drawdown_percent', 10)] } };
    const b = { ...oos, summaryData: { values: [summaryItem('return_to_max_drawdown', 2), summaryItem('max_drawdown_percent', 5)] } };
    const doc = documentFor(renderSummary(a, b, 'comparativo'));
    for (const label of ['Retorno / DD', 'DD del evento monetario']) {
      const cell = [...doc.querySelectorAll('tr')].find(row => row.cells[0]?.textContent === label).cells[3];
      expect(cell.className).not.toMatch(/sign-positive|sign-negative/);
      expect(cell.textContent).not.toMatch(/favorable|desfavorable/);
    }
  });
  it("qualifies derived and conflicting capital", () => {
    const derived = { ...oos, capital: { available: true, initial: 10000, derived: true } };
    expect(documentFor(renderSummary(is, derived)).body.textContent).toContain('Balance inicial derivado 10.000');
    const conflict = { ...derived, trade_metrics: { ...oos.trade_metrics, provenance: { capital: 'tester_execution_profiles.profile_json.deposit vs backtest_openings.opening_balance' } } };
    const text = documentFor(renderSummary(is, conflict)).querySelector('.summary-run-context').textContent;
    expect(text).toContain('Capital en conflicto');
    expect(text).not.toContain('10.000,00');
  });
  it("colors comparison by metric direction, leaving counts neutral", () => {
    const a = { ...is, summaryData: { values: [summaryItem('max_drawdown', 20), summaryItem('gross_loss', -20), summaryItem('profit_factor', 1)] } };
    const b = { ...oos, summaryData: { values: [summaryItem('max_drawdown', 10), summaryItem('gross_loss', -10), summaryItem('profit_factor', 2)] } };
    const doc = documentFor(renderSummary(a, b, 'comparativo'));
    const cell = (label) => [...doc.querySelectorAll('tr')].find(row => row.cells[0]?.textContent === label).cells[3];
    for (const label of ['DD monetario máximo', 'Pérdida bruta', 'Operaciones MT5', 'Beneficio neto']) {
      expect(cell(label).className).not.toMatch(/sign-positive|sign-negative/);
      expect(cell(label).textContent).not.toMatch(/favorable|desfavorable/);
    }
    expect(cell('Factor de beneficio').className).toContain('sign-positive');
    expect(cell('Factor de beneficio').textContent).toContain('favorable');
  });
  it("keeps window-dependent extremes and duration neutral while directing average loss", () => {
    const fields = (factor) => ['max_stagnation_days', 'extremes.largest_win', 'extremes.largest_loss', 'extremes.max_win_streak', 'extremes.max_loss_streak', 'extremes.average_hold_days', 'average_loss'].map(field => summaryItem(field, field === 'average_loss' ? -10 * factor : 10 * factor));
    const a = { ...is, summaryData: { values: fields(2) } }, b = { ...oos, summaryData: { values: fields(1) } };
    const doc = documentFor(renderSummary(a, b, 'comparativo'));
    const cell = (label) => [...doc.querySelectorAll('tr')].find(row => row.cells[0]?.textContent === label).cells[3];
    for (const label of ['Estancamiento', 'Mayor ganancia neta por tramo', 'Mayor pérdida neta por tramo', 'Racha ganadora por tramo', 'Racha perdedora por tramo', 'Duración media por tramo']) {
      expect(cell(label).className).not.toMatch(/sign-positive|sign-negative/);
      expect(cell(label).textContent).not.toMatch(/favorable|desfavorable/);
      expect(cell(label).textContent).toContain('-');
    }
    expect(cell('Pérdida media').className).toContain('sign-positive');
    expect(cell('Pérdida media').textContent).toContain('favorable');
  });
  it("shows run context, signed differences, units and two-decimal monthly totals", () => {
    const a = { ...is, summaryLabel: 'IS revalidado M4 autenticado', summaryWindow: '01 ene 2022 → 31 oct 2025', currency: { status: 'available', value: 'USD' }, capital: { available: true, initial: 10000 }, summaryData: { values: [summaryItem('profit_factor', 1.24), summaryItem('return_to_max_drawdown', 5.18), summaryItem('win_rate_percent', 25)] }, trade_metrics: { ...is.trade_metrics, monthly_returns: metric([{ year: 2025, month: 10, net_change: -351 }]) } };
    const b = { ...oos, summaryLabel: 'OOS final M4 autenticado', summaryWindow: '01 nov 2025 → 31 oct 2026', currency: { status: 'available', value: 'USD' }, capital: { available: true, initial: 10000 }, summaryData: { values: [summaryItem('profit_factor', 1.65), summaryItem('return_to_max_drawdown', 2.39), summaryItem('win_rate_percent', 31)] }, trade_metrics: { ...oos.trade_metrics, monthly_returns: metric([{ year: 2025, month: 11, net_change: 311.2 }, { year: 2025, month: 12, net_change: 54.1 }]) } };
    const hero = documentFor(renderSummary(a, b, 'oos')).body.textContent;
    for (const text of ['OOS final M4 autenticado', '01 nov 2025 → 31 oct 2026', 'Capital inicial 10.000 USD', '1,65 ×']) expect(hero).toContain(text);
    const doc = documentFor(renderSummary(a, b, 'comparativo'));
    const headers = [...doc.querySelectorAll('thead th')].map((node) => node.textContent);
    expect(headers).toContain('IS revalidado M4 autenticado · 01 ene 2022 → 31 oct 2025'); expect(headers).toContain('OOS final M4 autenticado · 01 nov 2025 → 31 oct 2026');
    const text = doc.body.textContent;
    for (const expected of ['+0,41 ×', '-2,79 ×', '+1', '-3', '+6,00 pp', '-351,00', '+311,20', '+54,10', 'OOS +365,30']) expect(text).toContain(expected);
  });
  it("omits missing context and puts raw provenance in a collapsed disclosure", () => {
    const doc = documentFor(renderSummary(is, oos, 'oos'));
    expect(doc.body.textContent).not.toContain('Capital inicial');
    const withoutCurrency = documentFor(renderSummary(is, { ...oos, capital: { available: true, initial: 10000 } }, 'oos')).body.textContent;
    expect(withoutCurrency).toContain('Capital inicial 10.000');
    expect(withoutCurrency).not.toContain('Capital inicial 10.000,00 · divisa no documentada');
    const zero = documentFor(renderSummary(is, { ...oos, trade_metrics: { ...oos.trade_metrics, monthly_returns: metric([{ year: 2025, month: 11, net_change: 0 }]) } }, 'oos')).querySelector('.summary-monthly');
    expect(zero.textContent).toContain('+0,00');
    const disclosure = doc.querySelector('details.summary-provenance');
    expect(disclosure.open).toBe(false); expect(disclosure.querySelector('summary').textContent).toBe('Procedencia de las métricas');
    expect(disclosure.textContent).toContain('v1'); expect(doc.querySelector('.summary-methods').textContent).not.toContain('v1');
  });
  it("shows real-shaped approximate bars and monetary values in both runs and comparison", () => {
    const a = { ...is, summaryData: { values: [summaryItem('net_profit', 2743.6)] }, trade_metrics: { ...is.trade_metrics, mean_bars_per_trade: { ...metric({ mean: 24.1220779, n_used: 385, excluded_trades: [] }), approximate: true } } };
    const b = { ...oos, summaryData: { values: [summaryItem('net_profit', 1181.93)] }, trade_metrics: { ...oos.trade_metrics, mean_bars_per_trade: { ...metric({ mean: 23.5365853, n_used: 82, excluded_trades: [] }), approximate: true } } };
    const doc = documentFor(renderSummary(a, b, 'comparativo'));
    const barRow = [...doc.querySelectorAll('tr')].find((row) => row.textContent.includes('Barras medias por operación'));
    expect(barRow.cells[1].textContent).toBe('≈ 24,12');
    expect(barRow.cells[2].textContent).toBe('≈ 23,54');
    expect(doc.body.textContent).toContain('2.743,60 USD');
    expect(doc.body.textContent).toContain('1.181,93 USD');
  });
  it("renders evidenced hero facts and both bare and historical supporting fields", () => {
    const sample = { ...oos, model: "M4", symbol: "XAUUSD", timeframe: "H1",
      summaryData: { values: [summaryItem("net_profit", 30), summaryItem("final_balance", 1030), summaryItem("profit_factor", 1.5), summaryItem("max_drawdown", 12)] },
      summaryGroups: [{ metrics: [
        { identifier: "largest_win", status: "available", value: 15, currency: "USD" },
        { identifier: "extremes.largest_loss", status: "available", value: -7, currency: "USD" },
        { identifier: "max_win_streak", status: "available", value: 3 },
        { identifier: "extremes.average_hold_days", status: "available", value: 2 },
      ] }], trade_metrics: { ...oos.trade_metrics, mean_bars_per_trade: { ...metric(12.5), approximate: true } } };
    const doc = documentFor(renderSummary(is, sample, "oos"));
    const hero = doc.querySelector('.summary-hero');
    expect(hero.textContent).toContain('30,00 USD');
    expect(doc.querySelector('.summary-kpis').textContent).toContain('1,50 ×');
    expect(doc.querySelector('.summary-kpis').textContent).toContain('12,00 USD');
    expect(hero.textContent).toContain('1.030,00 USD');
    const text = doc.querySelector('.summary-statistics').textContent;
    for (const expected of ['15,00 USD', '-7,00 USD', '3', '2,00 días', '≈ 12,50']) expect(text).toContain(expected);
  });
  it("shows unavailable reasons and payload provenance without inventing zeros", () => {
    const sample = { ...oos, trade_metrics: { status: 'unavailable', reason: 'sin registro <riesgo>' } };
    const doc = documentFor(renderSummary(is, sample, 'oos'));
    expect(doc.querySelector('.notice').textContent).toContain('sin registro <riesgo>');
    expect(doc.querySelector('[aria-label="No disponible: sin registro <riesgo>"]')).not.toBeNull();
    const calculated = { ...oos, trade_metrics: { ...oos.trade_metrics, origin: 'computed', provenance: { planned_risk: { source: 'profile' } } } };
    const provenance = documentFor(renderSummary(is, calculated, 'oos')).querySelector('details.summary-provenance').textContent;
    expect(provenance).toContain('v1'); expect(provenance).toContain('computed'); expect(provenance).toContain('profile');
  });
  it("keeps independent runs and same-month values separate, with mixed-year YTD", () => {
    const a = { ...is, trade_metrics: { ...is.trade_metrics, monthly_returns: metric([{ year: 2025, month: 10, net_change: 20 }, { year: 2025, month: 11, net_change: 5 }]) } };
    const b = { ...oos, trade_metrics: { ...oos.trade_metrics, monthly_returns: metric([{ year: 2025, month: 11, net_change: 30 }, { year: 2025, month: 12, net_change: 10 }]) } };
    const doc = documentFor(renderSummary(a, b, 'comparativo'));
    expect(doc.querySelectorAll('.summary-monthly table')).toHaveLength(1);
    const row = doc.querySelector('.summary-monthly tbody tr');
    expect(row.cells[11].textContent).toContain('IS'); expect(row.cells[11].textContent).toContain('OOS');
    expect(row.cells[11].querySelector('.boundary')).not.toBeNull();
    expect(row.cells[13].textContent).toContain('IS +25'); expect(row.cells[13].textContent).toContain('OOS +40');
    expect(doc.querySelector('.summary-monthly caption').textContent).toContain('independientes');
  });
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
    expect(html).toContain('6,00 pp');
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
