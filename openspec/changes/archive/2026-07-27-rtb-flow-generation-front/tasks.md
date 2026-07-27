# Tasks: RTB-Flow generation front — Slice 1 (contract + audited kernel)

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~1100-1300 (4 Python modules + 5 `.mqh` + 3 test files) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR 1 (`rtb.flow` contract) -> PR 2 (audited kernel + full verification) |
| Delivery strategy | auto-chain |
| Chain strategy | feature-branch-chain |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: feature-branch-chain
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | `rtb.flow` typed contract (errors, models, validator, `__init__`) + its tests | PR 1 (base: `feat/rtb-flow-generation-front`) | `./.venv/Scripts/python.exe -m pytest backend/tests/test_flow_models.py backend/tests/test_flow_validator.py -q` | N/A — pure pydantic/Python, no process/compile boundary in Slice 1 | Delete `backend/src/rtb/flow/` + the two test files; no other package touched |
| 2 | Audited MQL5 kernel + layout test + full-suite verification | PR 2 (base: PR 1 branch) | `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` and `ruff check` | N/A — kernel `.mqh` files are static checked-in text; MetaEditor compile boundary is Slice 2 | Delete `backend/mql5/kernel/*.mqh` + `test_flow_kernel_layout.py`; independent of PR 1's contract |

## Phase 1: `rtb.flow` package (foundation)

- [x] 1.1 Create `backend/src/rtb/flow/errors.py`: `FlowError(Exception)` -> `DesignValidationError` -> `ContradictionError`, `ParameterBoundsError`, `ParameterPolicyError`, `CapabilityPolicyError`. No deps.
- [x] 1.2 Create `backend/src/rtb/flow/models.py`: enums (`Direction`, `ParameterType`, `PositionSizingMode`, `EvaluationTiming`, `CapabilityTier`) + `PositionSizing`, `ExecutionSettings`, `StrategyRequest`, `ParameterDefinition`, `CapabilityDefinition`, `AcceptanceExample`, `TraceabilityEntry`, `StrategyDesign` per design.md "Models" section (`extra="forbid"`, `frozen=True`, `allow_inf_nan=False`, cross-field sizing-mode + int-integrality validators). Depends on: none.
- [x] 1.3 Create `backend/src/rtb/flow/validator.py`: `validate_strategy_design(design) -> None`, pure/deterministic, first-violation-wins order — contradiction re-check, bounds, redundancy/reserved-name/unoptimizable-range checks, caps (`MAX_PARAMETERS=16`, `MAX_OPTIMIZABLE_PARAMETERS=8`, `MAX_TOTAL_GRID_COMBINATIONS=10_000` via `fractions.Fraction`), sensitive-capability rejection. Depends on: 1.1 (errors), 1.2 (models).
- [x] 1.4 Create `backend/src/rtb/flow/__init__.py`: re-export `StrategyRequest`, `StrategyDesign`, `validate_strategy_design`, and the error hierarchy. Depends on: 1.1, 1.2, 1.3.

## Phase 2: Audited MQL5 kernel (`backend/mql5/kernel/`)

- [x] 2.1 Create `StrategyContext.mqh`: `RTB_KERNEL_VERSION "1.0.0"`, `SStrategyContext`, `Context_Init` (fail-closed), `Context_IsNewBar`. Depends on: none.
- [x] 2.2 Create `PositionOwnership.mqh`: `Ownership_IsOwn`, `Ownership_CountOwn` (magic + symbol match). Depends on: 2.1.
- [x] 2.3 Create `RiskSizing.mqh`: `Risk_LotForCashRisk` — cash-to-volume, step-normalized, broker+design clamped, `0.0` fail-closed. Depends on: 2.1.
- [x] 2.4 Create `TradeManagement.mqh`: `Trade_OpenLong`, `Trade_OpenShort`, `Trade_CloseOwn` — sole `CTrade` touch points, magic forced from `ctx`, refuse at `Ownership_CountOwn >= ctx.max_positions`. Depends on: 2.1, 2.2.
- [x] 2.5 Create `SignalLogger.mqh`: `Signal_Log` — no-op unless `ctx.diagnostic`, emits `RTB|<version>|<event>|<payload>`. Depends on: 2.1.

## Phase 3: Tests

- [x] 3.1 Create `backend/tests/test_flow_models.py`: valid round-trips, `extra="forbid"` rejection, inf/NaN rejection, int-param integrality, sizing-mode contradiction at model layer, frozen-instance check. Depends on: 1.2.
- [x] 3.2 Create `backend/tests/test_flow_validator.py`: each rule raises its exact typed error in first-violation-wins order; boundary cases (`default==min/max`, cap and cap+1); `Fraction` grid-count vs float-drift case (min=0, max=0.3, step=0.1 -> 4 values). Depends on: 1.3.
- [x] 3.3 Create `backend/tests/test_flow_kernel_layout.py`: all five `.mqh` files exist under `backend/mql5/kernel/`; no `.mq5`/`.mqh` anywhere under `backend/src/rtb/`; each kernel file contains `RTB_KERNEL_VERSION`. Depends on: 2.1-2.5.

## Phase 4: Verification

- [x] 4.1 Run `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` — full suite green, zero regressions. (2273 passed, 5 deselected)
- [x] 4.2 Run `ruff check` — clean under `target-version = "py314"`. (All checks passed!)
- [x] 4.3 Confirm existing `test_permissions.py` whole-tree source-scan passes unedited and now also covers `rtb.flow` (trade-symbol-free).
- [x] 4.4 Confirm migrations 001-014 golden-hash tests stay green and byte-identical (no migration file touched).
- [x] 4.5 Confirm no file under `rtb/campaign/`, `rtb/storage/`, `rtb/permissions/`, or `rtb/mcp/` was modified.
