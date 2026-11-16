# Two groups of SMA — revision 3 (ATR trailing)

`strategy.mq5` is a portable corrected source example, not a published library
version and not an approved-for-demo EA. `design.example.json` describes its
verification claims; its identifier is an example, not a new mission identity.

Revision 3 (operator-approved) changes one rule: the trailing distance is
`trail_atr_mult` x ATR(14) of the last evaluated closed bar (default 2.0, grid
1.5/2.0/3.0) instead of fixed `trail_points` (50). Revision 2 telemetry on
EURUSD H1 showed the 50-point trail closing positions intrabar, so the SMA3/15
cross exit was never reached (0 of 154 bars held at close); a fixed point
distance is also not portable across symbols. No trailing is applied until a
closed bar supplied a valid ATR. Every other rule is unchanged.

The original evaluated rev1 remains unchanged in its mission workspace, and rev2
is preserved in git history and in its mission copy. The rev2 lifecycle
correction (retained here) preserved SMA periods, parameters, sizing, SL,
trailing and signal rules, and changed lifecycle ordering only:

- Held-position trailing cannot bypass closed-bar exit/reversal processing.
- A new bar's expiry and invalidation checks precede an armed entry's trigger.
- Failed bar evaluation blocks stale entry dispatch for the remainder of that bar.
- Close-and-rearm requires a checked flat book, including no pending orders.

`exit` telemetry reports checked flatness after an exit request, not an assumed
fill and not all events on a bar. The example adds an `expected_exit` claim using
`exit_checked` and `exit_requested`. This claim still needs target-owned native
verification; source-contract tests cannot verify that the exit occurs in MT5.

## Checks and use

Run from the repository root with the pinned interpreter:

```text
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_flow_sma_fan_lifecycle.py
```

These checks constrain this source and use the public static-check and dependency
interfaces; they are not a general control-flow analyzer or native runtime proof.
See [generic lifecycle verification](../../../../docs/EA_LIFECYCLE_VERIFICATION.md).

For native compilation, copy `strategy.mq5` into a separate preparation workspace's
`Experts/` directory and the audited kernel headers into `Include/RTB/`, as the
existing generation scaffold does. Relative includes are intentionally retained.
Compilation does not run the Strategy Tester or establish broker behavior.

## Controlled native lifecycle check

The opt-in test below executes extracted, source-bound `OnTick` and its four
helpers in MQL5, with synthetic observations and fake trade wrappers incapable
of sending broker orders. It covers 14 scenarios in both directions and an
early-return negative control. It is not whole-EA initialization, real-kernel,
broker execution or performance proof. Run only under explicit native validation
authority on the registered research terminal:

```bash
RTB_SMA_FAN_NATIVE_OPT_IN=1 ./.venv/Scripts/python.exe -m pytest -q -s \
  -m real_terminal backend/tests/test_flow_sma_fan_native.py
```

The ordinary zero-trade smoke verdict is expected to fail; fixture case evidence
is assessed separately. This never creates a campaign or spends a campaign's OOS.
Parent-owned execution may retain source, binary, compile log and diagnostics in
an exclusive new folder under `backend/var/strategy-corrections/` by setting
`RTB_SMA_FAN_NATIVE_EVIDENCE_ROOT`. Missing or contradictory cases fail the test.

Any publication or evaluation must use a fresh authorized revision, native
verification and the existing library/mission lifecycle. Do not overwrite the
published rev1, remint old candidates, renew spent budgets, or reinterpret the
old measurements as corrected-strategy results.
