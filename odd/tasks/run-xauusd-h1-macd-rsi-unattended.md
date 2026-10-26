# Run XAUUSD H1 macd-rsi-portable unattended mission

Operational run (no program changes): validate the whole improved pipeline end to end
with the published library EA on XAUUSD H1. Mission root:
`backend/var/missions/20261025-xauusd-h1-macd-rsi-001`. Template: `20261023-xauusd-h4-macd-rsi-003`.

## Specs

- S1 Strategy: macd-rsi-portable revision 1 (library v-4ae1239dd0b9f8a289ea99906e8065c4), unchanged logic; only the six `RTB_DEPENDENCY ... PERIOD_H4` lines become `PERIOD_H1` (D1 line unchanged). EA stays symbol/timeframe/date agnostic.
- S2 Market/windows: "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-10-10", "TimeFrame: 1 hora", "Activo: XAUUSD".
- S3 Risk: "maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)"; capital 10000 USD.
- S4 Monte Carlo risk_policy: "Caída máxima aceptable: 25%" (drawdown_percentile 95), "Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)", "Límite de ruina: 75% del capital inicial, 5% de las simulaciones" (ruin_critical_loss_pct 75, ruin_max_frequency_pct 5, ruin_threshold_pct 25).
- S5 Costs fixed before results: cost_stress version 1, USD, spread extra 0..25 points, swap extra 0..30 USD/lot/night, clock_basis broker_server, rollover_cutoff 00:00, multipliers Mon..Sun [0,1,1,3,1,0,0], valid 2021-12-31..2026-10-31; sources https://help.darwinex.com/execution-costs (commodities 0.0025% nominal per order) and native profile Darwinex-Demo 2026-10-23 (spread 49 pts, swap long -59.4, short +33.4). Declared commission_per_lot 10.0 (disclosure; tester charges the percentage natively).
- S6 Unattended: "Todo el flujo/pipeline, correlo de manera desantendida/automatica"; funnel-v1, screening off, final OOS preauthorized; budgets 100 M1 / 2 M4 revalidation / 1 final OOS / 1 drive / 0 retries, ~12 h wall clock; fresh empty isolated DB, fresh native profile capture.
- S7 Outcome: reach APPROVED_FOR_DEMO or REJECTED; report metrics/report links per protocol.

## Tasks

- [x] T1 (S1-S6) Intent/cost/MC confirmation — user "si" 2026-10-25 — inline
- [x] T2 (S1-S6) Prepare mission root: files, empty DB, profile capture, prior attempts, bundle/authorization — inline (evidence/empty-database-proof.json, profile id1 8ecbe796, prior-attempts 0 for H1 fingerprint, source sha 720aae2d)
- [x] T3 (S6) Launch shared runner — -001 stopped semantic REFUTED (L4); -002 rev2 ran to terminal outcome (L6)
- [x] T4 (S7) Report outcome with evidence — backend/var/missions/20261025-xauusd-h1-macd-rsi-002/run-record.md

## Log

- L1 User request (2026-10-25): "vamos a lanzar el pipeline/campana/ flujo completoo ... Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-10-10 TimeFrame: 1 hora Activo: XAUUSD Riesgo: maximo de perdida aceptada 50$ por operacion ... Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar... Toda EA debe ser creada de una manera general ... Montecarlo: Caída máxima aceptable: 25% ... P10 ... (1%) Límite de ruina: 75% del capital inicial, 5% de las simulaciones. Estrategia: MACD RSI Daily Trend. Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- L2 User approved interpretation, costs/stress and MC policy: "si".
- L3 Native profile 2026-10-25T11:22Z: trade_calc_mode 2, currency_profit USD, swap_mode 1 (points), swap long -57.3 short +31.6, spread 126 points observed on a Sunday with market closed; pre-approved stress kept unchanged (no results existed).
- L4 Runner stopped at semantic: smoke PASS 388 trades; 7/8 examples VERIFIED; `ownership-falls-once-the-bracket-level-is-reached` REFUTED by 1 of 361 bars (2022-09-07 06:00, short, tp 1692.435 touched by BID low, filled on ASK next bar). Telemetry claim uses bid bars; short TP is not sufficient on bid. Needs user decision on telemetry-only source revision.
- L5 User approved revision 2 (short target no longer claimed from bid bars) and relaunch as mission -002: "si".
- L6 Mission -002 terminal: CANDIDATE_REJECTED oos:failed 17:50:09Z. Robustness M1 PASS (MC DD P95 16.8%, P10 +3.6%, ruin 0%), Model4 revalidation PASS, final OOS net +543.02 PF 1.27 84 trades, failing significance_crosses_breakeven (hit 36.90% vs 31.58%, CI 26.59..47.22).
- L7 User: "si publica." Published revision 2 as library version v-847216f8ab7cd09a25f8bb2dcc325002 (strategy-20261025-xauusd-h1-macd-rsi-002); one granted post-mint Model1 smoke PASS 388 trades; qualified true (compile/static/smoke/semantic passed); visible in GET /strategy-library. Evidence: mission -002 evidence/library-publication.json and library-postmint-result.json.
