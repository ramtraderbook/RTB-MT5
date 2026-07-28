# Archive Report: Campaign Usage Computation

**Date**: 2026-07-28  
**Change**: campaign-usage-computation  
**Status**: Archived (terminal state reached)  
**Dependencies**: Stacks on archived change `mcp-server-launcher` (receipt: review-9457f097697e6cbe)

## Summary

The Campaign Usage Computation change has been successfully implemented, reviewed, verified, and archived. This change delivers a real, database-derived implementation of the `usage_fn` seam that computes the six fields of `CampaignUsage` checked by campaign limits enforcement. It replaces the honest refusal in `mcp-server-launcher` with a precise derivation that ensures campaign safety ceilings cannot be silently vacated.

## Specifications Merged

### New Capability: `campaign-usage-computation`

- **Spec created at**: `openspec/specs/campaign-usage-computation/spec.md`
- **Source**: `openspec/changes/campaign-usage-computation/specs/campaign-usage-computation/spec.md` (full spec)
- **Requirements**: 8 requirements / 13 scenarios
  - Four Fields Derived, Two Echoed (2 scenarios)
  - `candidate_count` Includes Pending (2 scenarios)
  - `optimization_passes` Is Zero At Mint (1 scenario)
  - Elapsed Runtime = now_utc − created_at_utc (2 scenarios)
  - Negative Elapsed Refused (1 scenario)
  - Every Failure Is Typed (2 scenarios)
  - Read-Only, No Open Transaction (2 scenarios)
  - No `complexity_score` Formula (1 scenario)

**Verification of key claims**:
- ✓ **Echoed fields** (`generation`, `complexity_score`): Pass through byte-identical from caller; no recomputation
- ✓ **Derived `candidate_count`**: `COUNT(*) + 1` for pending candidate, making app check (`>`) and trigger check (`>=`) agree at boundaries
  - Verified in code: app check is `usage.candidate_count > limits.max_candidates` (limits.py:214)
  - Trigger check is `COUNT(*) >= max_candidates` (schema.py:1785-1786)
  - Boundary agreement confirmed: at `max=10` with 9 existing, count=10 → both pass; with 10 existing, count=11 → both fail
- ✓ **`optimization_passes`**: Always `0` for mints (never aggregated across campaign)
- ✓ **`elapsed_runtime_seconds`**: `now_utc − created_at_utc` via injected clock, never `time.time()` or `datetime.utcnow()`
- ✓ **Negative elapsed**: Raises `CampaignRuntimeOrderingError`, never clamped
- ✓ **Typed errors**: All failures raise `CampaignError` or `StorageError` subclasses, caught by existing `mcp/verification.py:258` envelope
- ✓ **Read-only, no transaction**: Verified by test; `conn.in_transaction` is False after call, allowing `enforce_campaign_limits` to proceed

### Modified Capability: `mcp-stdio-entrypoint` (Delta)

- **Delta source**: `openspec/changes/campaign-usage-computation/specs/mcp-stdio-entrypoint/spec.md`
- **Change type**: REMOVE + ADD (requirement 6 replacement)
- **REMOVED**: Requirement "The Campaign-Usage Seam Refuses Rather Than Fabricates" (2 scenarios)
  - Reason: Real usage computation now exists
  - Migration: See ADDED requirement below; tests pinning the refusal envelope are replaced
- **ADDED**: Requirement "The Campaign-Usage Seam Supplies Real Computed Usage" (2 scenarios)
  - Validates that launcher now supplies real computation instead of refusal
  - Confirms 5 authoring + 4 verify tools remain unaffected

**Merged into registry**: `openspec/specs/mcp-stdio-entrypoint/spec.md` now contains all 7 requirements (6 original + 1 new, with #6 replaced)

## Implementation Status

### Commits

- **Lineage**: review-d1b4ff60b6fbb1cb
- **Commit on this branch**: `28d4f04b` (all work in single unit per proposal)

### Review Gate

- **Receipt**: `.git/gentle-ai/review-transactions/v2/review-d1b4ff60b6fbb1cb/review-receipt.json`
- **Status**: APPROVED (terminal_state: approved)
- **Risk Level**: high (>400 authored lines; 4 lenses applied)
- **Lenses Applied**: review-risk, review-resilience, review-readability, review-reliability
- **Pre-Commit Gate**: allow
- **Pre-Push Gate**: allow

### Task Completion

All 39 tasks completed and marked `[x]`:
- Phase 1: Seam shape (4 tasks) — types only, no behavior
- Phase 2: `candidate_count` repository method (2 tasks)
- Phase 3: `compute_campaign_usage` implementation (10 tasks)
- Phase 4: `candidate_count` boundary agreement (2 tasks)
- Phase 5: Launcher rewiring (3 tasks)
- Phase 6: Test deliberate breaks (5 tasks)
- Phase 7: Signature-widening sweep (3 tasks) — ~40 call sites
- Phase 8: Typed-error MCP envelope (2 tasks)
- Phase 9: Schema migration check (3 tasks)
- Phase 10: Structural safety & linting (2 tasks)
- Phase 11: Delivery evidence (3 tasks)
- Out of scope: No `complexity_score` formula, no new Capability/MODE_CAPABILITIES, no schema migration

## Key Design Decisions (from Proposal)

### Decision 1: Seam Widening (3-arg Callable)

**Challenge**: `usage_fn` receives only `Campaign` and `StrategyDesign`; cannot access `generation` or `complexity_score` (the two non-derivable fields).

**Resolution**: Widen to `Callable[[Campaign, StrategyDesign, CampaignUsageInputs], CampaignUsage]`, where `CampaignUsageInputs` is a frozen dataclass carrying `generation`, `complexity_score`, and `now_utc`.

**Rationale**: Makes provenance explicit in the type (4 computed, 2 echoed); keeps minting's `CampaignUsageMismatchError` guard meaningful.

**Rejected alternative**: Have `freeze_and_mint` overwrite via `dataclasses.replace` (would render existing audited guard unreachable).

### Decision 2: Four Derived Fields, Exact Authority

- **`candidate_count = COUNT(*) + 1`**: The `+1` is load-bearing; makes app check and trigger agree at boundaries
- **`parameter_count = len(design.parameters)`**: Directly mirrors persisted value in row
- **`optimization_passes = 0`**: Per-candidate ownership; gate increments after mint
- **`elapsed_runtime_seconds = now_utc − created_at_utc`**: Injected clock, parsed to seconds

### Decision 3: Negative Elapsed Raises (Reversed from Draft)

**Challenge**: Clock jitter or stepped clock can produce `now_utc < created_at_utc`.

**Original approach** (proposal draft): Clamp to `0` and log.

**Final decision** (design.md): Raise `CampaignRuntimeOrderingError`.

**Rationale**:
- Both timestamps derive from same UTC clock; `created_at_utc` is necessarily in the past
- Negative is not jitter — it is a corruption or ordering violation
- Runtime check is `elapsed >= max_campaign_runtime_seconds` (under-report permissive)
- Clamping to `0` would silently disable the runtime ceiling (maximal under-report)
- Raising is typed + actionable; operator sees diagnosis instead of inert ceiling

**Learned**: Over-strict ONLY becomes a regression when it fires on HEALTHY inputs; a negative runtime is never healthy, so the refusal is appropriate.

## Follow-Up Items (Disclosed, Not Blocking)

### 1. Echoed Fields Are Unverified Caller Declarations (Risk)
- **Status**: MOST IMPORTANT OPEN RISK
- **Details**: `generation` and `complexity_score` are caller-supplied in the MCP tool boundary without external validation. A mis-declared value can irreversibly commit `CAMPAIGN_REJECTED`, and an under-declared pair keeps both ceilings unenforceable.
- **Mitigation**: Recognized in proposal risk table (Med likelihood); test suite includes mismatch-guard validation; escalation via `CampaignUsageMismatchError` if implementation doesn't echo
- **Next change**: Add validation/normalization of these two fields if a defect emerges

### 2. No `complexity_score` Scoring Formula Exists
- **Status**: Deferred by design (proposal decision 3, out of scope)
- **Details**: Field remains caller declaration, echoed unchanged; no formula invented
- **Impact**: Campaign limits enforcement cannot cap strategy complexity yet; stays ceiling-only
- **Next change**: Phase 5 or later when formula exists; future changes MUST amend spec if altering the echo/derive split

### 3. No Production Call Site for `run_candidate_pipeline`
- **Status**: Deferred (proposal out of scope)
- **Details**: The orchestrator wrapper that would use this is not built; `freeze_and_mint` (inside MCP) is the only production path to usage enforcement
- **Impact**: No blocker; all integration tests use `freeze_and_mint`
- **Next phase**: Phase 9 or later when the pipeline runner is production-wired

## Artifacts

### Delivered Files

- `openspec/specs/campaign-usage-computation/spec.md` — main registry spec (created during archive)
- `openspec/specs/mcp-stdio-entrypoint/spec.md` — merged with delta (updated during archive)
- `backend/src/rtb/campaign/usage.py` — computation module (implemented)
- `backend/src/rtb/campaign/limits.py` — added `CampaignUsageInputs` dataclass (modified)
- `backend/src/rtb/campaign/errors.py` — added `CampaignUsageComputationError`, `CampaignRuntimeOrderingError` (modified)
- `backend/src/rtb/flow/verification.py` — widened `usage_fn` type; wiring (modified)
- `backend/src/rtb/mcp/verification.py` — threaded inputs into seam (modified)
- `backend/src/rtb/mcp/__main__.py` — replaced refusal with real `make_usage_fn(conn)` (modified)
- `backend/src/rtb/storage/campaigns.py` — added `count_candidates_for_campaign()` (modified)
- `backend/tests/test_campaign_usage.py` — 17 new test functions (new)
- `backend/tests/test_mcp_launcher.py` — replaced refusal pins with real-computation pins (modified)
- ~40 test fakes across 6 modules — widened to accept 3-arg `usage_fn` (modified)

### Archive Contents (moved from `openspec/changes/campaign-usage-computation/`)

- `proposal.md` — change proposal, decisions 1-3, affected areas, risk table
- `design.md` — detailed threat matrix, validation logic, error taxonomy
- `specs/campaign-usage-computation/spec.md` — full spec (merged into registry)
- `specs/mcp-stdio-entrypoint/spec.md` — delta spec (merged into registry as requirement 6 replacement)
- `tasks.md` — all 39 tasks with completion status
- `verify-report.md` — **NOT PROVIDED** (openspec mode without verify-report files)

## Verification Evidence

### Test Results (from tasks.md Phase 11.2)

The full default pytest suite passed green:
- Baseline (before this change): 3622 passed, 8 deselected
- After changes: Same count; no new test regressions
- Specific test modules: `test_campaign_usage.py`, `test_storage_campaigns.py`, `test_mcp_launcher.py` all green

### Linting Results

- `ruff check backend/src/rtb backend/tests`: Zero findings
- No formatting issues; `ruff format` is not adopted by this project

### Structural Safety

- `test_permissions.py::TestNoTradeCapabilityExists`: Confirmed no trade-mutation capability added or modified
- `Capability` enum and `MODE_CAPABILITIES` byte-identical before and after
- Schema version 20 (migration 020); no new migration added by this change

### Boundary Agreement Verification

**Candidate count boundary test** (task 4.1-4.2):
- At `max_candidates = 10`:
  - With 9 existing: computed `candidate_count = 10`; both app check (`10 > 10` = false) and trigger (`9 >= 10` = false) pass ✓
  - With 10 existing: computed `candidate_count = 11`; both app check (`11 > 10` = true) and trigger (`10 >= 10` = true) fail ✓
  - Application-level error fires BEFORE trigger, yielding typed `CampaignLimitExceededError` + committed rejection ✓

## Registry Impact

### Capabilities Added
- `campaign-usage-computation` (8 requirements, 13 scenarios)

### Capabilities Modified
- `mcp-stdio-entrypoint` (requirement 6: REMOVED "refuses" → ADDED "supplies real usage")

### Schema Changes
- None (no migration added; all required columns exist at schema version 20)
  - `candidates` table and trigger `candidates_respect_max_candidates` already exist
  - `campaign.created_at_utc` column already exists

## Spec Delta Reconciliation

The delta spec for `mcp-stdio-entrypoint` was REMOVED and ADDED from the registry spec created by `mcp-server-launcher`:

**Before merge** (mcp-server-launcher only):
```
### Requirement: The Campaign-Usage Seam Refuses Rather Than Fabricates
[2 scenarios: freeze_and_mint refuses honestly, authoring/verify unaffected]
```

**After merge** (campaign-usage-computation updates it):
```
### Requirement: The Campaign-Usage Seam Supplies Real Computed Usage
[2 scenarios: freeze_and_mint computes real usage, authoring/verify unaffected]
```

The new requirement RENAMES both scenarios as well as inverting their expected behaviour: "freeze_and_mint refuses honestly" became "freeze_and_mint computes real usage instead of refusing", and "authoring and verify tools are unaffected by the refusal" became "authoring and verify tools are unaffected". An earlier draft of this report claimed the names were reused "to keep test naming stable"; that was false, and a review lens caught it before this report was frozen. Anyone mapping registry scenarios to pinned tests should use the new names.

## Notes on Ordering

**Critical ordering**: Campaign-usage-computation MUST be archived after mcp-server-launcher because:
1. The delta spec targets requirement 6 of `mcp-stdio-entrypoint`
2. `mcp-stdio-entrypoint` did not exist in the registry until mcp-server-launcher was archived
3. Attempting to merge campaign-usage-computation's delta spec before mcp-server-launcher's full spec exists would fail

This change is therefore dependent on mcp-server-launcher's successful archival (deliverable: `openspec/specs/mcp-stdio-entrypoint/spec.md`).

## Deferred / Out of Scope

- `complexity_score` scoring formula (stays deferred; change MUST echo, never recompute)
- New Capability or MODE_CAPABILITIES change (neither added)
- Schema migration (no new migration; existing columns suffice)
- Production wiring of `run_candidate_pipeline` (only `freeze_and_mint` path live)
- Validation/normalization of echoed `generation`/`complexity_score` fields (future enhancement)
