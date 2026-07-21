# Proposal: Phase 7 — On-Demand Demo/Real Audit Tooling (System B)

## Intent

Phase 3 shipped `compare_to_baseline()` with per-metric deviations but deliberately no pass/fail — classification was deferred to Phase 7. Today a human running an approved strategy on demo/real has no structural way to answer "is the live result still inside the research envelope?". Phase 7 delivers the minimum vertical: live deals → analytics → envelope comparison → fail-closed verdict → immutable record.

## Scope

### In Scope
- Additive widening of `mt5client` `DealRecord` with fields the raw MT5 payload already carries (`entry`, `commission`, `swap`, `fee`, `position_id`) — currently dropped in `get_deals()` mapping.
- New audit adapter: `DealRecord` sequence → storage-`Deal` shape, with deterministic running-balance reconstruction over full account history (incl. balance-type deals).
- Fail-closed `AuditThresholdConfig` (frozen/slotted, `__post_init__` bounds, JSON-serializable) + pure `AuditCriterion` callable with default, mirroring `MonteCarloConfig`/`MonteCarloCriterion`.
- Pure `evaluate_audit()` returning a verdict over `BaselineComparison`.
- Migration 009 (strictly additive; 001-008 byte-identical): write-once `audit_results` table with `approved_package_id` FK, terminal/account provenance, comparison payload, verdict.
- Library entry point `run_audit()` wiring the vertical end-to-end.

### Out of Scope (non-goals)
- Any MCP tool / `Capability` enum member / `MODE_CAPABILITIES` change — deferred to a later slice.
- Reconciling `approved_packages` manifest evidence with `baselines` (no FK today); manifest-evidence comparison deferred.
- Continuous monitoring, scheduling, or any System B state machine.
- Any trade/order-mutation surface — forbidden permanently.

## Resolved forks

| Fork | Decision | Rationale |
|------|----------|-----------|
| Envelope source | Baseline (`compare_to_baseline`) for metrics; `approved_package_id` FK for provenance | Reuses the existing per-metric seam verbatim; package anchors "what was approved". Missing/stale baseline → fail-closed BLOCKED outcome, never PASS. Full reconciliation = later slice. |
| Audit shape | Pure function + thin write-once storage | Matches documented "on-demand, not continuous"; no new FSM; immutability via `approved_packages`-style triggers, not state. |
| Trigger surface | Library entry point only (staged: MCP later) | Zero safety-surface risk now; MCP wrapper layers on later without redesign. |
| Data-shape gap | Adapt: widen `DealRecord` (fields exist in raw payload); derive `balance` in adapter | Verified `get_deals()` drops available fields; only `balance` is not per-deal in MT5 → reconstruct deterministically; if preconditions fail, audit is BLOCKED (fail-closed). Fallback if design finds reconstruction unsound: reduced metric subset, explicitly versioned. |

## Capabilities

### New Capabilities
- `live-deal-adaptation`: widened live deal reads adapted to analytics `Deal` shape with balance reconstruction.
- `audit-verdict`: threshold policy, pure verdict evaluation, write-once audit result persistence.

### Modified Capabilities
- `mt5-readonly-client`: `DealRecord` gains additive read-only fields (no new API calls; `history_deals_get` already allowlisted).

## Open for design phase
- Balance-reconstruction anchor rule and precondition checks; metric subset fallback trigger.
- `audit_results` exact columns, verdict taxonomy (PASS/FAIL/BLOCKED), idempotency hash.

## Affected Areas

| Area | Impact |
|------|--------|
| `mt5client/types.py`, `history.py` | Modified (additive fields) |
| `rtb/audit/` (new) | New — adapter, config, criterion, `evaluate_audit`, `run_audit` |
| `storage/schema.py` | Migration 009 additive |
| `analytics/baseline.py`, `permissions/*`, `mcp/server.py` | Unchanged |

## Stacked-PR forecast (400-line budget)
1. PR1: `DealRecord` widening + adapter + balance reconstruction + tests.
2. PR2: threshold config + criterion + `evaluate_audit` + tests.
3. PR3: migration 009 + repository + `run_audit()` + golden-hash tests.

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Balance reconstruction unsound for partial histories | Med | Fail-closed BLOCKED; documented reduced-metric fallback |
| Safety-invariant regression suspicion | Low | No capability/proxy change at all in MVP; source-scan test unchanged |
| Migration 009 touches pinned SQL | Low | Golden-hash tests 001-008 must pass unmodified |

## Rollback Plan
Revert PRs in reverse order. Migration 009 is additive; a database already at user_version 9 is harmless to older readers (table unused). No config or data migration to undo.

## Success Criteria
- [ ] `run_audit()` yields PASS/FAIL/BLOCKED for a live window against an approved package, fail-closed on any missing input.
- [ ] `audit_results` row is write-once (UPDATE/DELETE trigger-refused) with terminal/account provenance.
- [ ] Migrations 001-008 golden hashes and `TestNoTradeCapabilityExists` pass unmodified.

## Proposal question round — RESOLVED (user-confirmed)

1. **Verdict granularity** → Single overall PASS/FAIL/BLOCKED verdict, AND the
   per-metric deviation detail (the `BaselineComparison` payload) is persisted
   alongside it in the `audit_results` record for traceability. No per-metric
   pass/fail flags in MVP — just the global verdict plus the raw per-metric
   deviations.
2. **FAIL consequence** → Purely informational. A FAIL verdict is recorded and
   surfaced to the human; it mutates nothing (no flag on the approved package),
   consistent with System B being strictly read-only.
3. **Envelope source** → Phase 3 baseline via `compare_to_baseline()` for the
   per-metric computation, with the `approved_package_id` FK for provenance.
   Missing/stale baseline → fail-closed BLOCKED, never PASS. Manifest-evidence
   reconciliation stays a later slice.
4. **Demo vs. real thresholds** → Same threshold policy for both account kinds
   in the MVP. (A stricter-for-real axis may be added later; not now.)
5. **Trigger surface** → Library-only (`run_audit()`) is accepted for the MVP.
   MCP audit tool deferred to a later slice.
