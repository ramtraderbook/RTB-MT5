# Design: Phase 3 — Persistence & Analytics

## Technical Approach

Two new, strictly separated packages: `rtb.storage` (stdlib `sqlite3`, thin repositories, additive migrations) and `rtb.analytics` (pandas/numpy pure functions over stored deals). Analytics never issues SQL; it consumes DataFrames produced by repositories. `ingest_report()` is the only bridge from Phase-2 `BacktestReport` into rows. Phase 1/2 code is untouched.

```
backend/src/rtb/storage/
  __init__.py      public re-exports
  db.py            connect(path | ":memory:") -> sqlite3.Connection (WAL, foreign_keys=ON)
  schema.py        MIGRATIONS tuple + apply_migrations(conn) via PRAGMA user_version
  repositories.py  StrategyRepository, BacktestRepository, DealRepository, BaselineRepository
  ingest.py        StrategyBinding + ingest_report() (idempotent)
backend/src/rtb/analytics/
  __init__.py
  models.py        frozen dataclasses with to_dict() (JSON-safe primitives only)
  pairing.py       FIFO in/out deal pairing + documented ambiguity fallback
  deals.py         compute_deal_analytics(df) -> DealAnalytics
  baseline.py      compare_to_baseline() -> BaselineComparison
```

## Architecture Decisions

| Decision | Choice | Rejected | Rationale |
|---|---|---|---|
| Persistence | stdlib `sqlite3` + repository classes | SQLAlchemy/ORM | Zero new heavy deps; deterministic explicit SQL; local single-writer tool |
| Migrations | `PRAGMA user_version` + append-only `MIGRATIONS` tuple, each applied in one transaction | `schema_version` table; Alembic | Simplest stdlib mechanism; scripts are additive-only, never edited — Phase 4–7 tables (`deployments`, `accounts`, `demo_reviews`, `live_reviews`, `audit_decisions`, `campaigns`, `oos_locks`) are RESERVED names for future migrations, not created now |
| Run identity | `run_hash` = sha256 of canonical JSON (binding + metrics + full deal list; `sort_keys`, compact separators, floats via `repr`) | Natural key (strategy, timerange) | Content hash catches any input drift; `UNIQUE(run_hash)` gives idempotent re-ingest |
| Strategy identity | `strategy_id` is the STABLE lineage key shared across versions; `(strategy_id, version)` is UNIQUE (one row per version); `magic_number` is UNIQUE PER VERSION, globally unique across the table; repository enforces both uniqueness checks in-transaction ahead of the schema's own UNIQUE constraints | `magic_number` as the shared lineage key (rejected — was the original, incorrect Phase 3 draft) | The magic number is the per-running-EA account-isolation key: each EA instance filters its own orders by its own magic. Two concurrent versions (e.g. v1.0.0 live + v1.1.0 in demo re-optimization) sharing one magic would collide on the account. `strategy_id` is the stable lineage identifier instead; a new version gets a new row, same `strategy_id`, incremented `version`, and a brand-new unique `magic_number` |
| Table typing | `STRICT` tables | Loose SQLite affinity | CPython 3.14 bundles SQLite ≥3.45; catch type drift at insert |
| Determinism | Caller-supplied timestamps; `seq` = report document order; stable sorts; fixed column order | `DEFAULT CURRENT_TIMESTAMP` | No wall clock anywhere in stored/derived output |
| Active baseline | Partial unique index `WHERE approved = 1` | App-level check | One active baseline per strategy enforced by the DB itself |

## Schema (migration 001)

`strategy_id` is the stable lineage key (shared by every version of one strategy); `(strategy_id, version)` is the per-version identity, UNIQUE; `magic_number` is UNIQUE per version, globally unique across the table (never shared, never a lineage key).

```sql
CREATE TABLE strategies (
  id INTEGER PRIMARY KEY, strategy_id TEXT NOT NULL, version INTEGER NOT NULL,
  magic_number INTEGER NOT NULL, symbol TEXT NOT NULL, timeframe TEXT NOT NULL,
  created_at_utc TEXT NOT NULL,
  UNIQUE (strategy_id, version),
  UNIQUE (magic_number)
) STRICT;

CREATE TABLE backtests (
  id INTEGER PRIMARY KEY, run_hash TEXT NOT NULL UNIQUE,
  strategy_id TEXT NOT NULL, strategy_version INTEGER NOT NULL,
  magic_number INTEGER NOT NULL, symbol TEXT NOT NULL, timeframe TEXT NOT NULL,
  ingested_at_utc TEXT NOT NULL,
  total_net_profit REAL NOT NULL, gross_profit REAL NOT NULL, gross_loss REAL NOT NULL,
  profit_factor REAL NOT NULL, expected_payoff REAL NOT NULL, total_trades INTEGER NOT NULL,
  max_drawdown REAL NOT NULL, max_drawdown_percent REAL NOT NULL,
  FOREIGN KEY (strategy_id, strategy_version) REFERENCES strategies (strategy_id, version)
) STRICT;

CREATE TABLE deals (
  id INTEGER PRIMARY KEY,
  backtest_id INTEGER NOT NULL REFERENCES backtests (id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,          -- report document order (determinism anchor)
  time_utc TEXT NOT NULL,        -- ISO-8601, naive tester server time
  deal_ticket INTEGER NOT NULL, symbol TEXT NOT NULL, type TEXT NOT NULL,
  direction TEXT NOT NULL, volume REAL NOT NULL, price REAL NOT NULL,
  order_ticket INTEGER NOT NULL, commission REAL NOT NULL, swap REAL NOT NULL,
  profit REAL NOT NULL, balance REAL NOT NULL, comment TEXT NOT NULL,
  UNIQUE (backtest_id, seq)
) STRICT;

CREATE TABLE baselines (
  id INTEGER PRIMARY KEY,
  strategy_id TEXT NOT NULL,
  backtest_id INTEGER NOT NULL REFERENCES backtests (id),
  analytics_json TEXT NOT NULL,  -- frozen DealAnalytics.to_dict() at approval time
  approved INTEGER NOT NULL DEFAULT 0 CHECK (approved IN (0, 1)),
  created_at_utc TEXT NOT NULL
) STRICT;
CREATE UNIQUE INDEX ux_baselines_active ON baselines (strategy_id) WHERE approved = 1;
```

## Report Ingestion

- Binding is explicit — `TesterDeal` carries no magic: `StrategyBinding(strategy_id, version, magic_number, symbol, timeframe)`; the referenced strategy row must already exist (fail loudly otherwise).
- `BacktestMetrics` fields map 1:1 onto `backtests` columns; `report.deals[i]` maps to a `deals` row with `seq = i`.
- `ingest_report(conn, report, binding, ingested_at_utc) -> IngestResult(backtest_id, created, run_hash)`. One transaction: if `run_hash` exists, return the existing id with zero writes; else insert backtest + all deals atomically.

## Deal Analytics

- Repository returns a DataFrame with a pinned column order/dtype map, ordered by `seq` (never time alone — ties).
- **Pairing** (`pairing.py`): exclude `type='balance'` rows (initial deposit). FIFO queue per symbol: `direction='in'` pushes an open lot; `'out'` consumes from the head, splitting partial closes (volume tolerance 1e-9). Each consumed slice = one trade (side from entry `type`, exit profit/commission/swap pro-rated by volume fraction, duration in seconds).
- **Fallback**: any ambiguity (`out` with no open `in`, residual unmatched volume, `in/out` reversal direction) sets `pairing_ok=False` — trade-level metrics become `None`, per-deal metrics are still computed, and `ambiguous_deals` count is reported. Never guess.
- **Metrics**: net profit (Σprofit+Σcommission+Σswap), gross profit/loss, profit factor, trade count, win rate, avg/median trade duration, cost totals, long/short bias, chronological monthly breakdown, max drawdown from the `balance` column.
- **Determinism**: pure functions; no wall clock, no randomness; `kind="stable"` sorts; `to_dict()` emits fixed key order; a double-run equality test enforces this.

## Baseline + Comparison

- `BaselineRepository.approve(...)`: demote current active row then promote the new one in a single transaction (satisfies the partial unique index).
- `compare_to_baseline(current, baseline) -> BaselineComparison(deviations: tuple[MetricDeviation, ...])`; `MetricDeviation(name, baseline, current, delta_raw, delta_pct)` with `delta_pct=None` when baseline is 0. No thresholds or verdicts — approval policy is Phase 4.

## File Changes

| File | Action |
|---|---|
| `backend/src/rtb/storage/{__init__,db,schema,repositories,ingest}.py` | Create |
| `backend/src/rtb/analytics/{__init__,models,pairing,deals,baseline}.py` | Create |
| `pyproject.toml` (repo root — there is no `backend/pyproject.toml`) | Modify: add `numpy>=2.3`, `pandas>=2.3` (cp314 wheels confirmed #2840) |
| `backend/tests/test_storage_{schema,repositories,ingest}.py` | Create |
| `backend/tests/test_analytics_{deals,pairing,baseline}.py` | Create |

## Testing Strategy

| Layer | What | Approach |
|---|---|---|
| Unit | Migrations, repositories, run-hash | `:memory:` SQLite; `user_version` advances; magic cross-lineage rejection |
| Unit | Pairing + analytics | Hand-computed fixture `BacktestReport`s built in code; golden expected values; ambiguity fixture triggers fallback; double-run determinism equality |
| Integration | Ingest idempotency + round-trip | `tmp_path` DB file (real WAL); ingest twice → identical `iterdump()`; stored deals == report deals; analytics reproduce headline metrics (net profit, trades, PF) within float tolerance |

No MT5 terminal required. New modules follow the no-subprocess convention (no process integration at all).

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary. Pure local file/DB/dataframe work.

## Migration / Rollout

Fresh DB is created and migrated on `connect()`. Rollback: delete the two packages, remove pandas/numpy from deps, delete the local `.db` file (per proposal).

## Open Questions

- [ ] Float tolerance for reconciling computed net profit vs the report headline (text round-trip): propose `abs <= 1e-6`, confirm at task time.
- [ ] Whether the deal `time` should later gain timezone provenance (tester server time is naive) — deferred; stored as-is for Phase 3.
