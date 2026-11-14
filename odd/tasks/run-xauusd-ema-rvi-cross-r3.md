# RUN XAUUSD M15/M30 — EMA + RVI cross rev3 (rev2 + ATR regime filter + breakeven), unattended

Follow-up of odd/tasks/run-xauusd-ema-rvi-cross-r2.md. M15 authored and published; M30 reuses the exact version.

## Specs

- S1 Interpretation rev3 (approved "si", L2): rev2 unchanged (EMA18/28 cross + RVI, ATR(14)x atr_mult stop floor, local extreme N + 2 pips, session 10-22 server, close-only outside session, USD 50 risk, no TP, one position) plus: entries only when ATR(14)[1] > 1.0 x mean(ATR over last 100 closed bars); bar-close breakeven: when price moved 1R (current stop distance) in favour while the stop is still on the losing side, stop -> entry price (tighten only). New params fixed (vol_period 100, vol_ratio 1.0, be_r 1.0). Axes extreme_bars {5,10,15} x atr_mult {1.0,1.5,2.0}.
- S2 XAUUSD M15 then M30; IS 2022-01-01..2025-10-31, OOS 2025-11-01..2026-08-30; capital USD 10000.
- S3 MC: DD P95 <= 25%, P10 >= 1%, ruin 75% in <= 5%. Unchanged.
- S4 Costs: approved XAUUSD method, fresh profile, frozen before results.
- S5 Budgets per RUN: 32 Model1, 2 Model4, 1 OOS, 1 drive, 0 retries, 24 h; OOS and structural rerun pre-authorized.
- S6 Closure per RUN plus DB-derived cumulative table.

## Tasks

- T1 (S1) Author rev3 — route: parent — commit: this doc
- T2 (S1-S5) XAUUSD M15 prep + runner + closure — route: parent — commit: this doc
- T3 (S1) Publish/qualify rev3 — route: parent — commit: this doc
- T4 (S2-S6) XAUUSD M30 library RUN + closure — route: parent — commit: this doc

## Log

- L1. User (verbatim): "crea v3". Parent proposed rev3 (ATR regime filter + breakeven 1R) with examples and a third-iteration IS-contamination warning.
- L2. User: "si".
- L3. Mission backend/var/missions/20261114-xauusd-m15-ema-rvi-cross-r3-001 (design 20261114-xauusd-m15-ema-rvi-r3-001, candidate ...-r3-c001), source sha 7720671b3b04b0d43dab588d6f9124ce600da6d2ed8667a1e3dcc051ba19236e, 13 examples (vol-blocks-long/short added), static PASSED, portable, complexity 108 -> self-declared ceiling raised to 115 (disclosed). Launched job-12 prep+runner.
- L4. job-12 exit1 (11m29s): compile/static/smoke passed; run_semantic GenerationConfigError "diagnostic capture refused: incomplete or changed log (log identity changed)". Technical stop: MT5 agent log Tester/Agent-127.0.0.1-3000/logs/20261114.log reached the ~1 GB deletion cap during the diagnostic (now 80,505,984 bytes, recreated 15:07Z) after the day's XAUUSD diagnostics. No mint/IS/Model4/OOS. -001 preserved.
- L5. Clean mission backend/var/missions/20261114-xauusd-m15-ema-rvi-cross-r3-002 (design ...-r3-002, candidate ...-r3-c002), same source bytes 7720671b..., same design/pipeline. Launched job-13.
- L6. job-13 exit0 (35m18s). Profile 2026-11-14T15:19:03Z, stress 0..46 / 0..57.3 frozen. Semantic VERIFIED 13/13 (90574 records). Optimization and sensitivity passed; REJECTED at walk-forward max_fold_profit_share 0.9610 > 0.65 (gate). IS defaults: net +604.25, PF 1.05, 636 trades, DD 1294.11 (12.78%), win 27.36%, avg win 70.54 / loss -29.05, expectancy 0.95, stagnation 1113.7 d, final 10604.25. No Model4/OOS.
- L7. publish_and_qualify exit0: qualified, version v-f028016b591f08b9cd37d855bf9dadc6, manifest 9739a509c756659f873682e1339d4a96b2b16068ae9db969a9c631fcd1ea02b0. prepare_multi_asset_runs.py retargeted to rev3 (ceiling 115); target backend/var/missions/20261114-xauusd-m30-ema-rvi-cross-r3-001 created (13 examples). Agent log 348 MB before launch. Launched job-14.
- L8. job-14 exit0 (32m56s). M30 profile 2026-11-14T15:56:28Z, stress 0..46 / 0..57.3 frozen. Semantic VERIFIED 13/13 (45300 records), linked to v-f028016b591f08b9cd37d855bf9dadc6. Optimization and sensitivity passed; REJECTED at walk-forward: profitable_fold_fraction 0.3333 < 0.6 and max_fold_profit_share 1.0000 > 0.65. IS defaults: net +346.10, PF 1.06, 302 trades, DD 757.29 (7.13%), win 26.16%, avg win 73.57 / loss -28.75, expectancy 1.15, stagnation 797.6 d, final 10346.10. No Model4/OOS. Cumulative (glob '*-ema-rvi-cross-r3-00[12]'): M15 -001 PARADA TÉCNICA semantic; M15 -002 RECHAZADO walkforward; ▶ M30 RECHAZADO walkforward. T1-T4 done.
