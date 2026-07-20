# Design: Phase 5 (slice 1) — Monte-Carlo Robustness Engine

## Technical Approach

A new pure-statistical package `rtb.robustness` (numpy only) resamples a candidate's already-stored per-deal trade sequence and reduces it to a frozen, JSON-serializable `MonteCarloResult`. A thin, ADDITIVE gate adapter in `rtb.campaign` applies a configurable pass criterion and reuses the EXISTING `machine.transition()` for the `SENSITIVITY_PASSED → MONTE_CARLO_PASSED | CANDIDATE_REJECTED` edge — no new states/edges, no change to OOS-lock semantics, same single-transaction atomicity. Mirrors `rtb.analytics.models` determinism conventions (fixed `to_dict()` key order, compact `json.dumps(separators=(",",":"))`, `kind="stable"` sorts, no wall clock, no unseeded RNG).

## Architecture Decisions

| Decision | Choice | Rejected alternative | Rationale |
|---|---|---|---|
| Input unit | Paired-trade net P&L (`Trade.profit+commission+swap`) from `pair_deals()` | Per-deal `direction=="out"` profits | A `Trade` is the atomic realized-P&L event; pairing already carries the degraded signal to fail closed on |
| Fail-closed trigger | `pairing_ok=False` OR `len(trades)==0` OR `< config.min_trades` → typed error, no result | Best-effort partial series | Spec `Fail-Closed on Degraded or Insufficient Deal Input`; never resample a corrupt sequence |
| Randomness | ONE `numpy.random.Generator(PCG64(seed))`, methods drawn in a FIXED order | `np.random.*` globals / per-method reseed | Byte-identical replay; shared-stream order is the only determinism contract |
| Seed derivation | `int.from_bytes(sha256(f"{campaign_id}:{candidate_id}").digest()[:8])`, overridable in config | Python `hash()` | Builtin `hash()` is salted per-process — NOT reproducible; hashlib is stable across processes |
| Percentiles | `np.percentile(..., method="linear")` pinned explicitly, float64 throughout | Default method arg | Pin interpolation so numpy-version drift can't change bytes |
| Vectorization | Whole `(N, T)` matrices per method, one Generator call each | Python per-sim loop | Deterministic + fast; single call fixes draw order |
| Gate integration | New `rtb.campaign.montecarlo_gate` reuses `machine.transition()` unchanged | Inline edit of `transition()`/`service.py` | Additive; preserves guard order, atomicity, and OOS lock byte-for-byte |
| Result persistence | Additive migration 004 `monte_carlo_results` table (new table only) | New column on existing tables | Append-only/forward-only migration rule; zero change to Phase 1-4 structure |

## Data Flow

    DealRepository.list_for_backtest(bt)
        │
        ▼
    extract_pnl_series(deals) ── pair_deals() ──► pairing_ok? ──no──► DegradedInputError (fail closed)
        │ yes                                                          EmptyInputError / InsufficientTradesError
        ▼
    PnLSeries(net_pnl[T], starting_balance)
        │
        ▼  Generator(PCG64(derive_seed(campaign,candidate)))
    run_monte_carlo(series, config)
        │  cost-perturb base → {reorder | bootstrap | dropout} FIXED order → (N,T) matrices
        │  equity = starting_balance + cumsum(axis=1); max-DD, final profit, losing streak; percentiles/ruin/CI
        ▼
    MonteCarloResult (frozen, to_json)
        │
        ▼
    montecarlo_gate.evaluate(...) ── criterion(real_max_dd ≤ dd_p90) ──► transition(MONTE_CARLO_PASSED | CANDIDATE_REJECTED)
                                                                          └─► monte_carlo_results INSERT (same txn)

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/robustness/__init__.py` | Create | Public surface: `run_monte_carlo`, `MonteCarloConfig`, `MonteCarloResult`, `extract_pnl_series`, errors |
| `backend/src/rtb/robustness/input.py` | Create | `extract_pnl_series(deals)` + fail-closed detection |
| `backend/src/rtb/robustness/config.py` | Create | `MonteCarloConfig` (frozen) |
| `backend/src/rtb/robustness/models.py` | Create | `MonteCarloResult` frozen dataclass + `to_dict()/to_json()` |
| `backend/src/rtb/robustness/engine.py` | Create | Seeded Generator, 4 vectorized methods, reductions, `derive_seed()` |
| `backend/src/rtb/robustness/errors.py` | Create | `RobustnessError`, `DegradedInputError`, `EmptyInputError`, `InsufficientTradesError` |
| `backend/src/rtb/campaign/montecarlo_gate.py` | Create | Gate adapter; criterion outside txn, reuses `machine.transition()` |
| `backend/src/rtb/storage/schema.py` | Modify (additive) | Migration 004: new `monte_carlo_results` STRICT table only |
| `backend/src/rtb/storage/campaigns.py` | Modify (additive) | `MonteCarloResultRepository` (create/get); no edits to existing repos |

## Interfaces / Contracts

```python
@dataclass(frozen=True, slots=True)
class MonteCarloConfig:
    n_simulations: int = 1000
    methods: tuple[str, ...] = ("cost", "reorder", "bootstrap", "dropout")  # fixed draw order
    dropout_rate: float = 0.10
    per_trade_cost: float = 0.0          # additive account-currency cost
    slippage_max: float = 0.0            # random per-trade extra cost draw upper bound
    ruin_threshold_pct: float = 50.0     # % of starting balance
    starting_balance: float = 10_000.0
    min_trades: int = 30
    seed: int | None = None              # None → derive_seed(campaign, candidate)

@dataclass(frozen=True, slots=True)
class MonteCarloResult:
    n_simulations: int; seed: int; methods: tuple[str, ...]
    starting_balance: float; real_max_drawdown: float
    dd_p50: float; dd_p80: float; dd_p90: float; dd_p95: float
    profit_p10: float; profit_p50: float; profit_p90: float
    losing_streak_p50: int; losing_streak_p90: int; losing_streak_max: int
    risk_of_ruin: float; expectancy_ci_low: float; expectancy_ci_mid: float
    expectancy_ci_high: float; prob_end_negative: float
    # to_dict() fixed key order; to_json() compact separators, no sort_keys
```

Gate: `evaluate_monte_carlo_gate(conn, *, campaign, candidate, result, real_max_drawdown, usage, now_utc, criterion=default_criterion, reason="") -> Candidate`. Guard candidate is `SENSITIVITY_PASSED`; compute pass OUTSIDE any transaction; on pass call `transition(target=MONTE_CARLO_PASSED)`, on fail `transition(target=CANDIDATE_REJECTED)`; persist result JSON in the same txn scope via repository. Default criterion: `real_max_drawdown <= result.dd_p90`.

## Testing Strategy

| Layer | What to Test | Approach |
|---|---|---|
| Unit | Byte-identical replay | Same series+seed+config run twice (and via `rng.spawn` isolation) → equal `to_json()` |
| Unit | Different seed differs | Two seeds → differing percentiles (non-degenerate) |
| Unit | Reorder preserves multiset | `sorted(sim)==sorted(base)`, sum unchanged |
| Unit | Dropout reduces | Active trade count `< T`, consistent with rate |
| Unit | Bootstrap repeats | Length `T`, repeats possible over fixed seed |
| Unit | Cost applied before resample | Perturbed base feeds every method |
| Unit | Fail-closed | `pairing_ok=False` / empty / `< min_trades` raise typed errors, no result |
| Golden | Percentiles | Fixed deals + fixed seed → pinned expected `MonteCarloResult` JSON fixture |
| Integration | Gate pass/reject | Seeded criterion drives `MONTE_CARLO_PASSED` vs `CANDIDATE_REJECTED`; OOS lock + atomicity untouched |
| Integration | Determinism of seed | `derive_seed` stable across processes (subprocess check) |

All deterministic; no MT5 process launched by any path.

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary. Pure numpy computation + SQLite additive writes.

## Migration / Rollout

Migration 004 adds only the `monte_carlo_results` STRICT table (forward-only, append-only migration rule). Rollback = revert `rtb.robustness` + `montecarlo_gate`; `MONTE_CARLO_PASSED` returns to an un-evaluated occupiable state. No Phase 1-4 behavior change.

## Open Questions

- [ ] Confirm gating metrics: DD-only (`real_max_dd ≤ dd_p90`) vs also requiring `risk_of_ruin ≤ ceiling`.
- [ ] Cost basis: fixed per-trade vs per-lot slippage (design assumes fixed account-currency additive).
- [ ] `starting_balance` source: config value (assumed) vs derived from first `balance` deal row.
