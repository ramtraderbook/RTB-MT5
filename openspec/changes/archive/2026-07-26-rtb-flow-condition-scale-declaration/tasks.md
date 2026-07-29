# Tasks: Condition Scale Declaration for Explicit Tolerance Ceilings

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | Slice A ~140, Slice B ~305, total ~445 |
| 400-line budget risk | High (combined) / Low (per slice) |
| Chained PRs recommended | Yes |
| Suggested split | PR 1 (Slice A: schema) → PR 2 (Slice B: enforcement) |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

Rationale for stacked-to-main: Slice A is behavior-inert and independently safe to merge (design Decision 3); Slice B is additive enforcement that requires Slice A already on `main`. Each slice lands and is verified on its own before the next starts.

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Slice A: `ConditionScale` enum, `condition_scales` field, shape checks, `schema_version: Literal[1,2]` | PR 1 | `./.venv/Scripts/python.exe -m pytest backend/tests/test_flow_models.py -q` | N/A — pure schema, no runtime behavior change | Revert `models.py` field/enum/Literal + test additions, ONLY IF `SELECT COUNT(*) FROM strategy_designs WHERE design_json LIKE '%condition_scales%'` returns 0 |
| 2 | Slice B: scale-keyed ceilings in `semantics.py`/`validator.py`, registration gate, evaluator clamp, re-pinned tests | PR 2 | `./.venv/Scripts/python.exe -m pytest backend/tests/test_flow_semantics.py backend/tests/test_flow_validator.py -q` | N/A — deterministic unit-level evaluator/validator logic, no live MT5/terminal dependency | Revert `semantics.py`/`validator.py` ceiling logic only; scales become inert, old 2% ceiling returns, no stored design becomes unconstructible |

## Phase 1: Slice A — Schema (PR 1)

- [x] 1.1 `backend/src/rtb/flow/models.py`: add `ConditionScale` StrEnum (`PRICE`, `INDICATOR`, `ZERO_CENTERED`).
- [x] 1.2 `models.py`: add optional `AcceptanceExample.condition_scales: dict[str, ConditionScale] | None`; validator enforces non-empty when present and keys ⊆ `conditions`.
- [x] 1.3 `models.py`: widen `StrategyDesign.schema_version` to `Literal[1, 2]`.
- [x] 1.4 `backend/tests/test_flow_models.py`: add cases — subset-key declaration accepted; unknown-key declaration rejected; absent field triggers no rule; legacy JSON (no `condition_scales`) still constructs via `model_validate_json`.
- [x] 1.5 `test_flow_models.py`: re-pin existing cases at lines 125, 788, 806 for the `Literal[1,2]` widening. DEVIATION: those specific line numbers (docstring prose inside `TestGrandfatheredDesignsSurviveReadBack`/`TestAcceptanceExampleConditionToleranceCeiling`) contain no `schema_version`-related assertion in the current file — `schema_version` appears exactly once pre-change (`_valid_design`'s `schema_version=1` helper default), which stays valid unchanged under the `Literal[1, 2]` widening (purely permissive, no re-pin needed there). Intent satisfied instead with a new `TestSchemaVersionWidening` class: `schema_version=1` still accepted, `schema_version=2` newly accepted, `schema_version=3` still rejected.
- [x] 1.6 Document rollback gate (comment near the `condition_scales` field, or PR description): Slice A MUST NOT be reverted once any row satisfies `SELECT COUNT(*) FROM strategy_designs WHERE design_json LIKE '%condition_scales%'` > 0.
- [x] 1.7 Verify Slice A: `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` (full suite) and `ruff check backend/src/rtb/flow/models.py backend/tests/test_flow_models.py`. Confirm no other module reads `condition_scales` yet (behavior-inert). CONFIRMED: `rg condition_scales backend/` matches only `backend/src/rtb/flow/models.py` and `backend/tests/test_flow_models.py` — `semantics.py`, `validator.py`, `minting.py`, `verification.py` untouched.

## Phase 2: Slice B — Enforcement (PR 2, depends on Slice A merged)

- [x] 2.1 `backend/src/rtb/flow/semantics.py`: add `_PRICE_SCALE_MAX_RELATIVE_TOLERANCE = 0.002`, `_INDICATOR_SCALE_CEILING = 1.0`; retire the 0.02 explicit-branch constant.
- [x] 2.2 `semantics.py`: add `_explicit_condition_tolerance_ceiling(expected, *, scale)` per design Decision 2 (indicator flat 1.0, zero_centered flat 0.1, price 0.2% relative no outer clamp, undeclared strict-price fail-closed with existing outer clamp + near-zero fallback).
- [x] 2.3 `semantics.py`: thread `example.condition_scales` through `_matching_bars` → `_bar_matches` → `_condition_matches(..., scale=...)` (explicit branch only; default branch and `_LOT_RELATIVE_TOLERANCE` untouched).
- [x] 2.4 `backend/src/rtb/flow/validator.py`: mirror the same constants and `_explicit_condition_tolerance_ceiling` verbatim; import `ConditionScale` from `models.py` (no cross-import with `semantics.py`).
- [x] 2.5 `validator.py`: update the tolerance-ceiling check to require `condition_scales` for any key exceeding the strict price ceiling for its kind; undeclared → strict price ceiling; error names ceiling + remedy.
- [x] 2.6 `validator.py` `validate_strategy_design_for_registration()`: require `schema_version == 2` when any example declares `condition_scales` (admission-only; confirmed it never re-fires on read-back — only `minting.py:73-90`'s structural `validate_strategy_design()` runs there, unchanged).
- [x] 2.7 `backend/tests/test_flow_validator.py`: R2-S2 regression — undeclared `condition_tolerances={"close": 0.02}` @ `close=1.085` rejected at first registration.
- [x] 2.8 `test_flow_validator.py`: declared `price` scale, same inputs, still rejected (0.02 > ~0.00217).
- [x] 2.9 `test_flow_validator.py`: declared `indicator` scale, `rsi_14=70.0`, tolerance 0.9 → accepted.
- [x] 2.10 `test_flow_validator.py`: `schema_version==2` required when scales present; v2 without scales legal.
- [x] 2.11 `test_flow_validator.py`: re-pin existing 2%-ceiling cases at lines 647, 664, 684, 708, 730 to scale-keyed ceilings.
- [x] 2.12 `backend/tests/test_flow_semantics.py`: R2-S2 regression — undeclared `{"close": 0.02}`, example `close=1.085`, bar `close=1.095` → condition not verified AND verdict is not `VERIFIED`.
- [x] 2.13 `test_flow_semantics.py`: declared `price` scale, same inputs, still not verified.
- [x] 2.14 `test_flow_semantics.py`: declared `indicator` scale, expected `rsi_14=70.0` tolerance 0.9, bar `rsi_14=70.8` → verified.
- [x] 2.15 `test_flow_semantics.py`: re-pin existing 2%-ceiling cases at lines 620, 818, 845 to scale-keyed ceilings.
- [x] 2.16 `test_flow_semantics.py:886`: extend drift guard — keep constant equality, add functional sweep asserting `validator._explicit_condition_tolerance_ceiling(e, scale=s) == semantics._explicit_condition_tolerance_ceiling(e, scale=s)` for `s in (None, PRICE, INDICATOR, ZERO_CENTERED)` × `e in (0.0, 1e-4, 0.5, 1.085, 27.0, 70.0, 150.25, 2000.0, 60000.0)`.
- [x] 2.17 Add no-new-REFUTED monotonicity test covering `verification.py:787,917` re-verification callers: a design `VERIFIED` under the old undeclared ceiling, re-evaluated post-change, transitions only to `NOT_OBSERVED`/`INCONCLUSIVE`, never `REFUTED`.
- [x] 2.18 Verify Slice B: `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` (full suite) and `ruff check backend/src/rtb/flow/semantics.py backend/src/rtb/flow/validator.py backend/tests/test_flow_semantics.py backend/tests/test_flow_validator.py`.
- [x] 2.19 `backend/tests/test_flow_models.py`: re-pin the stale `0.02`/`0.0217` ceiling prose at (pre-Slice-A) lines 125, 788, 806 to the scale-keyed ceilings. **Gap found during Slice A verification**: task 1.5 cited these lines as `schema_version` re-pins, but `schema_version` occurred exactly once in that file (the `_valid_design` helper) — those three lines are 2%-ceiling docstrings, i.e. Slice B material. No other Slice B task covered them (2.11 targets `test_flow_validator.py`, 2.15 targets `test_flow_semantics.py`), so without this task they would silently survive as documentation asserting a ceiling the code no longer has — the exact failure mode R2-S2 itself was.
