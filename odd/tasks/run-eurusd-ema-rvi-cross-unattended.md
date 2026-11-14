# RUN EURUSD H1/M15 — EMA + RVI cross (ema-rvi-cross rev1), unattended

Operational record for two unattended full-pipeline RUNs of one new portable EA. H1 is authored once and
published to the library; M15 reuses the exact qualified library version (no second registration).

## Specs

- S1 Interpretation (approved "si", see L2): `ema-rvi-cross` rev1.
  - EMA(18, close), EMA(28, close), RVI(100) main + signal, closed bars, `PERIOD_CURRENT`.
  - BUY: EMA18 crosses EMA28 upward on the closed bar (prev <=, now >) AND RVI main > RVI signal. SELL mirror.
  - SL at local extreme: lowest low / highest high of last N closed bars (N=10 default) plus buffer pips; entry skipped when the stop is not beyond the quote; broker stop level enforced by the kernel wrapper.
  - Lot sized for USD 50 loss at SL (fixed_cash_risk); costs extra. No TP, no trailing.
  - Exit: SL or full opposite signal -> close and open the opposite. One position.
  - Optimization axes: extreme_bars {5,10,15} x sl_buffer_pips {0,2,5} as approved; implemented {0,2,4} because the grid is uniform-step (disclosed, L3).
  - Portable: no symbol/timeframe/date hardcoded.
- S2 Market/windows: EURUSD, RUNs on H1 and M15. IS 2022-01-01..2025-10-31, OOS 2025-11-01..2026-08-30. Capital USD 10000.
- S3 Monte Carlo policy: max drawdown 25%; P10 net profit >= 1% of starting capital; ruin = loss of 75% of capital in at most 5% of simulations.
- S4 Costs: previously approved incremental stress spread +0..3 points, swap +0..8.1 USD/lot/night, broker 00:00 cutoff, Mon..Sun [0,1,1,3,1,1,0], revalidated against a fresh native profile before evaluation; never adjusted after results.
- S5 Budgets per RUN: 32 Model1, 2 Model4, 1 final OOS, 1 drive, 0 retries, 24 h. Desatendido, screening off, OOS spend and structural rerun pre-authorized.
- S6 Closure: normal closure per RUN plus ONE database-derived cumulative table of every RUN of the same EA/version:
  `| Activo | TF | Resultado | Etapa del rechazo | Neto IS (USD) | PF | Trades | DD máx | Win rate |`, new RUN marked ▶, pending "en curso", OOS columns "Neto OOS", "PF OOS", "Trades" when any RUN reaches OOS; 2-3 reading lines, no parameter choice.

## Tasks

- T1 (S1) Author portable source + design + checks in mission H1 root — route: parent inline — commit: this doc
- T2 (S2-S5) Native preparation H1 (empty DB, prior check, Doctor profile, cost freeze, bundle/auth/runner) — route: parent — commit: this doc
- T3 (S1-S5) Launch H1 shared runner, closure — route: parent — commit: this doc
- T4 (S1) Publish/qualify H1 version once in library — route: parent — commit: this doc
- T5 (S2-S5) M15 RUN via library mode exact version — route: parent — commit: this doc
- T6 (S6) Final closure + cumulative table — route: parent — commit: this doc
- T7 (S2-S6) H4 RUN via library mode exact version + closure — route: parent — commit: this doc

## Log

- L1. User request (2026-11-13), same framing as odd/tasks/run-eurusd-cdma-ssma-macd-unattended.md L1 (IS/OOS, "TimeFrame: M15, 1 hora", EURUSD, risk 50$, desatendido, portable EA, MC 25%/P10 1%/ruin 75% 5%, costs before evaluation, cumulative table) with strategy: "EMA + RVI Indicators: EMA (18; 0; close); EMA (28; 0; close); RVI (100). Special conditions: TF is not lower than H1; Stop Loss is put at a local extreme. BUY: EMA (18) crossed EMA (28) from bottom to top; RVI. SELL: EMA (18) crossed EMA (28) from top to bottom; RVI. Exit: Stop Loss by MM or reverse signal."
- L2. Parent presented S1 with examples, M15+H1, S4 costs, S5 budgets; user replied "si". No EMA/RVI EA in library or missions.
- L3. Mission root backend/var/missions/20261113-eurusd-h1-ema-rvi-cross-001 created from the CDMA template; source source/20261113-eurusd-h1-ema-rvi-001.mq5, design.json (8 examples, 5 params), pipeline axes extreme_bars 5..15 step 5 x sl_buffer_pips 0..4 step 2, sensitivity +-20% OAT on extreme_bars only (a percent perturbation of a 0 buffer is degenerate). check_source: static PASSED, 4 dependency probes (RVI main and signal buffers), portable, complexity 59, no market literals.
- L4. job-1 prepare_native exit1 only at build (template pins: complexity 63 and CDMA source sha). Everything before passed: profile 1 sha cec824b14ecdd999ddb5f7dbcf731ce065920c577c05649ede275e81a79e6eaa captured 2026-11-13T23:44:11Z (Darwinex-Demo, calc5 USD, spread 2 pts, swaps -8.0/+0.8, triple Wed), all 7 coverage windows missing_ranges=[], cost stress frozen as S4, prior check measured_count 0 (fp 00bb56e9...). Pins corrected to 59 / source sha 2a24d9de43f76013faca69b2142451ad10c43803a2d602cf2a0933af2147064e (unchanged since check_source); build_submission exit0; runner-prepare loads via canonical load_config; 0 campaigns; 0 terminal64. Launched job-2 shared runner.
- L5. job-2 exit1 after 42s: compile/static/smoke/semantic/mint passed, then drive admission refused (AdmissionInvalidRequestError): the optimization grid is centred on the effective default +-n_steps, so sl_buffer_pips default 0 gave -2 < min 0. Refused before the robustness config was bound; no IS/Model4/OOS. Design error (parent), not program error. -001 preserved as evidence.
- L6. Fix within approved S1: sl_buffer_pips default 2 so the grid is exactly {0,2,4}; magic 2026111303. New isolated mission backend/var/missions/20261113-eurusd-h1-ema-rvi-cross-002 (design 20261113-eurusd-h1-ema-rvi-002, candidate c002), source sha 6832073e089af75fcc7da88422a1ae45e00dc64e2d6447807676bcffcf508f0f, check_source PASSED/portable/complexity 59. Launched job-3: prepare_native then runner only if prep succeeded and 0 campaigns.
- L7. job-3 exit0 (27m57s). Profile sha 1c5570a72326ae27365fedf0768358eabc34f3d34d654241ce143aa327e07e39 captured 2026-11-13T23:52:33Z, spread 2 pts, swaps -8.0/+0.8, 7/7 windows complete, stress frozen as S4. H1 -002 REJECTED at optimization all_points_unprofitable (9 points, none profitable with >=30 trades); gate rejection (job exit3), no technical failure. Semantic VERIFIED 8/8 (23875 records, 0 violations). IS defaults (N10, buffer 2): net -1414.16, PF 0.88, 461 trades, DD 2085.36 (20.21%), win 29.07%, avg win 79.14 / loss -34.51, expectancy -3.07, stagnation 1360.7 d, final 8585.84, traded 2022-01-03..2025-10-30. No Model4/OOS. Launched job-4 publish_and_qualify (T4).
- L8. job-4 exit0: qualified (bind, publication, grant, post-mint Model1 smoke, refresh). Version v-ae68876377a7ab2ba485c696fb995c78, manifest f5b01d0d8efb88012895487078ea863686100ea609eb17e5a581c9ac788f8373, eligible_for_compatibility_execution True. Technical only, not demo approval.
- L9. prepare_library_runs.py create M15 -> backend/var/missions/20261113-eurusd-m15-ema-rvi-cross-001 (library mode exact version). Launched job-5: prep then runner if runner-prepare exists and 0 campaigns.
- L10. job-5 exit0 (22m48s). M15 profile sha cdf1bcce072e26f9fd9fdab346997cddc27d1dcc085ef7281880e0ef45ed84ae captured 2026-11-14T00:21:53Z, spread 2 pts, swaps -8.0/+0.8, 7/7 windows complete, stress frozen as S4. REJECTED at optimization all_points_unprofitable (9 points); gate rejection (exit3), no technical failure. Semantic VERIFIED 8/8 (95492 records); publication linked to v-ae68876377a7ab2ba485c696fb995c78 (no second registration). IS defaults: net -4864.59, PF 0.90, 1866 trades, DD 5511.38 (54.32%), win 29.15%, avg win 81.00 / loss -34.39, expectancy -2.61, stagnation 1371.8 d, final 5135.41. No Model4/OOS in any RUN.
- L11. Cumulative table (cumulative_table.py glob '*-ema-rvi-cross-00[12]', DB-derived, mode=ro): ▶ M15 RECHAZADO optimization -4864.59/0.90/1866/54.32%/29.15%; H1 -001 PARADA TÉCNICA drive (pre-correction source, buffer default 0, never published); H1 -002 RECHAZADO optimization -1414.16/0.88/461/20.21%/29.07%. T1-T6 done.
- L12. User (verbatim): "Run 4h". T7: prepare_library_runs.py TIMEFRAMES ('M15','H4'); created backend/var/missions/20261113-eurusd-h4-ema-rvi-cross-001 (library mode v-ae68876377a7ab2ba485c696fb995c78, same S2-S5, all 8 examples). Launched job-6 prep+runner.
- L13. job-6 exit0 (30m40s). H4 profile sha e03b3792ab33c37f5309809ad15fa15e576d09db0e4d8af6a484e2c06e7b5f1b captured 2026-11-14T01:04:47Z, spread 2 pts, swaps -8.0/+0.8, 7/7 windows complete, stress frozen as S4. Semantic VERIFIED 8/8 (5969 records, reverse-exit observed), mint linked to v-ae68876377a7ab2ba485c696fb995c78. Optimization passed; REJECTED at sensitivity profitable_neighbor_fraction 0.5 < 0.8 (gate rejection, exit3). IS defaults: net -309.48, PF 0.88, 113 trades, DD 641.08 (6.30%), win 35.40%, avg win 58.54 / loss -32.69, expectancy -2.74, stagnation 1125.4 d, final 9690.52. No Model4/OOS. Cumulative table: ▶ H4 RECHAZADO sensitivity -309.48/0.88/113/6.30%/35.40% plus prior rows. T7 done.
