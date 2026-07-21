# Exploration — Pipeline front: wire compile + smoke-test into the driver

Read-only exploration (done inline by the orchestrator). No implementation.
Grounded in the real code. SAFETY-RELEVANT (compile spawns MetaEditor).

## Goal

Make the "workflow to APPROVED" end-to-end from a PROVIDED candidate — with NO
generation defaults. Today the orchestrator driver (`run_candidate_pipeline`)
starts at `SMOKE_TEST_PASSED`; the two states in front of it are unwired:

- `GENERATED → COMPILED` (compile the EA): `tester/compile.py::compile_ea()`
  EXISTS (compiles `.mq5 → .ex5` via MetaEditor through the guarded
  `ApprovedTarget`), but NOTHING transitions `GENERATED → COMPILED`.
- `COMPILED → SMOKE_TEST_PASSED` (smoke test): NO code exists at all — the
  transition is in the table (`states.py:101`) but nothing drives it.

(`IDEA → GENERATED` is GENERATION — deferred, product-gated, NO defaults. NOT in
scope.)

## Current state (verified)

- `orchestrator/driver.py:_ENTRY_STATES` = {SMOKE_TEST_PASSED, BACKTESTED,
  OPTIMIZED, OUT_OF_SAMPLE_PASSED, WALK_FORWARD_PASSED, SENSITIVITY_PASSED,
  MONTE_CARLO_PASSED}; step functions `_step_smoke_test_passed` … `_step_
  monte_carlo_passed` cover SMOKE_TEST_PASSED → APPROVED_FOR_DEMO (audited via
  9a + 9b). No `_step_generated` / `_step_compiled`.
- `states.py:99-102`: `IDEA→GENERATED→COMPILED→SMOKE_TEST_PASSED→BACKTESTED`
  are all plain edges (each also → CANDIDATE_REJECTED). No gate guard on
  COMPILED / SMOKE_TEST_PASSED (they are honest mechanical steps, not
  anti-overfitting gates).
- `tester/compile.py::compile_ea(approved_target, ...)` — the guarded compile
  entry (research-only via `ApprovedTarget`, spawns MetaEditor through the
  single `process.launch()` choke-point). `tester/pipeline.py` already chains
  `approve → compile_ea → run_backtest` (for reference, not campaign-wired).

## Scope (what to build — NO generation)

Extend the driver's front with two mechanical steps that operate on a PROVIDED
candidate (EA source + params supplied by the caller — like the caller-minted
`ApprovedTarget`, NOT invented by the driver):

1. `_step_generated` (GENERATED → COMPILED): call `compile_ea()` on the
   candidate's supplied `.mq5` via the caller-minted `ApprovedTarget`;
   `machine.transition()` to COMPILED (plain edge). Failure classification:
   a genuine `CompileError` (the EA source does not compile) = a TERMINAL
   candidate defect → CANDIDATE_REJECTED (the strategy is malformed, not
   retryable); a `ProcessLaunchError`/tester execution hiccup = INCONCLUSIVE,
   retry-safe (mirror the 9a/9b failure model — no mutation, candidate stays).
2. `_step_compiled` (COMPILED → SMOKE_TEST_PASSED): run a SHORT sanity backtest
   (via the existing `run_backtest`) — a fast "does the compiled EA run and
   produce trades?" check, NOT a strategy filter (the real filters are the
   downstream robustness gates). Pass (compiles + produces ≥ a min-trades
   sanity threshold) → SMOKE_TEST_PASSED; a genuine dud (runs but zero trades /
   degenerate) → CANDIDATE_REJECTED; an execution hiccup → INCONCLUSIVE retry.

Extend `_ENTRY_STATES` to include GENERATED and COMPILED; add the two step
dispatch arms. Determinism (injected `now_fn`); the failure model matches 9a/9b.

## Design decisions to resolve (in design)
- **EA source path**: where the driver gets the candidate's `.mq5` (a candidate
  field? a caller-supplied `CandidateArtifacts`, mirroring the 9a
  ApprovedTarget/artifacts seam — the 9a design already named `CandidateArtifacts`
  for "generation/compilation"). Must NOT invent it.
- **Smoke window**: a SHORT window (a prefix of train, or a caller/campaign-spec
  smoke window) — MUST be in-sample only (never OOS), fast, distinct from the
  full IS backtest at the BACKTESTED step (no redundant full backtest).
- **Smoke criterion**: minimal sanity (compiles + produces ≥ min_smoke_trades,
  default a small number like 1) — a mechanical gate, injectable/configurable,
  NOT a strategy default.
- **Failure classification**: CompileError → CANDIDATE_REJECTED; zero-trade/dud
  smoke → CANDIDATE_REJECTED; ProcessLaunch/execution hiccup → INCONCLUSIVE
  retry (bounded). Whether the reject records evidence or is a plain
  reject-transition.

## Safety (absolute)
- Compile spawns MetaEditor ONLY via `compile_ea()` → `guard.approve()`'d
  `ApprovedTarget` (research-only) → `process.launch()` choke-point; the driver
  NEVER calls `subprocess`, NEVER touches a foreign/`audit_readonly` terminal,
  NEVER kills by image name. The smoke backtest is in-sample only. No
  `Capability`/schema change (COMPILED/SMOKE_TEST_PASSED are plain edges — no
  new gate/migration). Source-scan already covers `rtb.orchestrator`.

## Non-goals
- Generation (IDEA → GENERATED) — deferred, product-gated, NO defaults.
- Any new robustness gate / migration / write-once lock (the front is honest
  mechanical steps, not anti-overfitting gates).

## Next
`sdd-propose` — wire the compile + smoke-test front; NO generation defaults.
