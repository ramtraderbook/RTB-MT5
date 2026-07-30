# Tasks: Kernel bulk close — Trade_CloseAllOwn

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~270-310 (dominated by new `test_flow_kernel_close_all.py`, ~180-220 lines) |
| 400-line budget risk | Low |
| Chained PRs recommended | No |
| Suggested split | Single PR |
| Delivery strategy | single-pr-default |
| Chain strategy | pending |

Decision needed before apply: No
Chained PRs recommended: No
Chain strategy: pending
400-line budget risk: Low

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Kernel function + version bump | PR 1 | `./.venv/Scripts/python.exe -m pytest backend/tests/test_flow_kernel_layout.py -q` | N/A — MQL5 never compiled in CI; real behavior only via gated real-terminal E2E | Revert `TradeManagement.mqh`, `StrategyContext.mqh`, `test_flow_kernel_layout.py` |
| 2 | staticcheck text sync + fixture | PR 1 (same) | `./.venv/Scripts/python.exe -m pytest backend/tests/test_flow_staticcheck.py -q` | N/A — pure static analysis, no runtime | Revert `staticcheck.py` message/docstring hunks + `good.mq5` |
| 3 | Model tests for the new entry point | PR 1 (same) | `./.venv/Scripts/python.exe -m pytest backend/tests/test_flow_kernel_close_all.py -q` | N/A — Python mirror of MQL5 traversal, not the compiled kernel | Delete `test_flow_kernel_close_all.py` |
| 4 | Post-merge operator action | Not a PR | N/A | One-time `finalize_failed()` call against the live DB | N/A — DB row, not code |

## Phase 1: Kernel

- [x] 1.1 Add `int Trade_CloseAllOwn(const SStrategyContext &ctx)` to `backend/mql5/kernel/TradeManagement.mqh` (after `Trade_CloseOwn`, line 123): snapshot own tickets via the same `PositionsTotal()`/`PositionGetTicket(i)`/`Ownership_IsOwn` walk `Ownership_CountOwn` uses (`PositionOwnership.mqh:41-54`), then one pass calling `Trade_CloseOwn(ctx, ticket)` per snapshot entry, `closed++` only on `true`. No reverse-index iteration, no re-scan. Doc comment records the `TRADE_RETCODE_DONE_PARTIAL`-counts-as-success residual (inherited, not widened).
- [x] 1.2 Bump `#define RTB_KERNEL_VERSION` `"1.3.0"` → `"1.4.0"` at `StrategyContext.mqh:51`; append a `// 1.4.0 --` changelog comment above it describing the behavior-surface addition (not a wire-format change).

## Phase 2: Version pin + staticcheck text sync

- [x] 2.1 Update the version-pin assertion at `backend/tests/test_flow_kernel_layout.py:75` to `'#define RTB_KERNEL_VERSION "1.4.0"'`.
- [x] 2.2 Update `staticcheck.py` docstring lines 24-34: "four trade-management entry points" → five, add `Trade_CloseAllOwn` to the enumerated list.
- [x] 2.3 Update the five `message=` strings at `staticcheck.py:2422-2423, 2447, 2467, 2869, 2887` to name `Trade_CloseAllOwn` as the sanctioned bulk-close route. No change to any detection regex/pattern.

## Phase 3: Fixture + tests

- [x] 3.1 Add a `Trade_CloseAllOwn(g_ctx)` call to `backend/tests/fixtures/mql5/good.mq5`'s `OnTick()`; existing `TestGoodFixturePasses::test_good_fixture_has_no_fail_severity_finding` (`test_flow_staticcheck.py:96`) then proves spec req 5 (zero `TRADE_BYPASS`/`POSITION_BYPASS` findings) with no new test code.
- [x] 3.2 Create `backend/tests/test_flow_kernel_close_all.py` following `test_flow_kernel_arithmetic.py`'s pattern: hand-transcribed pure-Python mirror (fake position book + fake close outcomes) proving snapshot ordering, continue-on-failure, exact confirmed count, clean no-op (0 calls/0 logs), foreign-position exclusion, vanished-ticket skip. Include a docstring stating plainly this mirrors the traversal model and never proves the compiled kernel. Add a source-substring pin test against `TradeManagement.mqh` to catch drift, mirroring `TestMirrorMatchesAuditedSource`.
- [x] 3.3 Run `./.venv/Scripts/python.exe -m pytest -q` (full suite) and `./.venv/Scripts/python.exe -m ruff check` (lint gate only — do NOT run `ruff format`).

## Phase 4: Post-merge operator action (not a code change)

- [ ] 4.1 After merge, run a one-time operator call to `StrategyDesignRepository.finalize_failed(design_id="rtb-sma-cross-h1-001", failure_stage="kernel_version_bump_discard", ...)` (`backend/src/rtb/storage/strategy_designs.py:178`) against the live database, then re-register the design fresh. No delete/DISCARDED path exists; this is a DB state transition, not a source edit. **PENDING — post-merge operator action, deliberately not executed or scripted by this apply batch.**
