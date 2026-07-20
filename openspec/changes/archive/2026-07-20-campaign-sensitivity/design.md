# Design: Phase 5 (slice 3, FINAL) — Parameter-Sensitivity Robustness Gate

## Technical Approach

New package `rtb.sensitivity` (mirroring `rtb.walkforward`'s pure/impure split): a pure OAT perturbation-grid generator, frozen result models with fixed-key-order `to_dict()`/compact `to_json()`, and one impure-but-deterministic runner looping the EXISTING `rtb.tester.backtest.run_backtest()` once per grid point — each point's parameter dict is passed as `inputs=`, which `run_backtest()` already turns into a `.set` via `config_gen.write_ea_set_file()`. All points run over the SAME in-sample window (`train_start_utc .. oos_start_utc`); the locked OOS window is never re-touched. A thin gate `rtb.campaign.sensitivity_gate` copies `walk_forward_gate.py`'s single-transaction structure verbatim for `WALK_FORWARD_PASSED -> SENSITIVITY_PASSED | CANDIDATE_REJECTED`. Migration 006 adds one STRICT table.

## Architecture Decisions

| Decision | Choice | Rejected alternative | Rationale |
|---|---|---|---|
| **1. Perturbation declaration** | Config-DECLARED spec: `SensitivityConfig.perturbations: tuple[ParameterPerturbation, ...]` — each `(name, step, n_steps, min_value=None, max_value=None)`. Grid generation binds spec to the candidate's parsed `params_json`; a declared name ABSENT from it, a non-numeric/bool base value, or an int base with non-int step raises `GridSpecError`. Declared bounds violated by a generated value also raise (no clamping) | Auto-discovery of numeric params from `params_json` | Discovery silently perturbs params that are not tunables (magic numbers, flags-as-ints) and changes the grid when `params_json` shape drifts — not fail-closed. Explicit spec + typed rejection makes every grid reviewable and reproducible. Clamping would silently reshape/duplicate points |
| **2. Grid shape = OAT** | One-at-a-time: baseline (unperturbed optimum) is point index 0; each declared param varied ±`n_steps` steps holding all others at the optimum. `total = 1 + Σᵢ 2·n_stepsᵢ` — LINEAR | Full cross-product | Cross-product is `Πᵢ(2·n_stepsᵢ+1)` = k^d full terminal backtests (4 params × 5 values = 625 runs) — unaffordable and un-cappable in practice. OAT directly answers the gate's question ("is the optimum a platea­u along each axis?") at linear cost |
| **3. Default criterion** | AND of: `baseline_net_profit > 0` (fixed, never configurable) and `robust_point_fraction >= DEFAULT_MIN_ROBUST_POINT_FRACTION` (0.7), where a neighbor is robust iff `net_profit > 0` AND `net_profit >= (1 − DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION) · baseline_net_profit` (0.5 → retains ≥50%) | CV/dispersion bound; "optimum within X% of grid best" | Targets EXACTLY the isolated-peak failure mode: an overfit spike collapses most neighbors to ~zero/negative; a plateau keeps them profitable near baseline. 0.7 tolerates ~30% degraded edge-of-plateau points but rejects knife-edges. Net profit gates (profit factor is unstable near zero denominators; CV unstable near zero mean — same rejection as walk-forward decision 2). AND-composed = fail-closed |
| **4. Per-point failure** | ABORT-AND-RAISE typed error (`GridPointExecutionError` wrapping `BacktestError`/`ReportParseError`; `InsufficientPointTradesError` below `min_trades_per_point`, default 10): raised inside `rtb.sensitivity.runner`, NEVER reaches the gate; no evidence row, no state mutation, candidate stays `WALK_FORWARD_PASSED`, retry-safe. INCONCLUSIVE, not a criterion FAIL | Abort-and-reject | Walk-forward decision 3 reused verbatim: a tester crash is infrastructure, not statistical evidence; post-OOS rejection kills the CAMPAIGN irreversibly on a transient error |
| **5. Hard cap** | `MAX_GRID_POINTS = 50` module constant; `SensitivityConfig.max_grid_points` (default 50) per-campaign configurable in `[2, MAX_GRID_POINTS]`; `__post_init__` fail-closes if the formula total exceeds it — BEFORE any backtest runs | Larger/unbounded cap | Each point is one full sequential terminal backtest over the whole in-sample window (heavier than a WF fold); 50 ≈ 2.5× walk-forward's `MAX_N_FOLDS=20` yet keeps worst case within hours. Typical spec (4 params × 2 steps = 17 points) fits comfortably. Raise deliberately, with review |

**Grid arithmetic** (pure function of `(base_params, config)`): index 0 = baseline (`params == base_params`). Then for each perturbation in DECLARED order, offsets `−n..−1, +1..+n` ascending: params = copy of base with only that name set to `base[name] + offset·step` (single multiply, no accumulation). Post-conditions (tested): deterministic (same inputs → equal tuples), baseline included exactly once at index 0, `count == 1 + Σ 2·n_steps`, every non-baseline point differs from base in exactly one declared name, all values within declared bounds.

**Determinism**: deterministic ORCHESTRATION over N individually-deterministic backtests — no native MT5 optimizer, no seed field (no RNG exists). Byte-identical guaranteed: grid, aggregation, criterion outcome, `SensitivityResult.to_json()` GIVEN identical parsed per-point metrics. Conditional (inherited from Phase 2): same `.set`/`.ex5`/terminal build/model/history → same report per point. NOT guaranteed: report bytes across builds; job-directory paths (`<cwd>/point_<index>` per point — walk-forward's shared-cwd-overwrite lesson).

**Threshold single-sourcing** (walk-forward literal-coupling lesson): `DEFAULT_MIN_ROBUST_POINT_FRACTION = 0.7`, `DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION = 0.5` in `rtb.sensitivity.config` are BOTH the config field defaults AND the default criterion's values. Deviation from WF, documented: the degradation threshold is consumed at AGGREGATION time (`build_sensitivity_result(..., max_neighbor_profit_degradation)`) because `robust_point_fraction` embeds it; the result records the threshold used, so persisted evidence always matches what was enforced. Factories `sensitivity_criterion(min_robust_fraction)` and `sensitivity_criterion_from_config(config)` mirror `walk_forward_criterion*`; both validate thresholds in `(0, 1]` fail-closed; `baseline_net_profit > 0` is fixed in every produced criterion.

**Defense-in-depth gate guard — WARRANTED** (`SensitivityEvidenceError`, pure, no DB): the confinement-like invariant here is EVIDENCE BINDING. Guard validates (a) `result.base_params` == candidate's parsed `params_json` (exact keys and values) and baseline point present with those params — else a caller could drive `SENSITIVITY_PASSED` with a grid computed around a DIFFERENT candidate's optimum; (b) the persisted `from_date/to_date` window lies within `[campaign.train_start_utc, campaign.oos_start_utc)` — else OOS-window re-runs would persist as evidence (OOS is single-touch). Malformed `params_json`/dates re-raise as `SensitivityEvidenceError` (never leaks `json.JSONDecodeError`/`GridSpecError`), mirroring `_validate_fold_confinement`'s type-laundering rule. `build_sensitivity_result()` rejects `grid_points`/`point_results` length mismatch (WF round-2 hardening reused).

## Data Flow

    Candidate.params_json + SensitivityConfig (__post_init__ fail-closed, cap enforced)
        │ parse + bind
        ▼
    generate_perturbation_grid(base_params, config)  [pure] ──absent/typed/bounds──► GridSpecError
        │ GridPoint[N]  (index 0 = baseline)
        ▼
    run_sensitivity(approved, ex5, grid, config, from_date, to_date, ...)  [runner]
        │ per point: run_backtest(inputs=point.params) ──.set via write_ea_set_file──► parse_report()
        │ failure/short point ──► GridPointExecutionError / InsufficientPointTradesError (abort, no evidence)
        ▼
    SensitivityResult (frozen; robust_point_fraction computed w/ config threshold, threshold recorded)
        │
        ▼
    evaluate_sensitivity_gate(): ownership guard → evidence-binding guard → in_transaction fail-loud
        → criterion [pure, outside txn] → enforce_campaign_limits() [standalone, BEFORE atomic block]
        → with transaction(conn): fresh ACTIVE + WALK_FORWARD_PASSED guards → CANDIDATE_TRANSITIONS lookup
          → candidate UPDATE (migration-002 OOS trigger fires; lock untouched) → transition_log
          → [fail: campaign CAMPAIGN_REJECTED + audit row] → sensitivity_results INSERT

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/sensitivity/__init__.py` | Create | Public surface |
| `backend/src/rtb/sensitivity/config.py` | Create | `ParameterPerturbation`, `SensitivityConfig` (frozen, fail-closed), `MAX_GRID_POINTS`, `DEFAULT_*` |
| `backend/src/rtb/sensitivity/grid.py` | Create | Pure `generate_perturbation_grid()` |
| `backend/src/rtb/sensitivity/models.py` | Create | `GridPoint`, `GridPointResult`, `SensitivityResult`, `build_sensitivity_result()` |
| `backend/src/rtb/sensitivity/runner.py` | Create | `run_sensitivity()` — loops `run_backtest()`+`parse_report()`; injectable fns |
| `backend/src/rtb/sensitivity/errors.py` | Create | `SensitivityError`, `GridSpecError`, `GridPointExecutionError`, `InsufficientPointTradesError` |
| `backend/src/rtb/campaign/sensitivity_gate.py` | Create | Gate + criterion + factories, WF-gate structure |
| `backend/src/rtb/campaign/errors.py` | Modify (additive) | `SensitivityEvidenceError` |
| `backend/src/rtb/storage/schema.py` | Modify (additive) | Migration 006 only; 001-005 byte-identical (golden hashes); `user_version` 5→6 |
| `backend/src/rtb/storage/campaigns.py` | Modify (additive) | `SensitivityResultRepository` (nesting-aware insert/get) |

## Interfaces / Contracts

```python
@dataclass(frozen=True, slots=True)
class ParameterPerturbation:
    name: str; step: int | float          # step > 0, finite
    n_steps: int = 2                      # >= 1
    min_value: float | None = None; max_value: float | None = None

@dataclass(frozen=True, slots=True)
class SensitivityConfig:
    perturbations: tuple[ParameterPerturbation, ...]   # non-empty, unique names
    max_grid_points: int = MAX_GRID_POINTS             # [2, MAX_GRID_POINTS]; formula total <= this
    min_trades_per_point: int = 10                     # >= 1
    min_robust_point_fraction: float = DEFAULT_MIN_ROBUST_POINT_FRACTION      # (0, 1]
    max_neighbor_profit_degradation: float = DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION  # (0, 1]
    # NO seed: no randomness exists in sensitivity

@dataclass(frozen=True, slots=True)
class GridPoint:      # param_name None => baseline
    index: int; param_name: str | None; offset: int; params: Mapping[str, object]

@dataclass(frozen=True, slots=True)
class SensitivityResult:
    n_points: int; base_params: Mapping[str, object]; from_date: str; to_date: str
    grid_points: tuple[GridPoint, ...]; point_results: tuple[GridPointResult, ...]
    baseline_net_profit: float; robust_point_fraction: float
    neighbor_degradation_threshold: float; worst_point_net_profit: float
```

Gate: `evaluate_sensitivity_gate(conn, *, campaign, candidate, result, usage, now_utc, criterion=default_sensitivity_criterion, reason="") -> Candidate`. `SensitivityCriterion = Callable[[SensitivityResult], bool]`.

Migration 006 (`user_version` 5→6, append-only; no new triggers — migration-002's `candidates_oos_passed_requires_passed_result` already covers `SENSITIVITY_PASSED`):

```sql
CREATE TABLE sensitivity_results (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates (id),
    base_params_json TEXT NOT NULL,
    grid_points_json TEXT NOT NULL,     -- list of GridPoint.to_dict()
    grid_metrics_json TEXT NOT NULL,    -- list of GridPointResult.to_dict()
    robust_point_fraction REAL NOT NULL,
    baseline_net_profit REAL NOT NULL,
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    recorded_at_utc TEXT NOT NULL
) STRICT;
```

No `backtest_id` FK: N point backtests exist; evidence is self-contained in the JSON columns (migration-005 reasoning).

## Testing Strategy

| Layer | What to Test | Approach |
|---|---|---|
| Unit | Grid generator | Post-conditions above; determinism; `GridSpecError` on absent name/bool base/int-base-float-step/bounds violation; cap fail-closed before any work |
| Unit | Aggregation + criterion | Hand-derived INDEPENDENT ORACLE cases (Monte-Carlo golden-masking-a-bug lesson: never golden-only) + criterion truth table incl. baseline≤0, exactly-at-threshold edges |
| Unit | Config bounds | Every `__post_init__`/factory rejection, mirroring `WalkForwardConfig` tests |
| Unit | Runner abort semantics | Fake tester fixtures: mid-loop failure/short point → typed error, zero evidence, candidate untouched; per-point cwd isolation |
| Integration | Gate | Pass/reject paths, atomicity + retry-succeeds, ownership + evidence-binding guards, `in_transaction` fail-loud, OOS trigger holds, fail path rejects campaign |
| Integration | Migration | 5→6 bump, 001-005 golden-hash byte-identical, `UNIQUE(candidate_id)` |
| Structural | Safety | Source-scan test stays green; no new MT5 symbols |

All CI tests fake the tester; real-terminal runs stay behind `@mt5live`.

## Threat Matrix

N/A — all rows. The runner invokes the EXISTING sanctioned `run_backtest()` API (already routed through `guard.approve()`/`process.launch()`); no new routing, shell, subprocess, VCS/PR, or executable-classification boundary.

## Migration / Rollout

Migration 006 is additive/forward-only. Rollback = revert `rtb.sensitivity` + `sensitivity_gate`; the edge returns to un-evaluated occupiable state. Phase 5 marked COMPLETE in `docs/ROADMAP.md` follow-up.

## Open Questions

- [ ] Float perturbed values are serialized via `str(value)` into the `.set` (e.g. `base + 2*0.1` → `0.30000000000000004`): deterministic (tests pin it) but ugly; consider a follow-up quantization ONLY if a real EA rejects such inputs — quantizing now would silently change grid values.
- [ ] Should the sensitivity window default to the FULL in-sample range or reuse walk-forward's last-fold recency bias? Design assumes full range (caller-supplied, guard-confined); revisit with real-terminal data.
