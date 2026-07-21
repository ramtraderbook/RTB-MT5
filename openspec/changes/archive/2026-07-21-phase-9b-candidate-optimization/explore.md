# Exploration — Phase 9b: candidate optimization (System A)

Read-only exploration. No implementation. Grounded in the real code.

## Current state

- **OPTIMIZED is a bare stamp.** `orchestrator/driver.py:239-256` (`_step_backtested`)
  is the ONLY writer of `BACKTESTED → OPTIMIZED`; it calls `transition(...,
  target_state=OPTIMIZED, reason="optimize:stamp (no optimizer engine; 9b)")` —
  no backtest, no search, no evidence. `campaign/states.py:103-106` already has
  an `OPTIMIZED → OPTIMIZED` self-loop (anticipating repeated passes), and
  `campaign/machine.py:84-150` gives OPTIMIZED NO dedicated write-once gate guard
  (unlike the robustness targets + APPROVED_FOR_DEMO) — an open fork.
- **Pre-existing UNUSED scaffolding**: `storage/campaigns.py:148`
  `Candidate.optimization_passes` and `campaign/limits.py:70,102,119,136-137`
  `CampaignLimits.max_optimization_passes` / `CampaignUsage.optimization_passes`
  (enforced by `first_violated_limit()`) — a counter + ceiling nothing writes.
  The codebase already anticipated a real optimizer.
- **A real 9a-driver bug**: `driver.py:500` reads `params = json.loads(
  candidate.params_json)` ONCE before the state-dispatch loop; `_step_optimized`
  (the OOS backtest) reuses that closure. If 9b's optimizer changes params during
  BACKTESTED, the OOS step would silently validate STALE params. Must be fixed by
  9b (re-read after optimization).
- **Search-space modeling**: `sensitivity/config.py` `ParameterPerturbation`
  (name/step/n_steps/min_value/max_value) + `sensitivity/grid.py`
  `generate_perturbation_grid()` is the closest pattern, but it is OAT
  (one-at-a-time), cross-product EXPLICITLY REJECTED — correct for robustness
  around a fixed optimum, WRONG for a joint search. The axis SHAPE is reusable;
  the grid-generation ALGORITHM is not (optimization needs a new
  cross-product/staged generator).
- **Tester loop pattern (identical in `sensitivity/runner.py`,
  `walkforward/runner.py`)**: loop `run_backtest_fn()` over declared points within
  ONE window, per-point failure = typed INCONCLUSIVE (zero mutation), aggregate at
  the end; "never invokes the native MT5 optimizer" (twice-settled). An
  optimization runner mirrors this, differing only in grid shape (joint) and in
  SELECTING the best point by an objective. Safety choke-point unchanged
  (`guard.approve()` → `ApprovedTarget`, forwarded only).
- **Generation (IDEA → candidate) is entirely GREENFIELD**: `tester/compile.py`
  compiles an already-authored `.mq5`; `pipeline.generate_candidate()` only
  inserts a DB row from caller-supplied values; `orchestrator/models.py:150-161`
  explicitly defers "generation/compilation" to a later change. No template EA, no
  strategy-family model exists anywhere. This half is product-driven.

## Recommendation — split 9b

**9b-optimization (buildable NOW, autonomous, defensible defaults)** — fills the
OPTIMIZED bare stamp:
- New `rtb.optimization` package: caller-supplied axis declarations
  (`ParameterPerturbation`-shaped) + a NEW full cross-product / staged grid
  generator (NOT sensitivity's OAT one), with a hard point-count ceiling (mirror
  sensitivity's `MAX_GRID_POINTS`) to bound combinatorial blowup.
- Loops `run_backtest()` over the grid on the IN-SAMPLE window
  (`train_start_utc`/`train_end_utc`) — required kwargs with NO default, so OOS
  leakage is structurally impossible (the optimizer NEVER sees the OOS window).
- An injectable OBJECTIVE (like `oos_criterion`) selecting the best in-sample
  point; a default recommended below.
- Persists to a NEW `optimization_results` table (migration 010, additive,
  mirroring `sensitivity_results`/`walk_forward_results`) — does NOT mutate the
  candidate row in place, preserving the immutable-candidate discipline; the
  chosen params become the candidate's optimized params threaded forward.
- Runs inside the driver's `_step_backtested` (replacing the bare stamp);
  makes OPTIMIZED a gate-guarded write-once target (mirroring the robustness
  gates — the optimizer becomes the sole sanctioned path to OPTIMIZED); fixes
  the `driver.py:500` params capture-once bug.
- Same guarded-entry-point + research-only + no-trade-surface guarantees as 9a;
  the new package auto-covered by the source-scan (+ an explicit per-package
  test pair).

**9b-generation (DEFERRED — needs product direction)**: IDEA → candidate is the
creative core (deciding what KINDS of strategies the factory authors). Entirely
greenfield; must NOT be silently resolved by guessing a strategy-family model.

## Forks (for the proposal / user)
1. **Decomposition**: 9b-optimization first (recommended) vs bundling generation.
2. **Objective (the genuine product decision)**: default = maximize in-sample
   `total_net_profit` (simplest; the robustness chain downstream catches the
   overfitting it invites) vs a RISK-ADJUSTED objective (e.g. `net_profit /
   max_drawdown`, or profit factor) — more conservative, less overfitting-prone.
3. Search-space declaration: reuse the `ParameterPerturbation` axis shape
   (recommended) vs a new model.
4. Search method: full-grid deterministic (recommended, matches the codebase's
   no-randomness convention) vs coarse-to-fine/random.
5. OPTIMIZED write-once gate: gate-guard it like the robustness targets
   (recommended, structural) vs keep a plain edge.

## Risks
- **Overfitting confinement (OOS-window leakage) — highest severity**: must be
  STRUCTURAL (in-sample window as a required, no-default kwarg), not documented.
- The `driver.py:500` params capture-once staleness bug is a concrete correctness
  risk 9b activates — must be fixed.
- Combinatorial blowup: a cross-product grid grows multiplicatively; needs an
  explicit point-count ceiling.
- New schema/repository work (candidates have been state-only mutable so far);
  migration 010, golden-hash discipline (001-009 byte-identical).
- Product boundary: generation must not be silently resolved.

## Next
`sdd-propose` — scoped to **9b-optimization** (9b-generation surfaced to the user
as a deferred, product-direction-gated slice).
