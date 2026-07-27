# Tasks — Slice 2: Open MQL5 generation + repair loop

Branch: `feat/rtb-flow-slice2-generation`. Source: `design-slice2.md` (authoritative), `proposal.md`.

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~800-1000 (design: "exceeds 800 lines") |
| 400-line budget risk | High |
| Chained PRs recommended | No — single branch/PR, two commit-bounded units per user directive |
| Suggested split | Commit 2a, then commit 2b (same branch, same PR) |
| Delivery strategy | size-exception (explicit, pre-decided) |
| Chain strategy | size-exception |

Decision needed before apply: No
Chained PRs recommended: No
Chain strategy: size-exception
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 2a | Pure static validator + fixtures, no dependency on 2b | Commit 1 (same PR) | `pytest backend/tests/test_flow_staticcheck.py -q` | N/A — pure text analysis, no external process | Revert `staticcheck.py`, fixtures, `errors.py` `GenerationError` branch, test file — no 2b code depends on this revert boundary |
| 2b | Scaffolding + bounded loop + real adapters (depends on 2a's `StaticCheckReport`) | Commit 2 (same PR) | `pytest backend/tests/test_flow_generation.py -q` | `test_flow_generation_live.py` (`@real_terminal`, skip-guarded, unexecuted) | Revert `deps.py`, `generation.py`, `adapters.py`, `__init__.py` re-exports, both test files — 2a stays intact and independently green |

## Phase 1: Foundation — errors + fixtures (Unit 2a)

- [x] 1.1 Extend `backend/src/rtb/flow/errors.py`: add `GenerationError(FlowError)` branch with `GenerationConfigError`, `ProjectLayoutError`, `KernelIntegrityError`; update `__all__`.
- [x] 1.2 Create `backend/tests/fixtures/mql5/good.mq5` — passes all 12 static-check rows (design table).
- [x] 1.3 Create `bad_kernel_include_missing.mq5` → `KERNEL_INCLUDE_MISSING`.
- [x] 1.4 Create `bad_input_contract.mq5` → `RESERVED_INPUT_MISSING`, `INPUT_MISSING`, `INPUT_TYPE_MISMATCH` (grouped row).
- [x] 1.5 Create `bad_input_extra.mq5` → `INPUT_EXTRA`.
- [x] 1.6 Create `bad_trade_bypass.mq5` → `TRADE_BYPASS` (real `trade.Buy(`/`OrderSend` literals — file lives outside `backend/src/rtb`, safe).
- [x] 1.7 Create `bad_position_bypass.mq5` → `POSITION_BYPASS`.
- [x] 1.8 Create `bad_newbar_gate.mq5` → `NEWBAR_GATE_MISSING`.
- [x] 1.9 Create `bad_handle_leak.mq5` → `HANDLE_NOT_RELEASED` + `HANDLE_RELEASE_UNMATCHED`.
- [x] 1.10 Create `bad_copybuffer_secret.mq5` → `COPYBUFFER_UNCHECKED` + `SECRET_LITERAL`.
- [x] 1.11 Create `bad_blocked_param.mq5` → `BLOCKED_CAPABILITY` + `PARAM_UNREFERENCED`.

## Phase 2: Static validator implementation (Unit 2a)

- [x] 2.1 Create `backend/src/rtb/flow/staticcheck.py`: `StaticCheckCode` (StrEnum, all 12 codes), `StaticFinding` (frozen dataclass: code, severity, message, line), `StaticCheckReport` (frozen: findings tuple, `passed` property).
- [x] 2.2 Implement comment/string stripping pass run before all checks.
- [x] 2.3 Implement allowlist-inversion `TRADE_BYPASS` rule (positive: every trade call resolves to `Trade_OpenLong`/`Trade_OpenShort`/`Trade_CloseOwn`/`Trade_ResultIsSuccess`).
- [x] 2.4 Implement fragment-assembled deny patterns at import time (e.g. `_B_UY = "B" + "uy"`) for CTrade methods/native trade calls — never a literal forbidden token in source; verify no `getattr`/`__import__` use.
- [x] 2.5 Implement remaining 11 checks per design table: `KERNEL_INCLUDE_MISSING`, input-contract trio, `INPUT_EXTRA`, `POSITION_BYPASS`, `NEWBAR_GATE_MISSING`, `HANDLE_NOT_RELEASED`/`HANDLE_RELEASE_UNMATCHED`, `COPYBUFFER_UNCHECKED`, `SECRET_LITERAL`, `BLOCKED_CAPABILITY`, `PARAM_UNREFERENCED`.
- [x] 2.6 Implement `run_static_checks(source, design) -> StaticCheckReport` with deterministic finding order (source order, then code).

## Phase 3: Static validator tests (Unit 2a)

- [x] 3.1 RED/GREEN: `test_flow_staticcheck.py` — good fixture produces `passed=True`, zero fail-severity findings.
- [x] 3.2 Fixture-driven test: each bad fixture (1.3-1.11) fires exactly its expected `StaticCheckCode`(s), asserted per file.
- [x] 3.3 Self-scan regression test: read `staticcheck.py`'s own source, assert none of `test_permissions.py`'s forbidden call/attribute shapes match.
- [x] 3.4 Assembled-pattern test: assert the fragment-built deny regexes DO match the bad trade/handle fixtures (proves assembly non-vacuous).
- [x] 3.5 Run `pytest backend/tests/test_flow_staticcheck.py -q` green before starting Unit 2b.

## Phase 4: Deps + generation core (Unit 2b, depends on 2a)

- [x] 4.1 Create `backend/src/rtb/flow/deps.py`: `GenerateMq5Fn`/`CompileProjectFn`/`SmokeBacktestFn` type aliases, `GenerationDeps` (frozen, no defaults), `GenerationLimits` (frozen, all required, `__post_init__` fail-closed: real int not bool, NaN-proof, non-negative per field).
- [x] 4.2 RED test: `GenerationLimits` rejects bool-typed field, negative field, and NaN-shaped input (mirrors `RetryPolicy`/`SmokeConfig` discipline).
- [x] 4.3 RED test (threat matrix — generated-file classification): workspace root must resolve under `backend/var/`; assert scaffold refuses/does not escape it.
- [x] 4.4 Create `backend/src/rtb/flow/generation.py`: `GenerationStage` StrEnum, `StageFeedback`, `GenerationOutcomeKind`, `GenerationResult` (per design interfaces).
- [x] 4.5 Implement `scaffold_project(design, candidate_id, *, workspace_root, kernel_root) -> Path`: writes `Experts/<id>.mq5` placeholder tree, copies+hash-pins `Include/RTB/*.mqh`, writes `params.json`/`strategy_design.json`/`manifest.json` — no wall clock, byte-identical for same inputs.
- [x] 4.6 Implement kernel hash re-verification (scaffold + each loop iteration); raise `KernelIntegrityError` on drift.
- [x] 4.7 Implement `run_generation_loop(design, candidate_id, deps, limits, *, workspace_root, kernel_root) -> GenerationResult` per the state machine: structural → compile → static → smoke, with per-stage repair caps, `CompileLaunchError` re-raised unchanged (no budget consumed), exhaustion → `GENERATION_FAILED` with `failed_stage`.

## Phase 5: Adapters + exports (Unit 2b)

- [x] 5.1 RED test (threat matrix — file staging): fake out-of-tree staging root is refused fail-closed before touching `compile_ea`.
- [x] 5.2 Create `backend/src/rtb/flow/adapters.py`: `make_real_compile_fn(approved, staging_root) -> CompileProjectFn` — staging-root-under-`approved.path`-parent guard, delegates to `rtb.tester.compile.compile_ea` unchanged, copies `.ex5` back.
- [x] 5.3 Implement `make_real_smoke_fn(...)` wrapping `run_backtest` + `parse_report`, requiring explicit `from_date`/`to_date`/`min_trades` (no silent smoke window).
- [x] 5.4 Modify `backend/src/rtb/flow/__init__.py`: re-export new public names from `deps.py`, `generation.py`, `staticcheck.py`, `adapters.py`.

## Phase 6: Generation + live tests (Unit 2b)

- [x] 6.1 Create `backend/tests/test_flow_generation.py`: byte-identical re-scaffold for same design+candidate id.
- [x] 6.2 Test: loop success path with fake `generate_mq5_fn`/`compile_fn`/`smoke_fn` → `GENERATED`, correct `ex5_path`, attempts/repairs counters.
- [x] 6.3 Test: each of `max_compile_repairs`/`max_static_repairs`/`max_smoke_repairs`/`max_code_attempts` exhausts to `GENERATION_FAILED` with correct `failed_stage`.
- [x] 6.4 Test: feedback threading — fake codegen records `StageFeedback` tuples it received across repair attempts.
- [x] 6.5 Test: `CompileLaunchError` propagates unchanged, never counted as a repair, never `GENERATION_FAILED`.
- [x] 6.6 Test: kernel-hash drift (mutate a copied `.mqh`) raises `KernelIntegrityError`.
- [x] 6.7 Create `backend/tests/test_flow_generation_live.py`: ONE `@pytest.mark.real_terminal` test constructing `make_real_compile_fn`/`make_real_smoke_fn` against a scaffolded minimal design; mirror `test_tester_e2e.py`'s marker + runtime `pytest.skip()` guards (registry present, research terminal installed, env opt-in). Must remain skipped/unexecuted in this change.

## Phase 7: Verification (both units)

- [x] 7.1 Run `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` — full suite green, zero regressions.
- [x] 7.2 Confirm migrations 001-014 golden-hash tests unaffected (no migration files touched).
- [x] 7.3 Confirm whole-tree source-scan (`test_permissions.py`) stays green over `rtb/flow` (new modules included, no forbidden literals).
- [x] 7.4 Run `ruff check` clean over all new/modified files.
- [x] 7.5 Confirm `test_flow_generation_live.py` is collected and reports `skipped` in default run (no env opt-in).
- [x] 7.6 Confirm `.gitignore` line 51 (`backend/var/`) covers `backend/var/generation/` with no edit needed; test from 4.3 pins this.
