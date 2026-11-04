# Outside Bar EMA9 — publish once, then EURUSD M30 library RUN
Operations only: publish the existing H1-authored entry, qualify it, then run the exact version on M30.
Evidence: `backend/var/missions/20261103-eurusd-h1-outside-bar-001` (publication) and `backend/var/missions/20261103-eurusd-m30-outside-bar-001` (RUN).

## Specs

- S1: "ahora probamos en time frame 30 minutos" — EURUSD M30, same EA, IS/OOS, risk and MC policy as the H1 RUN (odd/tasks/run-eurusd-h1-outside-bar-unattended.md S2-S5).
- S2: "si" — approval of publishing `The Outside Bar (EMA9)` with the displayed strategy/version descriptions and supported inputs InpEMAPeriod int 5..21, InpMinEmaDistancePips float 3..10, InpMinSlopeDegrees float 15..60, and running M30 on that exact version (L2).

## Tasks

- T1 [S1] inline, done (L3): external-target grant for this RUN and cost scenario decision; commit: n/a.
- T2 [S2] inline, done (L4-L5): register version, post-mint qualification smoke, qualified readback; commit: n/a.
- T3 [S1] inline, done (L5-L6): M30 profile capture, cost freeze, previews, library mission freeze; commit: n/a.
- T4 [S1] inline, done (L7): single runner launch and canonical closure; commit: n/a.

## Log

### L1 — request

User: "ahora probamos en time frame 30 minutos".

### L2 — publication and M30 approval

Presented: library entry `strategy-20261103-eurusd-h1-outside-bar-001` is indexed, publication pending (missing metadata); library mode needs a qualified version, authored re-run would duplicate the entry. Proposed metadata: name `The Outside Bar (EMA9)`; strategy_description "Closed-bar outside-bar breakout in the EMA9 trend: key candle clear of the EMA, minimum EMA distance in pips and minimum EMA slope angle (1 pip/bar = 45°). Next-bar market entry, stop at key-candle extreme, exit on opposite engulfing/outside-bar reversal; one position; chart symbol/timeframe. USD50 projected price-stop risk plus costs; not a guaranteed realized-loss ceiling."; version_description "v1: approved outside-bar-ema9-portable revision 1. Native EURUSD H1 compile/static/smoke/semantic passed; that RUN was rejected at optimization (IS net −981.67), not approved for demo. Every target RUN requires its own native evidence."; supported inputs EMA 5..21, distance 3..10, slope 15..60; kernel inputs fixed. Disclosed: pip-per-bar angle makes 30° stricter on M30. User: "si".

### L3 — grant and conditional cost reuse

User: "si autorizo" — the same three external targets (Research-01 native capture/compile/backtests, MetaQuotes Common native checks, program signer without disclosure) for the post-mint qualification and the EURUSD M30 RUN; no trading or foreign-process control. Cost: reuse the exact H1-approved scenario (+0..3 spread points, +0..3.95 USD/lot/weighted night, server 00:00 [0,1,1,3,1,1,0]) only if the M30 native capture confirms the same facts (swaps -7.9/+0.8, calendar, profit USD/calc5); any change stops for a new proposal.

### L4 — publication refused, ranges narrowed with approval

First register_strategy_version refused (PublicationContractError: supported input may narrow, never widen, the frozen design bounds 7..11 / 4..8 / 24..36); nothing written. Explained the EA is generic (source has only _Symbol/_Period/PERIOD_CURRENT; portability passed) and the refusal concerns input ranges only. Flagged inconsistency: original text says M15; H1 loosens the 5-pip/30° filters; M30 is closer to the original. Proposed predeclared attempt limit: M30, then M15 once, then close the family; majors only for other assets. User: "Sí quiero probar la estrategia en time frame de treinta minutos" and wants it published. Publishing with design ranges (publish_v1b.py, evidence prefix v1b-).

### L5 — published and qualified; M30 profile capture launched

publish_v1b (job5) exit0/17s: register_strategy_version published `strategy-20261103-eurusd-h1-outside-bar-001` version `v-9ad75ce5aadd7384be058dd2089c0647`, manifest `2a4c962ee3d3e221fdc3c506095d73a985bfe2f7523c30274b1677cae2e56def`; initial smoke stale (mint instrumentation), post-mint grant `pmv-a5f084df...` + native smoke passed (148 trades), re-register linked; qualified True (compile/static/smoke/semantic passed, 9 VERIFIED, 23875 records). GET /strategy-library?name= returns it qualified; degree sign stored as U+00B0 (earlier mojibake was console decoding only). Evidence `20261103-eurusd-h1-outside-bar-001/evidence/v1b-*.json`.
M30 mission: prepare_profile_declarations (design M30, library spec, cost_stress removed, criterion kept, prior measured 0); isolated DB rtb.api --init-db schema 97, 0 campaigns/profiles, 0 running targets. Launched job6 Doctor profile capture.

### L6 — M30 profile READY, frozen, single runner launch

Job6 Doctor exit0/5m57s, stderr empty; profile1 completed, all seven windows covered without missing ranges (IS 1418957/1418957, OOS 348041/348041). Finalizer: get_selectable M30 with windows, USD/Darwinex-Demo/10000, native swaps -7.9/+0.8, triple3, profit USD calc5 unchanged → H1 scenario reused and frozen (`evidence/cost-policy-freeze.json`); cost compatibility + distribution-v1 passed. Previews LONG/SHORT compatible/executable, all ten criteria compatible incl. timeframe and supported_inputs. Stored profile `f11974590750ca60b0b2b58dad84646738340206219ec89190fef03f2e0155be`, runtime `cff1a9f6...abcc8`, pipeline `e0c303b6...0981`. Prelaunch hashes match, 0 campaigns, 0 running targets. Launched job7 shared runner (library mode), candidate `20261103-eurusd-m30-outside-bar-candidate-001`.

### L7 — M30 terminal native economic rejection; RUN closed

Job7 exit0/3m18s, stderr empty. Mission REJECTED (native economic); candidate `20261103-eurusd-m30-outside-bar-candidate-001` CANDIDATE_REJECTED, driver exit3 gate rejection. Library mode linked exact version (`reuse-20261103-eurusd-m30-outside-bar-001-candidate-...`); compile/static/smoke (88)/semantic (VERIFIED, 47749 records, 0 violations, 0 refuted)/mint passed; durable_authority unavailable warning retained. Reason `optimization:rejected:all_points_unprofitable:points=1:min_trades=30`.
Canonical IS: net -1255.43, gross 6376.87/-7632.30, PF 0.84, return/DD -0.50, 262 trades/524 deals, DD 2523.75/25.24%, stagnation 1392.39 d, expectancy -4.79, win 29.77%, avg win 84.52/loss -37.48, final 8744.57; traded 2022-01-06 01:00..2025-10-24 09:26:40 (broker time); USD source-evidenced. 0 OOS/M4/WF/sensitivity/MC; 6 MODEL1 + 1 drive. Reports HTTP 200. `evidence/final-closure.json`. Correction: L4 predicted fewer M30 trades; measured 262 vs 148 on H1 (twice the bars outweighed the stricter slope filter). No program code changed. Risk: none.
