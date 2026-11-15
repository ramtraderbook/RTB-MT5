# Two groups of SMA — lifecycle correction

`strategy.mq5` is a portable corrected source example, not a published library
version and not an approved-for-demo EA. `design.example.json` describes its
verification claims; its identifier is an example, not a new mission identity.

The original evaluated rev1 remains unchanged in its mission workspace. This
correction preserves SMA periods, parameters, sizing, SL, trailing and signal
rules. It changes lifecycle ordering only:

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

Any publication or evaluation must use a fresh authorized revision, native
verification and the existing library/mission lifecycle. Do not overwrite the
published rev1, remint old candidates, renew spent budgets, or reinterpret the
old measurements as corrected-strategy results.
