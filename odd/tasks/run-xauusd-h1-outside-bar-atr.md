# Outside Bar EMA9 revision 2 (ATR-normalized) — XAUUSD H1 RUN
Operations only; revision 2 is a new library entry; revision 1 stays closed and intact.
Evidence: `backend/var/missions/20261103-xauusd-h1-outside-bar-atr-001`.

## Specs

- S1: "ahora probemos para 1h XAUUSD"; "si dale aprobado vamoa con revisión . cierra la revi1 y mira que rodo este publicado".
- S2: "si" — approval of `outside-bar-ema9-portable` revision 2 (L1): rev1 rules with distance High1−EMA1 ≥ 1.0×ATR14 (SELL mirrored) and slope angle atan(ΔEMA/(0.2×ATR)) > 30°; XAUUSD H1, same IS/OOS, USD10000, USD50 risk, MC DD25%/P10 1%/ruin 75% at 5%; single attempt, close rev2 if rejected.
- S3: Costs and native access still need their own approval (not yet given).

## Tasks

- T1 [S2] inline, done (L2): author generic rev2 EA, declarations, offline static/portability; commit: n/a.
- T2 [S1,S3] inline, done (L3-L5): external-target grant, native XAUUSD facts, official sources, cost proposal/approval; commit: n/a.
- T3 [S1-S3] inline, done (L6-L7): profile capture, freeze, single runner launch, canonical closure; commit: n/a.

## Log

### L1 — rev2 interpretation approval

Presented `outside-bar-ema9-portable` revision 2 (unchanged rev1 rules; ATR14 on key candle; distance ≥ 1.0 ATR param 0.5–2.0; slope atan(ΔEMA/(0.2 ATR)) > 30° i.e. ΔEMA ≥ 0.115 ATR/bar; new library entry; single XAUUSD H1 attempt). Hypothetical examples: buy (outside bar C 2658 > 2650, L 7 above EMA 2632, H 30 ≥ ATR 8, ΔEMA 1.6 → 45°, SL 2639, ~0.02 lot); no-trade (ΔEMA 0.5 → 17°, or H only 6 above EMA); exit (bearish engulfing). User: "si".

### L2 — authored and offline-checked

`strategy.mq5` derived from rev1 source by exact replacements: added `atr_closed` dependency (PERIOD_CURRENT, shift1), iATR handle, InpATRPeriod/InpMinEmaDistanceATR/InpSlopeScaleATR; pip unit removed (no pip references remain). Design bounds widened deliberately so future publication can expose them (EMA 5–21, ATR 7–28, distance 0.5–2.0, slope 15–60, scale 0.1–0.5); OAT ±20% on EMA/ATR period/distance/slope. Static passed (0 findings); prior attempts (root research.db mode=ro) fingerprint 6cbf1424…, measured 0; complexity 78; offline portability passed. XAUUSD profile templates from 20261031-xauusd-h1-holy-grail-001 (commission 0.0025% nominal per order, metal sessions). cost_stress absent until approval.

### L3 — external-target grant

User: "si autorizo" — the same three targets (Research-01 native observation/capture/compile/backtests, MetaQuotes Common native checks, program signer without disclosure) for this XAUUSD H1 rev2 RUN; no trading or foreign-process control; costs still need approval.

### L4 — native facts, official source, cost proposal; profile capture launched

Job10 (observer copied from the EURUSD helper with EURUSD→XAUUSD sed) observed native facts but its calendar probe failed: the sed also rewrote ORIGIN to a nonexistent `20261031-xauusd-...` probe path (FileNotFoundError before compile, no orders); evidence kept as `evidence/native-cost-observation.json` (needs_decision). Corrected helper `observe_native_costs_retry1.py` (ORIGIN fixed, new evidence/EA filenames, no overwrite); job11 exit0/26s: 2026-11-04T01:03Z Darwinex-Demo/USD; XAUUSD point0.01, digits2, contract100, spread53 (54 in job10), calc2, profit/margin USD, swap_mode1 -54.7/+29.3, triple3, calendar [1,1,3,1,1,0,0], 0 orders/deals.
Official commodities table (update 03/11/2026 17:36 UTC): 100 XAU, tick value 1 USD, swaps -54.70/+29.30 USD (changed from -56.20/+30.80 on 30/10), 0.0025% order value per order, 17:00 NY daily, Wednesday triple, spread 0.54 pips snapshot. `evidence/official-cost-sources-20261103.json`.
Proposal `preparation/proposed-cost-stress.json` PROPOSED_NOT_APPROVED: +0..26.5 spread points, +0..27.35 USD/lot/weighted night, server 00:00 [0,1,1,3,1,1,0]; parse passed. Isolated DB schema 97, 0 campaigns/profiles, 0 running targets. Launched job12 Doctor profile-only capture.

### L5 — cost scenario approved

User: "si" to XAUUSD H1 extra spread 0..26.5 points and adverse swap 0..27.35 USD/lot/weighted night, server 00:00 [0,1,1,3,1,1,0], Wednesday triple; current-rate scenario, not historical calibration; commission is percentage of order value, never double-charged. Freeze waits for job12's stored profile.

### L6 — profile READY, frozen, single runner launch

Job12 Doctor exit0/10m50s, stderr empty; profile1 completed, all seven windows covered with no missing ranges (IS 1355624/1355624, OOS 331325/331325). Finalizer (EURUSD H1 helper adapted; no EURUSD remnants): XAUUSD selectable with windows, USD/Darwinex-Demo/10000, swaps -54.7/+29.3, triple3, profit USD calc2; approved cost_stress frozen; cost compatibility + distribution-v1 passed; drafts normalized to date-first id. Stored profile `6ff57600f7a884b6436f9125db4c0e382a74fec2d089f6975b181a5ab4ab860f`, source `114916da...fd2a`. Prelaunch hashes match, 0 campaigns, 0 running targets. Launched job13 shared runner (authored mode), candidate `20261103-xauusd-h1-outside-bar-atr-candidate-001`.

### L7 — terminal native economic rejection; revision 2 closed

Job13 exit0/3m15s, stderr empty. Mission REJECTED (native economic); candidate `20261103-xauusd-h1-outside-bar-atr-candidate-001` CANDIDATE_REJECTED, driver exit3. Compile/static/smoke (22)/semantic (VERIFIED, 22666 records, 0 violations, 0 refuted)/mint passed. Reason `optimization:rejected:all_points_unprofitable:points=1:min_trades=30`.
Canonical IS: net -196.21, gross 2800.96/-2997.17, PF 0.93, return/DD -0.15, 96 trades/192 deals, DD 1270.18/12.36%, stagnation 1244.33 d, expectancy -2.04, win 26.04%, avg win 114.62/loss -40.80, final 9803.79; traded 2022-01-06 08:00..2025-10-21 05:00; USD source-evidenced. 0 OOS/MC; 6 MODEL1 + 1 drive. Reports HTTP 200. Library `strategy-20261103-xauusd-h1-outside-bar-atr-001` indexed, publication pending (metadata needs user confirmation). Predeclared single attempt reached: revision 2 closed. No program code changed. Risk: none.
