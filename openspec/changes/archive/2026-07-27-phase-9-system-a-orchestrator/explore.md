# Exploration — Phase 9: System-A research-factory orchestrator

Read-only exploration. No implementation. Grounded in the real machinery.
SAFETY-CRITICAL: this drives the anti-overfitting chain + the launch guard.

## Current state

All anti-overfitting machinery exists and is fully gate-guarded, but **no
production orchestrator drives it** — the path IDEA → … → APPROVED_FOR_DEMO is
exercised ONLY by `backend/tests/test_campaign_integration.py`. `docs/ROADMAP.md`
states repeatedly "no campaign orchestrator exists yet — the gates are only
called from tests," and names the exact gap: the gate guards prove internal
consistency of `(result, series/config, raw per-unit results)` but do NOT bind
those inputs to the candidate's persisted deals / campaign policy — a
self-consistent fabricated input triple still passes. The orchestrator must
supply the candidate's REAL stored inputs.

Chain (the sequence to productionize):
`generate_candidate()` (`campaign/pipeline.py:104-136`) → `machine.transition()`
per plain edge → `record_backtest_result()` (requires a real `isinstance`-checked
`BacktestReport` for BACKTESTED, `pipeline.py:63-101`) → OPTIMIZED (today a BARE
state stamp — no optimizer engine exists) → `service.record_oos_result()` (sole
write path to OUT_OF_SAMPLE_PASSED; `machine.py` refuses that target
unconditionally) → `walk_forward_gate` → `sensitivity_gate` → `montecarlo_gate`
→ `approval_gate.freeze_approved_package()` (sole path to APPROVED_FOR_DEMO). All
three robustness targets + APPROVED_FOR_DEMO are refused by `transition()` — each
reachable only via its own sanctioned gate. Every gate re-reads state fresh
inside its own `with transaction(conn):`, inserts evidence BEFORE the candidate
UPDATE, and on FAIL rejects the campaign — one atomic, retry-safe unit.

## The crux — input-binding (the load-bearing correctness contribution)

`test_campaign_integration.py`'s `_walk_forward_result()` (145-165),
`_sensitivity_result()` (168-199), `_monte_carlo_series_and_config()` (202-208)
FABRICATE self-consistent-but-synthetic evidence. The orchestrator must instead:
- call the REAL `run_walk_forward()` / `run_sensitivity()` (`walkforward/runner.py`,
  `sensitivity/runner.py`) — looping real per-fold/per-point backtests over the
  candidate's real `.ex5`/params;
- derive the Monte-Carlo `PnLSeries` via `robustness/input.py:74-121`
  `extract_pnl_series()` from the candidate's REAL, `ingest_report()`-ingested OOS
  backtest deals — NOT a synthetic series.

Key unwired bridge: `storage/ingest.py` `ingest_report()`/`StrategyBinding` are
NEVER called anywhere under `rtb.campaign` (verified: zero matches). The
orchestrator is what wires it in.

## backtest_id linkage (unblocks 8d for the OOS/MC path)

`oos_results.backtest_id` (`schema.py:332`) and `monte_carlo_results.backtest_id`
(`schema.py:498`) are ALREADY nullable FKs, ALREADY threaded through
`record_oos_result()`/`evaluate_monte_carlo_gate()` — **no schema change needed**;
the orchestrator just has to actually call `ingest_report()` and pass the
resulting id through. `walk_forward_results`/`sensitivity_results` have NO
`backtest_id` FK by explicit, documented design (N per-fold/per-point backtests,
self-contained JSON evidence) — closing that would need a junction table
(migration 010) and is NOT required for input-binding. Highest migration is 009.

## Safety boundary (must hold)

Every spawn already funnels through `guard.approve()` (research-only, no override,
`tester/guard.py:104-120`) and `process.launch()` (re-verifies at spawn time;
PID-scoped kill ONLY, `process.py:346-403`; foreign terminals only refused, never
touched). An orchestrator that calls ONLY these existing entry points inherits
every guarantee — it must NEVER call `subprocess` directly, NEVER construct a
trade surface, NEVER touch a foreign/`audit_readonly` terminal, NEVER kill by
image name. The whole-tree structural scans (`test_permissions.py`,
`test_process_kill_isolation_guard.py`) automatically cover a new `rtb.orchestrator`.

## Determinism / restart-safety / failure model

Every gate is retry-safe by construction (atomic, fresh re-reads, no orphans).
Recommended orchestrator model: **abort-and-record, never retry-with-mutation** at
the gate level; resume-on-restart by re-reading the candidate's persisted `state`
(never re-do a write-once step). Per-fold/per-point runner failures
(`FoldExecutionError`, `GridPointExecutionError`) are INCONCLUSIVE (retry), NOT
FAIL (never `CANDIDATE_REJECTED` for an execution hiccup). "Unattended" for ONE
campaign only needs a synchronous single-process driver loop — not a job/queue.

## Live-execution constraint (honest)

No real MT5 `research` terminal exists in this environment. The orchestrator LOGIC
must be built/tested entirely against FAKES (the existing DI pattern), with a
genuine live/unattended run gated on a real terminal + user presence (mirror the
`mt5live`/`real_terminal` marker convention). This change ships orchestration
logic + fakes + a gated E2E test — NOT a live unattended run here.

## Recommended decomposition

| Slice | Scope | Depends on |
|---|---|---|
| **9a** | Input-binding fix (real `run_walk_forward`/`run_sensitivity` + `ingest_report()`-sourced Monte-Carlo series) + `backtest_id` threading (the two already-nullable columns) + a single-candidate SYNCHRONOUS driver (`rtb.orchestrator`) that takes an EXISTING generated candidate through the full gate chain — tested entirely against fakes. **No schema migration.** | nothing |
| 9b | Candidate GENERATION / optimization (a genuinely NEW algorithmic component — no existing engine to adapt) | 9a |
| 9c | Unattended job/queue (multi-campaign, scheduling) | 9a/9b |
| live-E2E | Genuine unattended run against a real `research` terminal | all + a live terminal + user present |

**Recommend 9a FIRST** — it is the load-bearing correctness piece (closes the
input-binding follow-up, wires `ingest_report()`, threads `backtest_id`), is fully
buildable/testable now, and needs no schema change.

## Forks (for the proposal)
1. **9a scope**: input-binding driver over an ALREADY-generated candidate
   (recommended) vs bundling candidate generation (9b) — bundling would blow the
   review budget and mix a new algorithmic component in.
2. `backtest_id`: thread the existing nullable OOS/MC columns (recommended, no
   migration) vs add a walk-forward/sensitivity junction table (migration 010,
   defer).
3. Failure handling: abort-and-record only (recommended) vs retry policy for
   INCONCLUSIVE per-fold/per-point runner errors (a bounded retry is defensible).
4. Driver shape: synchronous single-candidate driver (recommended for 9a) vs a
   job/queue (9c, defer).

## Risks
- Input-binding correctness is THE contribution — if 9a hands any gate a non-real
  value, the fabrication-tolerant gap just relocates from the test into the
  orchestrator.
- Safety: the new package must call only the existing guarded entry points, never
  `subprocess` directly (enforced by the whole-tree scans — verify explicitly).
- No real terminal here — everything beyond the fakes-driven driver is
  unverifiable; must be honestly gated, not glossed.
- Scope creep into candidate generation/optimization (no engine exists) would blow
  the 9a review budget.

## Next
`sdd-propose` — scoped to slice **9a** (9b/9c named as future, separate slices).
