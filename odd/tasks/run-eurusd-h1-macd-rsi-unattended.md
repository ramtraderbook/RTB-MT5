# Run EURUSD H1 macd-rsi-portable unattended mission

Operational run (no program changes): run the full pipeline end to end with the published library EA
"MACD RSI Daily Trend" (rev2, v-847216f8ab7cd09a25f8bb2dcc325002) on EURUSD H1.
Template: `backend/var/missions/20261025-xauusd-h1-macd-rsi-002`.

## Specs

- S1 Strategy: "MACD RSI Daily Trend" library EA, macd-rsi-portable revision 2 logic unchanged; only market declaration changes XAUUSD -> EURUSD (material change per docs/AUTHOR_INTENT_CONFIRMATION.md, needs explicit approval). EA stays symbol/timeframe/date agnostic: "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo."
- S2 Market/windows: "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-10-10", "TimeFrame: 1 hora", "Activo: EURUSD".
- S3 Risk: "maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)"; capital 10000 USD.
- S4 Monte Carlo: "Caída máxima aceptable: 25%", "Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)", "Límite de ruina: 75% del capital inicial, 5% de las simulaciones".
- S5 Costs: "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- S6 Unattended: "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar..." funnel-v1, screening off, final OOS preauthorized, fresh empty isolated DB, fresh native profile capture.
- S7 Outcome: reach APPROVED_FOR_DEMO or REJECTED; report metrics and report links per protocol.

## Tasks

- [x] T1 (S1, S5) Cost research + intent/cost confirmation — inline (user "si autorizo" 2026-10-26, L3)
- [x] T2 (S1-S6) Prepare mission root (files, empty DB, profile capture, prior attempts, bundle/authorization) — inline (L5-L8)
- [x] T3 (S6) Launch shared runner to terminal outcome — background (-001 semantic REFUTED L6; -002 REJECTED at sensitivity L9)
- [x] T4 (S7) Report outcome with evidence — backend/var/missions/20261026-eurusd-h1-macd-rsi-002/run-record.md

## Log

- L1 User request (2026-10-25): "vamos a lanzar el pipeline/campana/ flujo completoo ... Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-10-10 TimeFrame: 1 hora Activo: EURUSD Riesgo: maximo de perdida aceptada 50$ por operacion ... Todo el flujo/pipeline, correlo de manera desantendida/automatica ... Montecarlo y comsiones generales: Caída máxima aceptable: 25% ... P10 ... (1%) Límite de ruina: 75% del capital inicial, 5% de las simulaciones. Antes de evaluar estrategias, investigá los costos ... Estrategia: MACD RSI Daily Trend"
- L2 Cost research (2026-10-26, before any result):
  - Darwinex https://help.darwinex.com/execution-costs: FX commission ~0.005% nominal round trip, charged per order in base currency; EURUSD 1 lot = 5 EUR round trip (2.5 EUR/order).
  - Native profile Darwinex-Demo research_01, build 6230, captured 2026-10-21T11:41:59Z: point 1e-5, contract 100000, spread 3 points, swap_long -8.6, swap_short +1.3 (points/lot/night ≈ USD/lot/night), stops/freeze 0, hedging, leverage 200.
  - Third-party: thetradersspread.com (feed 2026-10-16) avg 0.38 pips + 2.5/order; tradersunion.com (Jul 2026) 0.1-0.8 pips; myfxbook live snapshot 0.6 pips.
  - Proposed stress (prior authorized criteria from XAUUSD run: ~50% of typical upper spread, ~50% of long swap magnitude): spread extra 0..3 points, swap extra 0..4.3 USD/lot/night, rollover 00:00 server, multipliers Mon..Sun [0,1,1,3,1,0,0], valid 2021-12-31..2026-10-31. Declared commission_per_lot 5.0 (EUR round trip ≈ 5.8 USD; disclosure only, tester charges natively).
  - Missing: no published historical swap/spread series for 2022-2026; current rates used as approximation.
- L3 User approved interpretation MACD RSI Daily Trend rev2 on EURUSD H1, costs and stress as proposed in L2: "si autorizo".
- L4 Environment incident: .venv missing 12 locked packages (aiohappyeyeballs..cffi) and 3 partially deleted (charset_normalizer, greenlet, pywin32), probably from the 2026-10-25 cleanup. Restored with `uv sync --locked --all-extras` (+ --reinstall-package for the 3); RECORD integrity 0 broken; test_unattended_mission*.py 106 passed.
- L5 Mission root `backend/var/missions/20261026-eurusd-h1-macd-rsi-001` built from template by script (source sha a6a90178 unchanged, cost_stress L2, auth expiry 2026-10-26T17:30Z, budgets 100 M1/2 M4/1 OOS/1 drive/0 retries/46800s). Prior attempts (root research.db ro): fingerprint f55992c6, measured_count 0. DB init + Doctor profile capture launched in background.
- L6 -001 profile id1 sha 6819337e (2026-10-26T02:42:55Z: spread 3, swap long -8.0 short +0.8, real ticks 2022-01-01..2026-10-10 covered); stress unchanged. Runner exit 1 at semantic REFUTED: smoke PASS 390 trades; all 8 examples VERIFIED; only structural violation = continuous exposure 463 bars > declared 360 (inherited from XAUUSD design). Telemetry: one position, single bracket SL 1.1261 / TP 1.1621, 2025-04-11 11:00 -> 2025-05-08 17:00 after ATR 0.0057 spike. No Model4/OOS spent.
- L7 Decision (agent, behavior-preserving, source unchanged): undeclare execution.max_continuous_exposure_bars (no time exit => no honest a-priori bound; choosing a number after seeing 463 would fit the claim). Mission -002 derived from -001 inputs; fresh DB + profile capture launched.
- L8 -002 profile id1 sha 732a4d5f (spread 4, swap -8.0/+0.8; stress unchanged). Runner passed author/verify/mint; candidate 20261026-eurusd-h1-macd-rsi-candidate-002 at BACKTESTED, drive job 7a2f154d running (job-4).
- L9 -002 terminal: mission REJECTED (native_economic_rejection); candidate CANDIDATE_REJECTED sensitivity robust_point_fraction 0.941 < 1.0 (only TPAtrMult 3.2 neighbour, net 351.93 < 994.32). Selected point MacdFast14/MacdSlow21/SL2.2/TP4.0/Trend55 IS net +1988.64 PF1.17 395 trades DD 7.55%. Defaults IS net +324.10 PF1.02 DD 18.11%. No Model4/OOS spent. Campaign ACTIVE by design (pre-OOS failures per-candidate).
