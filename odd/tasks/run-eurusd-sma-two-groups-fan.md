# RUN EURUSD H1/M15 + multi-asset — Two groups of SMA (sma-two-groups-fan rev1), unattended

Operational record for unattended full-pipeline RUNs of one new portable EA. H1 is authored once and
published to the library; every other RUN reuses the exact qualified library version (no second registration).
Procedure template: backend/var/missions/20261114-eurusd-h1-ha-tdi-h4ctl-001/preparation/ and odd/tasks/run-eurusd-ha-tdi-h4ctl.md.

## Specs

- S1 Interpretation (approved "ai"/"si", L2): `sma-two-groups-fan` rev1.
  - Fast SMA 3/5/8/10/12/15 and slow SMA 30/35/40/45/50/60 on close, chart timeframe (`PERIOD_CURRENT`).
  - Signal bar [1] = first closed bar where all twelve SMAs rise ([1] > [2]) and both groups are strictly ordered (BUY 3>5>8>10>12>15 and 30>35>40>45>50>60; SELL mirror).
  - Flat filter: |SMA30 - SMA60| >= flat_atr_mult (0.5) x ATR(14). News/"speculation" not implementable (disclosed).
  - Emulated stop entry: market on the first tick breaking the signal-bar high (BUY) / low (SELL) within pending_expiry_bars (3); cancelled by SMA3/SMA15 cross against it or expiry.
  - SL = signal-bar low/high, at least 50 points from the level; no TP; lot for USD 50 projected price-stop risk; max 1 position.
  - Trailing at trail_points (50, range 30-70) from price, only tightened.
  - Exit at the close of the bar where SMA3 crosses SMA15 against the position; an opposite signal closes and arms the opposite entry.
  - Axes: trail_points {30,50,70} x flat_atr_mult {0.3,0.5,0.7}. SMA periods fixed.
  - Example action (hypothetical): H1 fresh rising fan on [1] (H 1.0850 / L 1.0830), spread > 0.5 ATR -> BUY when ask reaches 1.0850 within 3 bars, SL 1.0830.
  - Example no-trade (hypothetical): same fan with |SMA30-SMA60| < 0.5 ATR -> no entry armed.
  - Portable: no symbol/timeframe/date hardcoded.
- S2 Market/windows: EURUSD H1 (authored) and M15 (library reuse). IS 2022-01-01..2025-10-31, OOS 2025-11-01..2026-08-30. Capital USD 10000 Darwinex-Demo.
- S3 Monte Carlo policy: max drawdown 25% (P95); P10 net profit >= 1% of starting capital; ruin = loss of 75% of capital in at most 5% of simulations.
- S4 Costs: previously approved method (baseline commission/spread/native swaps not recharged; incremental stress spread +0..3 points, swap +0..8.1 USD/lot/night, broker 00:00 cutoff, Wednesday triple), revalidated against a fresh native profile and frozen before evaluation; changed/missing facts pause. Never adjusted after results.
- S5 Budgets per RUN: 32 Model1, 2 Model4, 1 final OOS, 1 drive, 0 retries, 24 h. desatendido, screening off, OOS spend pre-authorized, measured-family rerun pre-authorized.
- S6 Closure: normal closure per RUN plus ONE database-derived cumulative table of every RUN of the same EA/version:
  `| Activo | TF | Resultado | Etapa del rechazo | Neto IS (USD) | PF | Trades | DD máx | Win rate |`, new RUN marked ▶, pending "en curso", OOS columns "Neto OOS", "PF OOS", "Trades" when any RUN reaches OOS; 2-3 reading lines, no parameter choice.
- S7 After EURUSD: library RUNs M15 and H1 on XAUUSD, XTIUSD, GBPUSD, USDJPY (L3), same S2-S6 windows/risk/MC, per-asset previously approved cost rules.

## Tasks

- T1 (S1) Author portable source + design + offline checks in mission H1 root — route: parent — DROPPED: rev1 failed lifecycle fidelity (L10); preserve evaluated source; authorized correction tracked separately in odd/tasks/sma-fan-lifecycle-correction.md — commit: none
- T2 (S2-S5) Native preparation H1: empty DB, prior check, Doctor profile, cost freeze, bundle/auth/runner — route: parent — DONE — commit: closure evidence in this document
- T3 (S1-S5) Launch H1 shared runner, closure — route: parent — DONE — commit: closure evidence in this document
- T4 (S1) Publish/qualify H1 version once in library — route: parent — DONE — commit: closure evidence in this document
- T5 (S2-S5) M15 EURUSD RUN via library mode exact version — route: parent — DONE — commit: closure evidence in this document
- T6 (S7) Library RUNs M15/H1 on XAUUSD, XTIUSD, GBPUSD, USDJPY — route: parent — DONE (persisted outcomes only; source defects invalidate strategy-fidelity acceptance, L10) — commit: none
- T7 (S6) Final closure + cumulative table — route: parent — DONE (Needs your decision: correction/new research authority, L10) — commit: none

## Log

- L1. User request (verbatim, 2026-11-15): "Hola, vamos a lanzar el pipeline/campana/ flujo completoo, para la estrategia en lenguaje natural/codigo que te voy a compartir mas adelante... [same standing package text as odd/tasks/run-eurusd-ha-tdi-h4ctl.md L1: IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30; TimeFrame: M15, 1 hora; Activo: EURUSD; Riesgo 50$ por operacion; desatendido; EA general; Montecarlo 25% / P10 1% / ruina 75% 5%; costos investigados; tabla acumulada] Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): Two Groups of SMA Indicators: “short” group — SMA with periods of 3, 5, 8, 10, 12, 15, at closing price (red); “long” group — SMA: 30, 35, 40, 45, 50, 60; close (blue).

BUY: the “slow” group goes up, and the MAs are in the following order: 30-35-40-45-50-60; the “fast” group also goes up in the strict order: 3-5-8-10-12-15; Buy Stop is put on the max signal candle.

SELL: “slow” and “fast” groups go down (MA is in the strict order); Sell Stop is put on the min signal candle.

Special conditions: TF for analysis and control of the transaction is H4 and higher. SL is on max/min of the signal candle, then trailing with a step of 30-70 points. We do not trade during flat and speculations.

Exit or reversal: is by SL/TP or at the close of the candle after crossing the MA in the “fast” group."
- L2. Parent presented sma-two-groups-fan rev1 (emulated stop entry recommended over native pending path). User replied "ai" then "si" (2026-11-15). Engram #15341.
- L3. User (verbatim, 2026-11-15): "luego Run XAUUSD,  XTIUSD,  GBPUSD y USDJPY en 15M y 1h".
- L4. T1 done inline: source/20261115-eurusd-h1-smafan-001.mq5 sha256 55411579dddd5db1ccaeac97c07228563d24f595f56830c8160e14008f635616; STATIC_PASSED True, PORTABLE True, 13 probes M15/H1, complexity 47, no market literals. Design 6 acceptance examples (long/short entry, flat blocks, continuation not fresh).
- L5. T2: first prepare failed (sensitivity eligible numeric_type "float"; schema requires "real"), corrected, empty DB recreated. Retry exit0 (5m39s): prior attempts measured 0 (trial_count_for_deflation 1); profile captured 2026-11-15T10:36:51Z, sha eaf39954...; native facts unchanged (calc 5, USD/USD, spread 2 pts, swaps -8.0/+0.8 pts, Darwinex-Demo); approved stress frozen. Bundle/auth (expires 2026-11-16T10:36:53Z)/runner built. Launched H1 runner (job-3).
- L6. job-3 runner exit0 (15m55s): EURUSD H1 REJECTED at optimization (all_points_unprofitable, 9 points, min 30 trades); job exit3 gate rejection, not technical. compile/static/smoke/semantic (VERIFIED 6/6, 23817 records)/mint/IS passed. IS defaults (trail 50, flat 0.5, expiry 3): net -3225.66, gross 2973.91/-6199.57, PF 0.48, 503 trades/1006 deals, DD 3279.22 (32.79%), ret/DD -0.98, stagnation 1396.2 d, exp -6.41, win 28.03%, avg 22.28/-14.78, final 6774.34, traded 2022-01-12..2025-10-28. 0 M4/OOS. Launched publish (job-4).
- L7. T4: publish attempt 1 refused before any MCP call (template source digest pin; events []), archived in evidence/publish-attempt-1-digest-pin/. Attempt 2 exit0: qualified (technical only), version v-99b6a9b4ff467465eb4ee08931c599d4, manifest 1c935e4d76f073a5739aeee267ad331cf298949f0e6118dea37d9df74cedc653. Library/multi-asset scripts pinned to it; created EURUSD M15 target and 8 multi-asset targets (XAUUSD/XTIUSD/GBPUSD/USDJPY x M15/H1). Launched EURUSD M15 prep+runner (job-7).
- L8. job-7 exit0 (21m35s): EURUSD M15 library RUN (linked reuse-20261115-eurusd-m15-smafan-run-001-candidate-...-c001) REJECTED at optimization (all_points_unprofitable, 9 points); exit3 gate rejection. Semantic VERIFIED 6/6 (95240 records). IS defaults: net -9041.45, gross 4609.79/-13651.24, PF 0.34, 834 trades/1668 deals, DD 9043.14 (90.43%), ret/DD -1.00, stagnation 1354.7 d, exp -10.84, win 26.14%, avg 22.32/-19.35, final 958.55, traded 2022-01-05..2025-09-16 (last trade before window end). Launched multi-asset chain (job-8).

- L9. Multi-asset chain job-8 completed after 3h18m, 2026-11-15T14:34:22Z. All eight native preparations and runners completed; all candidates rejected at optimization with `all_points_unprofitable:points=9:min_trades=30`, job exit3. All eight have linked reuse of v-99b6a9b4ff467465eb4ee08931c599d4 and semantic VERIFIED 6/6, no OOS rows, no winner-revalidation. Read-only canonical `_window` summaries were extracted from each mission DB via preparation/closure.py. Cumulative table includes all ten RUNs. This describes stored outcomes, not strategy fidelity.
- L10. Independent closure verification (gentle-ai-verify mwhxrw8i-1-wa36, parent source spot-check): source SHA still 55411579dddd5db1ccaeac97c07228563d24f595f56830c8160e14008f635616. CONFIRMED source defects: OnTick lines 169-183 return for an owned position before new-bar processing (215) and cross/opposite-signal exits (270-271,298-305); thus normal held positions skip these exits and telemetry. Armed dispatch (185-211) occurs before expiry/cancellation (274-278), permitting a dispatch on a cancellation/expired boundary. Six acceptance examples check emitted signal consistency, not execution lifecycle, and have no expected_exit. No executable verifier tests or new native runs were performed. These ten measurements describe the defective implementation, NOT a valid economic rejection of the approved strategy. Earlier chat claims of clean technical flow and unqualified strategy conclusions are superseded. Preserve all historical evidence and published version; no source/library rewrite, automatic rerun, repinning or budget renewal. Needs human decision: bounded correction of these two defects with lifecycle regression checks and independent verification, then separately scoped fresh mission authority if evaluation is requested. T1 reopened/blocked; T6/T7 operational closure complete with this explicit limitation. No commit/push performed. Risk: item 6 (existing semantic examples missed lifecycle defects).

- L11. User asked whether program vs EA correction was needed and forbade per-EA/asset engine tailoring; approved correction with "si aprobado". Continued in odd/tasks/sma-fan-lifecycle-correction.md on fix/sma-fan-lifecycle. Rev1 remains defective and preserved; T1 superseded/dropped, not retrospectively accepted. New portable revision2 source is separate and unqualified; no new native research, library overwrite or historical result rewrite authorized by this correction.

- L12. Authorized source correction completed separately in30048256. Corrected portable source backend/mql5/strategies/sma_two_groups_fan/strategy.mq5 (SHA038f8637...) is a NEW unpublished/unevaluated revision, not an overwrite of rev1 or proof of new research results. Final508 focused/static/semantic tests passed; independent source review accepted after a README-link correction; compile-only comparison0 errors and same5 pre-existing kernel warnings. New generic lifecycle guide is procedural, not a new automatic gate. All ten original RUN outcomes, library version and source remain unchanged.
