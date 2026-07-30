# Tasks: audit-queue-hardening

## 1. Structural write-containment gate

- [x] 1.1 AST gate: a function deriving a path from an `ApprovedTarget`
  and calling a write primitive must call the guard, or carry an
  exemption keyed `module::function` with a stated reason.
- [x] 1.2 Include DESTRUCTIVE primitives (`unlink`, `rmtree`), not just
  creative ones — the previous change's round-2 review found a
  `_safe_rmtree` running before its guard.
- [x] 1.3 Guard `compile_ea`'s `ex5_path`, which the gate surfaced.
- [x] 1.4 Keep the gate from going blind: a companion test asserts it
  still POSITIVELY recognises the known writers, so a broken detector
  fails loudly instead of reporting zero offenders forever.
- [x] 1.5 Assert every exemption still names a function that exists.

## 2. Walk-forward evidence

- [x] 2.1 `_validate_fold_windows_are_the_generated_ones`: regenerate
  and require exact equality. Runs AFTER the config binding — that is
  what makes the config trusted; regenerating from an unverified one
  would only prove the caller is self-consistent.
- [x] 2.2 New `WalkForwardEvidenceError`, distinct from
  `FoldConfinementError`: confinement accepts repeated windows, and only
  regeneration rejects them.
- [x] 2.3 Launder `WalkForwardError` — the module states twice that no
  `rtb.walkforward` type escapes it.

## 3. `position_id` on the live audit path

- [x] 3.1 Optional, in-memory-only field on `Deal`; no migration, and
  persisted rows keep the default.
- [x] 3.2 Adapter carries it through instead of dropping it.
- [x] 3.3 Pairing keys its open queues by `(symbol, side, position_id)`.
  With `None` everywhere the partitioning is structurally identical to
  the old `(symbol, side)`, so backtests are byte-identical.

## 4. Mint static gate

- [x] 4.1 Read bytes once, verify the hash against the receipt, then
  decode — no second read left to disagree with the first.

## 5. Launcher and registry preflights

- [x] 5.1 Refuse a non-`ACTIVE` campaign at invocation, before any
  write.
- [x] 5.2 Refuse two registry entries whose normalized paths collide;
  casefolded and `normpath`-canonicalized, so the collision is not
  evadable by spelling.

## 6. Judgment Day corrections (applied)

- [x] 6.1 **CRITICAL**: guarding `log_path` refused every production
  compile — it lives in the JOB directory, not the terminal tree, and
  the comment claiming otherwise was false. Narrowed to `ex5_path`.
- [x] 6.2 Added the regression test the suite was missing: a compile
  whose job directory sits OUTSIDE the research prefix. Every existing
  compile test put it under the same `tmp_path` used as the prefix, so
  the guard was never exercised against a production-shaped input.
- [x] 6.3 Launder the walk-forward regeneration error (6.1 of section 2).
- [x] 6.4 Key exemptions by `module::function`; the bare-name version
  would silently excuse any future same-named function anywhere.
- [x] 6.5 Make the registry error docstring raw — an unescaped backslash
  was read as a carriage return and emitted a `SyntaxWarning`.

## 7. Follow-ups (NOT this change)

- [ ] 7.1 **DECISION, not a bug**: should `deals`/`baselines` be
  write-once? They carry no triggers and never declared themselves so.
  Needs a maintainer call, like the `zero_centered` ceiling did.
- [ ] 7.2 Two registry entries with EMPTY paths collide
  (`normpath("") == "."`). Traced by a judge, not exercised against any
  real config; a non-empty-path constraint on `TerminalConfig` is
  probably the right shape rather than special-casing the collision map.
- [ ] 7.3 `driver.py`'s comment justifying its own local containment
  check still says `ApprovedTarget` has an "absent `research_prefix`
  attribute". It has had one since change `tester-write-containment`.
- [ ] 7.4 The three non-`run_backtest` guard sites still have no
  junction test of their own; the structural gate proves the CALL
  exists, not that it precedes the write on every path.
