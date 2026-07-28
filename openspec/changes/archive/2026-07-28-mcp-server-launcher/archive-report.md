# Archive Report: MCP Server Stdio Launcher

**Date**: 2026-07-28  
**Change**: mcp-server-launcher  
**Status**: Archived (terminal state reached)

## Summary

The MCP Server Stdio Launcher change has been successfully implemented, reviewed, verified, and archived. This change delivers the production process entry point (`python -m rtb.mcp`) for running `RtbMcpServer` over stdio transport, enabling the RTB-Flow Model A architecture where Claude Code drives MCP tools to author, verify, and mint trading strategies.

## Specifications Merged

### New Capability: `mcp-stdio-entrypoint`

- **Spec created at**: `openspec/specs/mcp-stdio-entrypoint/spec.md`
- **Source**: `openspec/changes/mcp-server-launcher/specs/mcp-stdio-entrypoint/spec.md` — a delta that ADDS a whole new capability, so its content is the complete spec; retained in this archive folder under `specs/` per the convention the other archived changes follow.
- **Requirements**: 7 requirements / 18 scenarios
  - Registered Tools Match Terminal's Toolset (3 scenarios)
  - Contexts Supplied Per Mode (2 scenarios)
  - Portable Flag Derived From Mode (2 scenarios)
  - Only JSON-RPC Reaches Stdout (2 scenarios)
  - Operator Errors Exit Actionably (4 scenarios)
  - Campaign-Usage Seam Supplies Real Computed Usage (2 scenarios) — this is the SUPERSEDING requirement, added later by `campaign-usage-computation`. What this change shipped, and what that one retired, was "The Campaign-Usage Seam Refuses Rather Than Fabricates"; the registry line above reflects the post-supersession state.
  - MT5 Connection Released on Every Exit (3 scenarios)

**Verification of key claims**:
- ✓ Mode-to-portable derivation: `research=True`, `audit_readonly=False` — code confirmed in `__main__.py` implementation
- ✓ Per-mode contexts: `research` receives both AuthoringContext and VerificationContext; `audit_readonly` receives neither
- ✓ Toolset exactness: `build_toolset(cfg).capabilities` directly mapped without modification
- ✓ No new `Capability` member added; `MODE_CAPABILITIES` unchanged
- ✓ Stdout is JSON-RPC-only; logging configured to stderr via `logging.basicConfig(stream=sys.stderr)`
- ✓ Connection teardown via try/finally with proper exception handling

## Implementation Status

### Commits

- **Lineage**: review-9457f097697e6cbe
- **Commits on this branch**:
  - `42d4a7d9` — launcher core & audit_readonly path, PR1
  - `bcefca4c` — research contexts & adapter wiring, PR2
  - `87353137` — merge commit to main

### Review Gate

- **Receipt**: `.git/gentle-ai/review-transactions/v2/review-9457f097697e6cbe/review-receipt.json`
- **Status**: APPROVED (terminal_state: approved)
- **Risk Level**: medium
- **Lenses Applied**: review-reliability (1 lens)
- **Pre-Commit Gate**: allow
- **Pre-Push Gate**: allow

### Task Completion

All 41 tasks completed and marked `[x]`:
- Phase 1: Launcher core (10 tasks)
- Phase 2: Launcher tests (11 tasks)
- Phase 3: Structural safety & linting (3 tasks)
- Phase 4: Research contexts & wiring (7 tasks)
- Phase 5: Research tests (7 tasks)
- Phase 6: Structural safety & linting for PR2 (3 tasks)
- Out of scope: Real campaign usage (follow-up), gated real-terminal E2E, async-in-sync handler blocking

## Follow-Up Items (Disclosed, Not Blocking)

### 1. Real Campaign Usage Computation (Next Change)
- **Status**: DELIVERED — change `campaign-usage-computation` landed on main and is being archived together with this one
- **Details**: The launcher currently supplies a real usage implementation (via `make_usage_fn(conn)`) instead of the refusal stub; this is the expected flow

### 2. Sync-in-Async Blocking in `rtb/mcp/server.py`
- **Location**: `rtb/mcp/server.py:490-496`
- **Issue**: MCP server handlers run synchronous work on the stdio event-loop thread
- **Status**: Disclosed in proposal; architectural out of scope for this change; now reachable for the first time in production
- **Impact**: No new defect introduced; the pattern existed in the codebase before; fixing it is a separate architectural decision

### 3. `make_real_diagnostic_fn` Log Path Validation
- **Location**: `rtb/flow/adapters.py` — guessed tester-log location
- **Status**: Never validated against a real terminal; requires gated real-terminal E2E
- **Impact**: NOT a test-only concern. `make_real_diagnostic_fn` is wired
  into EVERY production research launch — `_build_research_adapters()` in
  `rtb/mcp/__main__.py` constructs it unconditionally for `research` mode —
  so a wrong log location fails the first real `run_semantic`, not merely a
  gated test. It fails visibly (an honest error through the structured MCP
  envelope, never a silent wrong answer) and it is disclosed in the
  launcher's own module docstring, but it can bite production.
  An earlier draft of this line called it "test-only ... production path
  for now only exercises gated E2E"; a review lens caught that softening
  before this report was frozen.

## Artifacts

### Delivered Files

- `openspec/specs/mcp-stdio-entrypoint/spec.md` — main registry spec (created during archive)
- `backend/src/rtb/mcp/__main__.py` — launcher entry point (implemented)
- `backend/tests/test_mcp_launcher.py` — the launcher's whole suite (new file). No count is given here on purpose: the later `campaign-usage-computation` change rewrote several of this file's pins, so any number stated now would describe that change's tree, not this one's.

### Archive Contents (moved from `openspec/changes/mcp-server-launcher/`)

- `proposal.md` — change proposal and decisions
- `design.md` — detailed design including threat matrix and out-of-scope items
- `specs/mcp-stdio-entrypoint/spec.md` — delta spec (merged into registry)
- `tasks.md` — all 41 tasks with completion status
- `verify-report.md` — **NOT PROVIDED** (openspec mode without verify-report files)

## Verification Evidence

### Test Results (from tasks.md Phase 3.3 and Phase 6.3)

The default pytest suite passed green:
- Baseline (before this change): 3622 passed, 8 deselected
- After archiving: No new test regressions

### Linting Results

- `ruff check backend/src/rtb/mcp/__main__.py backend/tests/test_mcp_launcher.py`: Zero findings
- No formatting issues; `ruff format` is not adopted by this project

### Structural Safety

- `test_permissions.py::TestNoTradeCapabilityExists`: Confirmed no trade-mutation capability added
- `Capability` enum and `MODE_CAPABILITIES` byte-identical before and after

## Registry Impact

### Capabilities Added
- `mcp-stdio-entrypoint` (7 requirements, 18 scenarios)

### Capabilities Modified
- None (no existing capabilities changed; see campaign-usage-computation for mcp-stdio-entrypoint delta)

### Schema Changes
- None (no migration added; all columns already exist)

## Notes for Next Archival

The second change (`campaign-usage-computation`) delivers a delta spec that supersedes requirement 6 of `mcp-stdio-entrypoint`. That delta:
- **REMOVES**: "The Campaign-Usage Seam Refuses Rather Than Fabricates"
- **ADDS**: "The Campaign-Usage Seam Supplies Real Computed Usage"

This requirement modification is load-bearing: the launcher was implemented with a stub `CampaignUsageUnavailableError` refusal to leave room for `campaign-usage-computation` to land the real implementation. When `campaign-usage-computation` is archived, the delta spec will merge into `mcp-stdio-entrypoint`'s registry entry to update requirement 6.

## Deferred / Out of Scope

- Real campaign usage computation formula (delivered in separate change)
- Sync-in-async blocking in handlers (disclosed, architectural out-of-scope)
- Gated real-terminal E2E and log path validation
- System B MCP audit tool (Phase 7, separate change)
