# sma-two-groups-fan revision 3: ATR-scaled trailing, new version and fresh RUNs

Operator-approved strategy change (one rule) published as a new version of the existing EA,
followed by fresh unattended RUNs. Rev1/rev2 sources, missions, library version and results stay unchanged.

## Specs

- S1. Approved interpretation (user "si aprobado"): `sma-two-groups-fan` revision 3. Trailing distance =
  `trail_atr_mult` x ATR(14) (default 2.0, range 1.5-3.0) instead of fixed `trail_points` 50 (30-70).
  Grid axis `trail_atr_mult` {1.5, 2.0, 3.0} x `flat_atr_mult` {0.3, 0.5, 0.7}. Everything else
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
- T2 (S3-S5) EURUSD H1 rev3 mission: fresh DB, profile, cost freeze, authorization, runner; publish new version — route: parent — pending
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
