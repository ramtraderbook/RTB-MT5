# sma-two-groups-fan revision 3: ATR-scaled trailing, new version and fresh RUNs

Operator-approved strategy change (one rule) published as a new version of the existing EA,
followed by fresh unattended RUNs. Rev1/rev2 sources, missions, library version and results stay unchanged.

## Specs

- S1. Approved interpretation (user "si aprobado"): `sma-two-groups-fan` revision 3. Trailing distance =
  `trail_atr_mult` x ATR(14) (default 2.0, range 1.5-3.0) instead of fixed `trail_points` 50 (30-70).
  Grid axis `trail_atr_mult` {1.5, 2.0, 2.5} x `flat_atr_mult` {0.3, 0.5, 0.7} (user-selected, L5; the approved {1.5, 2.0, 3.0} is not expressible because axes are symmetric around the default). Everything else
  unchanged: SMA fans, flat filter ATR14 x 0.5, emulated stop entry with 3-bar expiry, signal-bar SL
  with 50-point minimum, USD 50 risk, one position, no TP, SMA3/15 cross or opposite-signal exit.
- S2. Approved examples (hypothetical): long EURUSD H1 at 1.0850 with ATR(14) 0.0020 -> trailing 0.0040
  from price, only tightened; a 25-pip pullback does not close; close at the bar close where SMA3
  crosses below SMA15 or when the trailing is touched. No-action: same position, 30-pip pullback, no
  cross -> no close.
- S3. Publish as a new version of the same EA (`strategy-20261115-eurusd-h1-smafan-001`) through
  `authored_revision`; never duplicate the EA or overwrite prior versions/results.
- S4. Fresh budgets per RUN: 32 Model1, 2 Model4 revalidations, 1 OOS, 1 drive, 0 retries, 24 h.
  Windows, capital, risk, Monte Carlo and cost policy as in odd/tasks/run-eurusd-sma-two-groups-fan.md S2-S6.
- S5. Start authoring when the day's MT5 agent log is small (MetaTester recreates it near 1 GiB,
  odd/tasks/strategy-library-authored-revisions.md L43).
- S6. Sequence: EURUSD H1 authored, then EURUSD M15 and XAUUSD/XTIUSD/GBPUSD/USDJPY H1/M15 reusing the
  exact published rev3 version; per-RUN closure plus cumulative table.

## Tasks

- T1 (S1-S2) Rev3 source, design example, README, tests; offline + controlled native checks — route: parent — DONE — commit: see L4
- T2 (S3-S5) EURUSD H1 rev3 mission: fresh DB, profile, cost freeze, authorization, runner; publish new version — route: parent — in progress
- T3 (S4-S6) Remaining nine library RUNs and cumulative closures — route: parent — pending

## Log

- L1. User request verbatim: "cambia la estrategia,  nueva version y vamos con los run". Parent proposed
  rev3 (S1-S2) per docs/AUTHOR_INTENT_CONFIRMATION.md; user: "si aprobado".
- L2. Motivation (rev2 telemetry, same source/window): positions held at bar close on 154 of 23,875 bars,
  zero with an adverse SMA3/15 cross or opposite setup; checked-exit unobservable and mint refuses.
  Parameter values chosen before any rev3 measurement.
- L3. T1: two new source/design rules observed RED (2 failed) on rev2, then GREEN after editing
  strategy.mq5 (ATR cached from the evaluated closed bar; no trailing until a valid ATR exists),
  design.example.json, README and the native harness reset (g_trail_atr). Native test source pin updated to
  rev3 SHA b39a57fc006fe711e4e945e91f1f7ee16ae165668e3f9fcbbca1e06343e422e3. Offline: 17 passed, 2 native
  deselected; Ruff clean. Controlled native job30 launched, evidence root
  backend/var/strategy-corrections/sma-fan-rev3-native-20261116-001.
- L4. Native job30 exit0 (18.3s): production 28/28 cases passed; early-return negative control exactly the 12 expected failures (cases 0,1,10,11,12,13 x both sides). Source b39a57fc..., function block 91c375fb608add4bfec454ca3ebc4f94fb866d9c25e878effcee72357b001547. Controlled extracted-function execution with fake trade wrappers, not whole-EA/broker or performance proof. Risk: none (EA source change covered by source, static and native lifecycle checks).
- L5. Optimizer axes are base +/- k*step around the design default, so {1.5,2.0,3.0} cannot be pinned. Asked the user (write-once pin); user selected "{1,5; 2,0; 2,5} — recomendado" (9 points, all inside the approved range).
- L6. Mission backend/var/missions/20261116-eurusd-h1-sma-fan-003 created exclusively: campaign 20261116-eurusd-h1-sma-fan-003, design 20261116-eurusd-h1-smafan-003, candidate 20261116-eurusd-h1-sma-fan-c003. Declarations copied from mission 002 (profile declaration, prior/freeze helpers); profile-preparation revision 3 + parameter policy; pipeline: cost_stress removed pending fresh freeze, sensitivity strategy/revision 3, trail_atr_mult perturbation (+-20%, 0.5-5.0) and eligible parameter (real, baseline 2.0, ATR multiple), axis step 0.5 n_steps 1 [1.5,2.5]. design.json from design.example.json (validated). Source copy SHA b39a57fc... No results, costs or authorization copied. init-db exit0, zero campaigns. Main-DB coverage-only prior check: 0 registered / 0 measured, deflation trial 1 (the earlier isolated rev1/rev2 missions are not in the main DB; family rerun remains authorized). MT5 agent day log 20261116.log ~56 MB at launch. Doctor capture job31 launched.
- L7. Doctor job31 exit0 (5m30s): profile 1, SHA d36688b05f00b67739778014547891a95de1c434abb9e218318aaf726691adbb, no real-tick gaps; ready=false only because no campaign is bound yet. Approved freeze_costs.py exit0 (same incremental scenario: spread +0..3 points, swap +0..8.1 USD/lot/night, 00:00 cutoff, Wednesday x3). Bundle/authorization/runner created exclusively and validated by the shared loader: expiry 2026-11-17T11:38:07Z, budgets 32/2/1/1/0/86400s, authored_revision parent v-99b6a9b4.../manifest 1c935e4d..., zero campaigns before launch. Agent day log 56.5 MB. Shared runner launched as job32.
- L8. Runner job32 exit0 after 4m45s, Outcome NEEDS_DECISION, reason technical_execution_failure. Compile/static/smoke/semantic/mint/generation/in-sample passed. Semantic VERIFIED with all seven examples, including checked-exit VERIFIED (44 matches, 44 exit evidence) — rev3 fixed the unobservable exit. Mint passed and the child was indexed under the SAME EA strategy-20261115-eurusd-h1-smafan-001 (publication pending: missing operator metadata; no duplicate EA). IS default parameters (Model1, 2022-01-01..2025-10-31, USD 10,000): net -3,262.43, PF 0.71, 396 trades, max DD 36.43%, return/DD -0.85, stagnation 1,128 days, win 29.04%. OOS not reached/not spent.
- L9. Drive job 7b8b277b... failed during the first SCREENING_MODEL1 point's post-run M1 identity probe: ProcessLaunchError "owned market-data API could not initialize" (process.py:2121, single mt5.initialize). Terminal journal C:/MT5/Research-01/logs/20261116.log at 06:42:51 local: "authorization on Darwinex-Demo failed (Service is not available)"; the two preceding launches at 06:41/06:42 authorized normally. Cause: transient broker-side service outage, external. Candidate stays BACKTESTED; reservations DRIVE_ADMISSION 1 and MODEL1 7 consumed; no Model4/OOS. No terminal64/metatester running afterwards. Zero-retry authority forbids an automatic re-drive; recovery needs explicit user authority. Cumulative closure written to the mission evidence.
