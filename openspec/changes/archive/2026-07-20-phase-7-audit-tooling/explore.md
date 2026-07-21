# Exploration — Phase 7: Demo/real audit tooling (System B)

Read-only exploration. No implementation. Grounded in the current codebase.

## Purpose

Phase 7 is the human-controlled counterpart (System B) to the automatic
research factory (System A). It performs **on-demand audits** comparing a
live/demo trading result against the frozen research envelope, and this is
where the **threshold/pass-fail policy** lives — Phase 3 deliberately shipped
`compare_to_baseline()` with per-metric deviations but NO pass/fail field,
deferring classification to Phase 7.

System B operates against `audit_readonly` terminals ONLY, strictly read-only,
never trade control.

## Current state (grounded)

- **Baseline comparison seam** — `backend/src/rtb/analytics/baseline.py:148-157`:
  `compare_to_baseline()` returns per-metric raw + percentage deviation over 16
  fixed metrics, deliberately with no pass/fail field (docstring assigns
  thresholding to Phase 7). `compare_run_to_active_baseline()` (lines 160-187)
  is the storage-aware wrapper, raising `NoActiveBaselineError` when no baseline
  is active for that exact strategy version.
- **Research envelope** — `backend/src/rtb/campaign/manifest.py:193-264`:
  `build_manifest()` embeds all four robustness-evidence rows verbatim into the
  write-once `approved_packages` row (migration 007,
  `backend/src/rtb/storage/schema.py:552-559`). This is a DIFFERENT evidence
  source than the Phase 3 `baselines` table — the two are NOT linked by foreign
  key anywhere in the schema.
- **Read-only ingestion gap (confirmed)** — `mt5client/history.py` `get_deals()`
  returns `DealRecord` (`mt5client/types.py:64-76`) whose shape
  (`ticket, order, time, symbol, type, volume, price, profit`) is INCOMPATIBLE
  with `rtb.storage.repositories.Deal` (needs `direction, commission, swap,
  balance`, consumed by `compute_deal_analytics()`,
  `analytics/deals.py:35,41-53`). `ingest_report()` (`storage/ingest.py:157-268`)
  is hard-typed to Phase 2's `BacktestReport`/`TesterDeal`, which only a
  `research`-mode terminal can produce (Phase 2's guard refuses `audit_readonly`
  unconditionally). **Phase 7 cannot reuse `ingest_report()` as-is; a new
  adapter/ingestion path is required.**
- **Safety boundary reconfirmed** — `permissions/capabilities.py:81-86`:
  `MODE_CAPABILITIES[Mode.AUDIT_READONLY]` = read-only capabilities only; no
  trade member exists in the `Capability` enum at all. `factory.py`'s
  `ToolSet.__init__` and `build_toolset` both fail closed and re-validate exact
  capability-set equality. `mcp/server.py`'s `_CAPABILITY_TOOL_DEFINITIONS`
  (lines 176-235) is the sole registration table. Any Phase 7 capability must
  stay pure-read/compute.
- **Threshold-policy precedent** — `campaign/montecarlo_gate.py:188-215`
  (`MonteCarloCriterion = Callable[[...], bool]`, default + opt-in builder,
  evaluated outside any transaction) plus `robustness/config.py`'s
  `MonteCarloConfig` (frozen/slotted, `__post_init__` fail-closed bounds
  validation) is the established pattern Phase 7's audit-threshold config /
  criterion should mirror.
- **Storage** — migrations 001-008 are golden-hash-pinned byte-identical
  (`test_storage_schema_migration_008.py:188-210`); a Phase 7 migration 009
  must be strictly additive. No `audit_results`-shaped table exists yet; no
  table currently threads terminal/account identity (demo vs. real) through to
  any record.

## Affected areas

- `backend/src/rtb/analytics/baseline.py` — threshold layer sits on top of this seam
- `backend/src/rtb/campaign/manifest.py`, `backend/src/rtb/storage/schema.py:552-800` — frozen envelope source
- `backend/src/rtb/mt5client/history.py`, `backend/src/rtb/mt5client/types.py` — live read surface, shape-incompatible with storage `Deal`
- `backend/src/rtb/storage/ingest.py` — not directly reusable for live data
- `backend/src/rtb/permissions/capabilities.py`, `factory.py`, `backend/src/rtb/mcp/server.py` — safety-invariant boundary
- `backend/src/rtb/campaign/montecarlo_gate.py:188-215`, `backend/src/rtb/robustness/config.py` — criterion/config pattern to mirror
- `backend/src/rtb/storage/schema.py` — additive migration-009 constraint

## Design forks (for the proposal to resolve — NOT decided here)

1. **Envelope source.**
   - (a) Approved-package evidence only — reuses the immutable Phase 6 artifact;
     but aggregate robustness stats, not the per-metric `BaselineComparison`
     shape — needs a new comparison function. Effort: Medium.
   - (b) Live-recomputed baseline via `compare_to_baseline()` — reuses the
     existing seam almost verbatim; but `baselines` isn't guaranteed to match the
     exact approved package version, and `NoActiveBaselineError` can block a valid
     audit. Effort: Low-Medium.
   - (c) Both, reconciled — most complete picture; most implementation surface.
     Effort: High.

2. **Audit shape.**
   - (4a) Pure function + thin storage — fits System B's "on-demand, not
     always-on" framing. Effort: Low-Medium.
   - (4b) Stateful gate mirroring the campaign gates — reuses hardened atomicity
     patterns but invents a new FSM concept that does not exist for approved
     packages today. Effort: High.

3. **Trigger surface.**
   - (5a) New MCP tool on the `audit_readonly` toolset — fits the existing
     closed-dispatch MCP pattern; needs careful capability threading. Effort: Medium.
   - (5b) Library entry point — lowest-risk to the safety-invariant surface. Effort: Low.
   - (5c) Staged both — library first, MCP tool layered later. Effort: Low-then-Medium.

## Exploration lean (signals only — proposal makes the call)

Option (c) both envelope sources for completeness, (4a) pure function + thin
storage matching the "not continuous monitoring" framing, and (5b)→(5a) library
first / MCP tool later for lowest safety-surface risk.

## Risks

- **Safety-invariant risk**: any new `Capability` / `MODE_CAPABILITIES` widening
  must clear `test_permissions.py::TestNoTradeCapabilityExists` and the
  `ReadOnlyMT5Proxy` allowlist. Must stay pure-read/compute.
- **Data-shape gap**: `DealRecord` vs. storage `Deal` incompatibility must be
  resolved (investigate whether MT5's live API exposes commission/swap/balance
  per-deal, or accept a reduced audit metric set).
- **Envelope ambiguity**: `baselines` and `approved_packages` are unlinked —
  must be an explicit proposal decision.
- **Migration discipline**: migration 009 must not touch golden-hash-pinned 001-008.
- **Provenance gap**: no terminal/account identity (demo vs. real) is threaded
  through any record today.

## Next

`sdd-propose`.
