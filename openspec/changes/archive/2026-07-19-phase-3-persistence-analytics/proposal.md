# Proposal: Phase 3 — Persistence & Analytics

(Context: `rtb-mt5/kickoff-decisions` #2831, interpreter gate #2840. Builds on Phase 2 `rtb.tester.report.BacktestReport`.)

## Intent

Phase 2 produces parsed backtest reports (metrics + per-deal records) that evaporate after each run. Phase 3 gives the research factory durable memory: a local SQLite registry of strategies, backtest runs, and deals, plus deterministic Magic-Number analytics and baseline comparison — the data substrate for later campaign state (Phase 4), robustness (Phase 5), and audits (Phase 7).

## Scope

### In Scope
- SQLite persistence layer (stdlib `sqlite3`) under `backend/src/rtb/storage/`: schema init/migrations; tables `strategies` (strategy_id, magic_number, symbol, timeframe, version), `backtests` (run linked to strategy + summary metrics), `deals` (full per-deal granularity: magic, symbol, type, direction, volume, price, order_id, commission, swap, profit, balance, time, comment).
- Idempotent ingestion of a Phase-2 `BacktestReport` keyed by strategy_id + magic_number; safe re-ingest (no duplicate deals).
- Deal-level analytics (numpy/pandas): net profit, profit factor, max drawdown, trade count, win rate, avg/median trade duration (paired in/out deals), commission+swap cost, long/short bias, monthly breakdown. JSON-serializable outputs.
- Baselines: store approved baseline metrics per strategy; compare newly-ingested analytics vs baseline and report deviations.

### Out of Scope (deferred)
- `deployments`/`accounts`/`demo_reviews`/`live_reviews`/`audit_decisions` tables + audit workflow (Phase 7).
- Campaign state machine, OOS write-once lock (Phase 4).
- Walk-forward/sensitivity/Monte-Carlo (Phase 5); MLflow + skfolio (Phase 8).
- Live trading, network access — purely local persistence/analysis.

## Capabilities

### New Capabilities
- `strategy-persistence`: SQLite schema, init/migrations, strategies/backtests/deals storage, forward-compatible with the fuller registry.
- `report-ingestion`: idempotent persistence of a parsed `BacktestReport` into the registry.
- `deal-analytics`: deterministic per-strategy/Magic-Number metrics from stored deals.
- `baseline-comparison`: approved baselines + deviation reporting against new runs.

### Modified Capabilities
- None (`backtest-report-parsing` is consumed, not changed).

## Approach

Repository-style storage module wrapping `sqlite3` (WAL, foreign keys, explicit schema_version). Analytics reads deals into pandas, pairs entry/exit deals (`direction` in/out) into trades, computes metrics deterministically. Baselines are rows, not files. Add `pandas`+`numpy` deps (cp314 wheels confirmed).

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/storage/` | New | schema, connection, repositories, ingestion |
| `backend/src/rtb/analytics/` | New | deal analytics, baseline comparison |
| `backend/pyproject.toml` | Modified | add pandas, numpy |
| `backend/tests/` | New | storage + analytics tests |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Deal pairing (in/out) ambiguity breaks duration/win-rate | Med | pair per position sequence; fall back to per-deal stats + flag |
| Schema not forward-compatible with Phase 4–7 tables | Med | schema_version + additive migrations; reserve names |
| Re-ingest duplicates deals | Low | deterministic run identity + UNIQUE constraints, upsert |

## Rollback Plan

Delete `backend/src/rtb/storage/` and `backend/src/rtb/analytics/`, remove pandas/numpy from deps, delete local `.db` file. No existing modules are modified beyond dependency metadata.

## Dependencies

- Phase 2 `rtb.tester.report` (shipped). `pandas`, `numpy` (cp314 wheels verified #2840). `sqlite3` stdlib.

## Success Criteria

- [ ] Ingesting the same report twice yields identical DB state (idempotent).
- [ ] Analytics on stored deals reproduce report headline metrics (net profit, trades, PF) and are deterministic across runs.
- [ ] Baseline comparison outputs structured deviations for a changed run.
- [ ] Per-deal granularity preserved (round-trip: report deals == stored deals).
