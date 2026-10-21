# Stop after the in-sample measurement

Set `"stop_after_in_sample": true` at the top level of an otherwise complete
pipeline profile to request the canonical driver's in-sample checkpoint.
Omission and explicit `false` retain the normal pipeline. Only JSON booleans
are accepted; `null`, numbers and strings are refused.

## What happens

The driver performs eligible compile/smoke/in-sample work. If the candidate
reaches persisted `BACKTESTED`, it returns `OPERATOR_DECISION_REQUIRED` with
`retry_hint="confirm-in-sample-checkpoint"` before optimization, robustness,
Model4 or OOS. Existing in-sample evidence and reports are retained. Normal
economic rejections and insufficient-evidence outcomes remain authoritative;
requesting a checkpoint never forces a successful measurement.

A resume at `BACKTESTED` with the option still true pauses without remeasurement.
An incompatible nonterminal candidate already beyond that checkpoint is refused
before further dispatch; it is not downgraded or relabeled.

## Reading the result

Owned-job progress names the in-sample checkpoint separately from screening and
OOS consent. An exact subject-bound native checkpoint document, backed by the
persisted `BACKTESTED` candidate, projects the mission to `NEEDS_DECISION` with
reason `native_in_sample_operator_decision_required`. A pause is neither approval
nor economic failure. It does not prove suitability for demo trading.

## Continuing later

Further work requires explicit authorization and a new admitted drive with the
option false. Editing the option does not grant authority, clear a mission stop,
change immutable campaign policies, reset budgets, or authorize an OOS look.
No mission-specific wrapper or budget-exhaustion workaround is needed.

## Verification boundary

Code tests use synthetic databases and fake execution boundaries. They are not
an executed EURUSD backtest, MQL5 compilation proof, or a Native execution grant.
