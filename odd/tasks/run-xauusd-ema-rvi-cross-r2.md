# RUN XAUUSD M15/M30 — EMA + RVI cross rev2 (ATR stop floor + session filter), unattended

Follow-up of odd/tasks/run-eurusd-ema-rvi-cross-unattended.md. M15 authored and published as a new
version; M30 reuses that exact version.

## Specs

- S1 Interpretation rev2 (approved "si", L2): rev1 signal unchanged (EMA18/EMA28 cross + RVI main vs signal, USD 50 fixed cash risk, no TP, one position). Stop distance = farther of local extreme (N bars, buffer 2 pips) and atr_mult x ATR(14), default 1.5. Entries only when the broker-server hour is in [10, 22). Opposite full signal: close-and-reverse inside the session, close only outside. Axes extreme_bars {5,10,15} x atr_mult {1.0,1.5,2.0}; sensitivity +-20% on both. Portable (hours are inputs).
- S2 XAUUSD M15 then M30; IS 2022-01-01..2025-10-31, OOS 2025-11-01..2026-08-30; capital USD 10000.
- S3 MC: max DD 25% (P95), P10 >= 1%, ruin 75% in <= 5% of simulations. Unchanged.
- S4 Costs: previously approved XAUUSD method on a fresh profile, frozen before results.
- S5 Budgets per RUN: 32 Model1, 2 Model4, 1 OOS, 1 drive, 0 retries, 24 h; desatendido; OOS and structural rerun pre-authorized.
- S6 Closure per RUN plus the DB-derived cumulative table of the same EA.

## Tasks

- T1 (S1) Author rev2 source/design/pipeline, local checks — route: parent — commit: this doc
- T2 (S1-S5) XAUUSD M15 prep + runner + closure — route: parent — commit: this doc
- T3 (S1) Publish/qualify rev2 — route: parent — commit: this doc
- T4 (S2-S6) XAUUSD M30 library RUN + closure — route: parent — commit: this doc

## Log

- L1. User (verbatim): "alguna mejora o csmbio que podriamos hacer en el EA para XAUUSD 15M y 30M para mejorar los resultados y posiblemente una aprobación Montecarlos". Parent diagnosis (estimate from retained data): edge ~+4.09 USD/trade at median lot 0.06; approved stress ~ the same size; proposed ATR floor + session filter, warned IS contamination, OOS still untouched. User: "si acepto la recomendación".
- L2. Parent presented exact rev2 (S1) with examples; user replied "si".
- L3. Mission backend/var/missions/20261114-xauusd-m15-ema-rvi-cross-r2-001 (design 20261114-xauusd-m15-ema-rvi-r2-001, candidate 20261114-xauusd-m15-ema-rvi-cross-r2-c001), source sha ef4538ac24fb482f3d1df792473db1318c49ef7c083f0c11f0b4d23d80d095fe, 11 examples, static PASSED, 5 probes, portable, complexity 83 (ceiling raised to 90). XAUUSD freeze_costs_asset rendered for M15. Launched job-9 prep+runner.
- L4. job-9 exit1 (12m30s): compile/static/smoke passed; semantic REFUTED only on `no-exit` (10/11 VERIFIED, 90574 records): the example required held=1, reverse=0 but in rev2 exit also fires on exit_only (out-of-session opposite setup), so it observed exit=1. Design error (parent), EA behaves as approved. No mint/IS/Model4/OOS. -001 preserved.
- L5. New isolated mission backend/var/missions/20261114-xauusd-m15-ema-rvi-cross-r2-002 (design ...-r2-002, candidate ...-r2-c002): same source bytes (sha ef4538ac...), `no-exit` adds exit_only=0, complexity 85 (ceiling 90). Launched job-10 prep+runner.
- L6. job-10 exit0 (29m27s). Profile 2026-11-14T13:59:03Z, spread 91, swaps -56.9/+31.7, stress 0..46 / 0..57.3 frozen. Semantic VERIFIED 11/11 (90574 records). Optimization, sensitivity and walk-forward PASSED; REJECTED at Monte Carlo: dd_p95 45.06% > 25%, P10 -17.85% < 1% (gate, not technical). IS defaults: net +4878.44, PF 1.21, 1020 trades, DD 2304.63 (17.00%), win 32.25%, avg win 85.92 / loss -32.15, expectancy 4.78, stagnation 835.0 d, final 14878.44. No Model4/OOS.
- L7. publish_and_qualify exit0: qualified, version v-fb312929881184ea618fb8e9b1405253, manifest 56531ec7e1f231ab53d75b1af96eb54c3dcc1a9438204db8494eee79b5ef6db8 (technical only). prepare_multi_asset_runs.py adapted (XAUUSD M30, rev2 ids, ceiling 90, freeze template from rev1 origin); target backend/var/missions/20261114-xauusd-m30-ema-rvi-cross-r2-001 created. Launched job-11.
- L8. job-11 exit0 (27m38s). M30 profile 2026-11-14T14:28:26Z, stress 0..46 / 0..57.3 frozen. Semantic VERIFIED 11/11 (45300 records), linked to v-fb312929881184ea618fb8e9b1405253. Optimization and sensitivity passed; REJECTED at walk-forward max_fold_profit_share 0.7250 > 0.65 (gate). IS defaults: net +2842.67, PF 1.22, 571 trades, DD 1063.30 (8.63%), win 29.60%, avg win 95.26 / loss -30.77, expectancy 4.98, stagnation 270.8 d, final 12842.67. No Model4/OOS. Cumulative table (glob '*-ema-rvi-cross-r2-00[12]'): M15 -001 PARADA TÉCNICA semantic; M15 -002 RECHAZADO montecarlo; ▶ M30 RECHAZADO walkforward. T1-T4 done.
