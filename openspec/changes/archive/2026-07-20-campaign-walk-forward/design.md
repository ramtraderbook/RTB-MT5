# Design: Phase 5 (slice 2) — Walk-Forward Robustness Gate

## Technical Approach

A new package `rtb.walkforward` (mirroring `rtb.robustness`'s pure/impure split) holds a pure fold-window generator, frozen result models with fixed-key-order `to_dict()`/compact `to_json()`, and one impure-but-deterministic runner that loops the EXISTING `rtb.tester.backtest.run_backtest()` + `rtb.tester.report.parse_report()` once per fold. A thin gate `rtb.campaign.walk_forward_gate` copies `montecarlo_gate.py`'s post-Judgment-Day single-transaction structure verbatim for the `OUT_OF_SAMPLE_PASSED -> WALK_FORWARD_PASSED | CANDIDATE_REJECTED` edge. Migration 005 adds one STRICT table. Settled invariant honored: every fold lies strictly inside `train_start_utc .. oos_start_utc`; the locked OOS window is never re-sliced.

## Architecture Decisions

| Decision | Choice | Rejected alternative | Rationale |
|---|---|---|---|
| **1. Folding scheme** | ROLLING: N=5 equal-length, contiguous, NON-overlapping evaluation windows flush against the OOS boundary; remainder days dropped at the FRONT (oldest). No per-fold train/validation sub-split | Anchored/expanding or overlapping folds; per-fold re-optimization sub-splits | Overlapping/anchored folds share data → correlated fold metrics → stability bar trivially passes (less fail-closed). No native optimizer exists in scope, so nothing is "trained" per fold — a train sub-split would run backtests whose output is never consumed. Recency-flush keeps the last fold ending the day before OOS |
| **2. Default stability criterion** | AND of: `profitable_fold_fraction >= 0.6`, `total_net_profit > 0`, `max_fold_profit_share <= 0.65` | Single aggregate-profit check; CV/dispersion bound on fold profit | 3-of-5 tolerates ≤2 adverse-regime folds but rejects coin-flips; the dominance bound (max fold profit / sum of positive fold profits) targets EXACTLY this gate's failure mode — one lucky window carrying the result; CV is unstable near zero mean. Pure `(result) -> bool`, no DB/clock/random; AND-composed = fail-closed |
| **3. Per-fold failure semantics** | ABORT-AND-RAISE typed error (`FoldExecutionError` / `InsufficientFoldTradesError`): no evidence row, no transition, candidate stays `OUT_OF_SAMPLE_PASSED`, retry-safe | Abort-and-reject (`CANDIDATE_REJECTED`) | A tester crash/timeout is infrastructure, not statistical evidence; post-OOS rejection also kills the CAMPAIGN irreversibly on a transient error. Mirrors MC precedent (`DegradedInputError` raises, never rejects). Still fail-closed: a failed fold can never pass, never persists partial evidence, is never silently dropped |
| **4. Minimum-fold-size rule** | Two checks: `fold_length_days >= min_fold_days` (default 30) at generation time → `FoldWindowError`; `total_trades >= min_trades_per_fold` (default 10) per fold after parsing → `InsufficientFoldTradesError`. Both abort per Decision 3 | Skip/merge short folds; criterion-level penalty | Short windows or 2-trade folds yield meaningless statistics; silently merging changes N and weakens the bar. 10/fold × 5 folds ≈ 50 trades aggregate — stricter than MC's `min_trades=30` |
| Gate write path | Copy `montecarlo_gate.py` structure: own guarded UPDATEs, no `machine.transition()` call | Extend `transition()` | Same reasoning as MC gate: gate never creates candidates; preserves guard order, atomicity, OOS lock byte-for-byte |
| Persistence | Additive migration 005, `UNIQUE(candidate_id)`, NO new RAISE triggers | New trigger enforcing evidence-before-state | Migration-004 reasoning: the sanctioned gate is the only writer and inserts once per candidate inside the same txn as the state UPDATE; migration-002's OOS trigger already guards the edge |
| Determinism | NO randomness anywhere — no seed field at all | Seeded config like MC | Walk-forward is deterministic ORCHESTRATION over N individually-deterministic backtests; adding a seed would imply nonexistent RNG |

**Fold-window arithmetic** (pure function of `(train_start_utc, oos_start_utc, config)`; no clock, no random): parse both TEXT timestamps; `D = (oos_date - train_start_date).days`; `L = D // n_folds` (raise `FoldWindowError` if `L < min_fold_days`); `r = D % n_folds`; fold `i` = inclusive dates `[train_start_date + r + i*L, train_start_date + r + (i+1)*L - 1]`. Post-conditions (tested): disjoint, contiguous, `fold[0].from_date >= train_start_date`, `fold[-1].to_date < oos_date`.

**Determinism contract**: byte-identical guaranteed for fold windows, aggregation, criterion outcome, and `WalkForwardResult.to_json()` GIVEN identical parsed per-fold metrics. Inherited (conditional, from Phase 2): same `.ini`/`.set`/`.ex5` + same terminal build + same tester model + same history depth → same tester report per fold. NOT guaranteed: report bytes across terminal builds/history changes; job-directory paths.

## Data Flow

    Campaign(train_start_utc, oos_start_utc)      WalkForwardConfig (__post_init__ fail-closed)
        │                                              │
        ▼                                              ▼
    generate_fold_windows(...)  [pure] ──L < min_fold_days──► FoldWindowError
        │ FoldWindow[N]
        ▼
    run_walk_forward(approved, ex5, windows, ...)  [runner]
        │  per fold: run_backtest() ──► parse_report() ──► FoldResult
        │  failure/short fold ──► FoldExecutionError / InsufficientFoldTradesError (abort, no evidence)
        ▼
    WalkForwardResult (frozen, aggregates computed)
        │
        ▼
    evaluate_walk_forward_gate(): ownership guard → in_transaction fail-loud → criterion [pure, outside txn]
        → enforce_campaign_limits() [standalone, BEFORE atomic block]
        → with transaction(conn): fresh ACTIVE + OUT_OF_SAMPLE_PASSED guards → CANDIDATE_TRANSITIONS lookup
          → candidate UPDATE (migration-002 OOS trigger fires) → transition_log
          → [fail: campaign CAMPAIGN_REJECTED + audit row] → walk_forward_results INSERT

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/walkforward/__init__.py` | Create | Public surface |
| `backend/src/rtb/walkforward/config.py` | Create | `WalkForwardConfig` (frozen) + fail-closed `_validate()` |
| `backend/src/rtb/walkforward/folds.py` | Create | Pure `generate_fold_windows()` |
| `backend/src/rtb/walkforward/models.py` | Create | `FoldWindow`, `FoldResult`, `WalkForwardResult` + aggregation builder |
| `backend/src/rtb/walkforward/runner.py` | Create | `run_walk_forward()` — loops `run_backtest()`+`parse_report()` |
| `backend/src/rtb/walkforward/errors.py` | Create | `WalkForwardError`, `FoldWindowError`, `FoldExecutionError`, `InsufficientFoldTradesError` |
| `backend/src/rtb/campaign/walk_forward_gate.py` | Create | Gate; criterion + factory, MC-gate structure |
| `backend/src/rtb/storage/schema.py` | Modify (additive) | Migration 005 only; 001-004 byte-identical; `user_version` 4→5 |
| `backend/src/rtb/storage/campaigns.py` | Modify (additive) | `WalkForwardResultRepository` (nesting-aware insert/get) |

## Interfaces / Contracts

```python
@dataclass(frozen=True, slots=True)
class WalkForwardConfig:
    n_folds: int = 5                          # 2 <= n <= MAX_N_FOLDS (20, wall-clock ceiling)
    min_fold_days: int = 30                   # >= 1
    min_trades_per_fold: int = 10             # >= 1
    min_profitable_fold_fraction: float = 0.6 # (0, 1]
    max_fold_profit_share: float = 0.65       # (0, 1]
    # NO seed: no randomness exists in walk-forward

@dataclass(frozen=True, slots=True)
class FoldResult:   # from BacktestMetrics
    index: int; from_date: str; to_date: str
    net_profit: float; profit_factor: float; expected_payoff: float
    total_trades: int; max_drawdown: float; max_drawdown_percent: float

@dataclass(frozen=True, slots=True)
class WalkForwardResult:
    n_folds: int; fold_windows: tuple[...]; fold_results: tuple[FoldResult, ...]
    total_net_profit: float; profitable_fold_fraction: float
    max_fold_profit_share: float              # 0.0 sentinel when no profitable fold (fraction check already rejects)
    worst_fold_net_profit: float
```

Gate: `evaluate_walk_forward_gate(conn, *, campaign, candidate, result, usage, now_utc, criterion=default_walk_forward_criterion, reason="") -> Candidate`. `WalkForwardCriterion = Callable[[WalkForwardResult], bool]`; factory `walk_forward_criterion(min_profitable_fraction, max_profit_share)` for campaign-configured thresholds (mirrors `monte_carlo_criterion_with_ruin_ceiling`).

Migration 005 (`user_version` 4→5, append-only):

```sql
CREATE TABLE walk_forward_results (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates (id),
    fold_windows_json TEXT NOT NULL,
    fold_metrics_json TEXT NOT NULL,
    profitable_fold_fraction REAL NOT NULL,
    max_fold_profit_share REAL NOT NULL,
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    recorded_at_utc TEXT NOT NULL
) STRICT;
```

No `backtest_id` FK: N fold backtests exist; the evidence is self-contained in the JSON columns.

## Testing Strategy

| Layer | What to Test | Approach |
|---|---|---|
| Unit | Fold generator | Determinism (same inputs twice → equal), confinement property test (never touches OOS date), contiguity/disjointness, front-remainder drop, `min_fold_days` fail-closed |
| Unit | Aggregation + criterion | Hand-computed INDEPENDENT ORACLE cases (MC lesson: never golden-only) + criterion truth table incl. dominance edge cases |
| Unit | Config bounds | Every `__post_init__` rejection, mirroring `MonteCarloConfig` tests |
| Unit | Runner abort semantics | Fake runner/report fixtures: mid-loop `BacktestError`/`ReportParseError`/short fold → typed error, zero evidence, candidate untouched |
| Integration | Gate | Pass/reject paths, atomicity + retry-succeeds, ownership guard, `in_transaction` fail-loud, migration-002 OOS trigger holds, fail path rejects campaign |
| Integration | Migration | 4→5 bump, 001-004 byte-identical, `UNIQUE(candidate_id)` enforced |
| Structural | Safety | Source-scan test stays green; no new MT5 symbols |

All CI tests fake the tester; real-terminal runs stay behind `@mt5live`.

## Threat Matrix

N/A — all rows. The runner invokes the EXISTING sanctioned `run_backtest()` API, which already routes through `guard.approve()`/`process.launch()`; this change adds no new routing, shell, subprocess, VCS/PR, or executable-classification boundary and modifies none.

## Migration / Rollout

Migration 005 is additive/forward-only. Rollback = revert `rtb.walkforward` + `walk_forward_gate`; the edge returns to un-evaluated occupiable state. No Phase 1-4 behavior change.

## Open Questions

- [ ] Should fold backtests ALSO be ingested via `ingest_report()` into `backtests`/`deals` (richer provenance) or is `fold_metrics_json` sufficient evidence? Design assumes JSON-only; ingestion can be added additively later.
- [ ] Indicator warm-up: folds have no burn-in period, so trades near `from_date` may be sparse. Mitigated by `min_fold_days`/`min_trades_per_fold`; flagged for sensitivity-change follow-up.
