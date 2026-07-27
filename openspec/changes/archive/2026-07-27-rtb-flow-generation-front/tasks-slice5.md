# Tasks: RTB-Flow generation front — Slice 5 (generation memory / anti-repetition)

**Resolved open question (§3.3 design-slice5.md):** fingerprint OMITS direction
(Option A). `StrategyDesign` has no structured direction field — `behavior`/
`signals` are prose-only, so no model change. Fingerprint = symbol + timeframe
+ evaluate_on + sizing mode + sorted capability names + sorted (param name,
type). Advisory only — never blocks. Branch `feat/rtb-flow-slice5-generation-memory`.

## Review Workload Forecast

| Field | Value |
|---|---|
| Estimated changed lines | ~750-950 (incl. golden-heavy migration test) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR 1 (5a) -> PR 2 (5b) |
| Delivery strategy | ask-on-risk |
| Chain strategy | stacked-to-main |

Decision needed before apply: Yes
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | PR | Focused test command | Runtime harness | Rollback boundary |
|---|---|---|---|---|---|
| 1 (5a) | fingerprint + migration 016 + repository, no MCP surface | PR 1 | `pytest backend/tests/test_flow_fingerprint.py backend/tests/test_storage_schema_migration_016.py backend/tests/test_storage_strategy_designs.py -q` | N/A — pure/DB unit tests, no live terminal needed | Revert `fingerprint.py`, schema.py migration 016 entry, and strategy_designs.py changes independently of PR 2 |
| 2 (5b) | authoring wiring + MCP tool, depends on PR 1 | PR 2 | `pytest backend/tests/test_flow_authoring.py backend/tests/test_mcp_authoring.py backend/tests/test_mcp_server.py -q` | N/A — MCP handler unit tests, no live MT5 terminal | Revert authoring.py/mcp/authoring.py hunks; PR 1 stays intact and functional |

## DEVIATION (discovered during apply, fully resolved)

Migration **016 already existed on `main`** by the time this slice was
applied (`_MIGRATION_016_MINTING_INTEGRITY_HARDENING`, a Judgment Day
schema/minting-audit hardening migration, commits `e4e93117`/`13b77568`,
unrelated to this slice) — the design/tasks doc was written when 015 was
still HEAD and assumed the fingerprint column would land as migration
016. It did not. **The fingerprint column + index landed as migration
017 instead** (`_MIGRATION_017_STRATEGY_DESIGNS_FINGERPRINT`,
`test_storage_schema_migration_017.py`), with the exact same DDL shape
design-slice5.md §4 specifies (`ALTER TABLE ... ADD COLUMN fingerprint
TEXT` + partial `CREATE INDEX ... WHERE fingerprint IS NOT NULL`, no
trigger). Every task below that says "016" was executed against 017
instead; the task text is left as originally written for audit-trail
fidelity, with the actual filenames/version numbers noted per item.
Migrations 001-016 stayed BYTE-IDENTICAL (verified via golden hashes);
`user_version` reaches **17**, not 16.

## Phase 1: Fingerprint primitive (PR 1)

- [x] 1.1 Create `backend/src/rtb/flow/fingerprint.py`: `FINGERPRINT_VERSION = 1`, `strategy_fingerprint(design) -> str` per design §3.4 canonical JSON (sort_keys, compact separators) + sha256 hex; imports only `rtb.flow.models` + stdlib.
- [x] 1.2 Export `strategy_fingerprint` in `backend/src/rtb/flow/__init__.py` `__all__`.
- [x] 1.3 Write `backend/tests/test_flow_fingerprint.py`: determinism, order-independence, prose-independence, value/range-independence, discrimination (symbol/timeframe/evaluate_on/mode/capability name/param name-type), empty-collection `[]` cases, `re.fullmatch(r"[0-9a-f]{64}")`, version-tag regression pin.

## Phase 2: Migration 017 (was to be 016; 016 was already taken on `main` -- see deviation note above) (PR 1)

- [x] 2.1 Add `_MIGRATION_017_STRATEGY_DESIGNS_FINGERPRINT` constant to `backend/src/rtb/storage/schema.py`: `ALTER TABLE strategy_designs ADD COLUMN fingerprint TEXT;` + partial `CREATE INDEX idx_strategy_designs_fingerprint ... WHERE fingerprint IS NOT NULL`; append `(17, ...)` to `MIGRATIONS`. No trigger (design §4.2 — inherits `design_json`'s protection).
- [x] 2.2 Write `backend/tests/test_storage_schema_migration_017.py` mirroring `test_storage_schema_migration_015.py`: `_PRIOR_GOLDENS` = the 001-014 hashes copied verbatim from the 015 test + migration 015's own pinned hash + migration 016's own pinned hash (copied from `test_storage_schema_migration_016.py`); `_MIGRATION_017_GOLDEN_SHA256` computed from the actual constant (never hand-typed); assert `current_version==17`, `latest_version()==17`, 17 `MIGRATIONS` entries in order, 001-016 byte-identical, 017 pinned, downgrade-below-17 rejected, apply-on-v16-DB, RAISE-lint green (no `RAISE()` call at all in 017), `fingerprint` column in `PRAGMA table_info`, index present in `sqlite_master`, pre-column/omitted row reads `fingerprint IS NULL`.
- [x] 2.3 Confirm `test_storage_schema_migration_015.py` (SQL text/goldens untouched; one runtime column-set assertion updated to include `fingerprint`, since a fresh connection migrates to the true latest version) and `test_storage_schema_migration_016.py` (SQL text/goldens untouched; three version-exact assertions made forward-compatible past 016, since 016's SQL text itself never anticipated a later migration) still green — see deviation note.

## Phase 3: Repository (PR 1)

- [x] 3.1 In `backend/src/rtb/storage/strategy_designs.py`: append `"fingerprint"` as last element of `_STRATEGY_DESIGN_COLUMNS`; add `fingerprint: str | None` as last field of `StrategyDesignRecord`.
- [x] 3.2 Add `fingerprint: str | None = None` keyword-only param to `draft()`; update INSERT SQL to bind it (5th `?`, not 10th — the SQL has 5 placeholders total, not 10 columns); leave `finalize_generated()`/`finalize_failed()` unchanged (must not name `fingerprint`).
- [x] 3.3 Add `PriorAttemptRecord` frozen dataclass (design_id, generation_outcome, failure_stage, candidate_id, candidate_state, recorded_at) and `prior_attempts_for(fingerprint) -> list[PriorAttemptRecord]` per design §5.3: `None` short-circuits to `[]`; parameterized `LEFT JOIN candidates`; `ORDER BY sd.id`; global (not campaign-scoped). NOTE: the SQL `SELECT` column order was written to match the dataclass field order exactly (design_id, status, failure_stage, candidate_id, state, created_at_utc) — the design doc's own SELECT ordering (`design_id, status, failure_stage, created_at_utc, candidate_id, state`) does NOT match its own dataclass field order and would have silently mis-mapped `recorded_at`/`candidate_id` if copied verbatim; caught by the test suite (a real `AssertionError`, not a false green).
- [x] 3.4 Extend `backend/tests/test_storage_strategy_designs.py`: `draft(fingerprint=...)` round-trips via `get()`; `draft()` without it stores NULL (backward-compat, existing 4a tests stay green unchanged); `prior_attempts_for` matches in id order incl. GENERATED (candidate_id/state via JOIN), DRAFTED/GENERATION_FAILED (`candidate_id=None`, `failure_stage` set); `prior_attempts_for(None)==[]`; stored-NULL row never matches; cross-campaign match visibility.

## Phase 4: Authoring wiring + MCP (PR 2, depends on PR 1)

- [x] 4.1 In `backend/src/rtb/flow/authoring.py`: in `register_strategy_design`, right after `validate_strategy_design`, compute `fingerprint = strategy_fingerprint(strategy_design)`; call `prior_attempts_for(fingerprint)` **before** `draft()` (self-exclusion by ordering); pass `fingerprint=` to `draft()`; add `"prior_attempts"` key to the return dict.
- [x] 4.2 Add shared `_prior_attempt_payload(record) -> dict` formatter.
- [x] 4.3 Add pure `check_prior_attempts(workspace, *, design)`: `StrategyDesign.model_validate` (shape-only, no policy validation) -> fingerprint -> `prior_attempts_for` -> `{"fingerprint", "prior_attempts"}`; never registers/writes; never raises on a match.
- [x] 4.4 In `backend/src/rtb/mcp/authoring.py`: add `_make_check_handler` + `_CHECK_TOOL` (name `check_prior_attempts`, `AUTHOR_STRATEGY` capability, NO new `Capability` member) mirroring the 4 existing tools' error mapping (`KeyError`, `FlowError`/`ValidationError`, `(OSError, UnicodeError, ValueError, TypeError, AttributeError)`, `_map_database_error`); `build_authoring_tool_definitions` returns a 5-tuple.
- [x] 4.5 Update exact-equality assertions in `backend/tests/test_flow_authoring.py` for the new `prior_attempts` key; add cases: `[]` on first registration, populated on repeat-fingerprint registration, own row excluded, registration succeeds regardless of matches; `check_prior_attempts` returns `{fingerprint, prior_attempts}`, never raises, works on shape-valid-but-policy-invalid design.
- [x] 4.6 Update `backend/tests/test_mcp_authoring.py` for the 5-tuple, `check_prior_attempts` presence, handler error-mapping cases, `del connection` honored.
- [x] 4.7 Update `backend/tests/test_mcp_server.py` known-tool-names list for `check_prior_attempts`. ALSO updated `backend/tests/test_mcp_verification.py`'s own `_FULL_RESEARCH_TOOL_NAMES` set (not enumerated in the original task list, but it independently hardcodes the same full tool-name set and broke without the same fix).

## Phase 5: Verification (both PRs)

- [x] 5.1 `./.venv/Scripts/python.exe -m pytest -q` full green, incl. `test_mcp_*`. **2830 passed, 8 deselected** (mt5live/real_terminal, excluded by default).
- [x] 5.2 Confirm migrations 001-016 golden-intact and 017 pinned; `user_version` reaches 17 (not 16 -- see deviation note).
- [x] 5.3 `ruff` clean (py314 target) -- `All checks passed!`.
- [x] 5.4 Structural source-scan green (no trade-mutation symbols under `backend/src/rtb`); no-generic-dispatch scan green (tool only via `build_authoring_tool_definitions`); confirm `Capability` enum + `permissions.factory` unchanged (no trade capability added).
