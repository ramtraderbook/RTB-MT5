# Tasks — Slice 3: Semantic verification + traceability

Branch: `feat/rtb-flow-slice3-semantic`. Source: `design-slice3.md` (authoritative), `proposal.md`.

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~800+ (design: "exceeds ~800 lines") — parser + evaluator + traceability + model/loop wiring + fixture-driven suites |
| 400-line budget risk | High |
| Chained PRs recommended | No — single branch/PR, two commit-bounded units per user directive |
| Suggested split | Commit 3a, then commit 3b (same branch, same PR) |
| Delivery strategy | size-exception (explicit, pre-decided, mirrors Slice 2) |
| Chain strategy | size-exception |

Decision needed before apply: No
Chained PRs recommended: No
Chain strategy: size-exception
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 3a | Pure diagnostic parser + semantic evaluator + traceability + additive model extension, no loop change | Commit 1 (same PR) | `pytest backend/tests/test_flow_diagnostics.py backend/tests/test_flow_semantics.py backend/tests/test_flow_traceability.py backend/tests/test_flow_models.py -q` | N/A — pure text parsing/evaluation, no external process | Revert `diagnostics.py`, `semantics.py`, `traceability.py`, `errors.py`'s `DiagnosticParseError` branch, the `models.py` additive extension, fixtures, and the four test files — no 3b code depends on this revert boundary |
| 3b | SEMANTIC stage loop wiring + real adapter seam (depends on 3a's parser/evaluator/traceability types) | Commit 2 (same PR) | `pytest backend/tests/test_flow_generation.py backend/tests/test_flow_generation_live.py -q` | `test_flow_generation_live.py` (`@real_terminal`, skip-guarded, unexecuted) | Revert `deps.py`, `generation.py`, `adapters.py`'s `make_real_diagnostic_fn`, `__init__.py` re-exports, both generation test files — 3a stays intact and independently green |

## Phase 1: Foundation — errors + model extension (Unit 3a)

- [x] 1.1 Extend `backend/src/rtb/flow/errors.py`: add `DiagnosticParseError(FlowError)`; update `__all__`.
- [x] 1.2 Modify `backend/src/rtb/flow/models.py`: extend `AcceptanceExample` with optional `conditions: Mapping[str, float] | None`, `expected_long_signal: bool | None`, `expected_short_signal: bool | None`; add `@field_validator("conditions")` rejecting an empty (but non-`None`) dict; add `@model_validator(mode="after") _check_structured_consistency` enforcing `conditions is not None <=> (expected_long_signal is not None or expected_short_signal is not None)`; add `is_structured` property.
- [x] 1.3 Modify `backend/src/rtb/flow/models.py`: extend `TraceabilityEntry` with optional `static_check_codes: tuple[str, ...] | None`, `semantic_verdict: str | None`, `verification_record_ids: tuple[int, ...] | None`. No behavior change to the required `requirement`/`code_ref`/`evidence` fields.
- [x] 1.4 RED/GREEN regression pin: extend `backend/tests/test_flow_models.py` — every EXISTING Slice 1 prose-only `AcceptanceExample(example_id=..., given=..., expect=...)` and schema-only `TraceabilityEntry(...)` construction from the current test file is asserted UNCHANGED (still round-trips, `is_structured is False`); add new cases for the additive fields (round-trip with all three set; `_check_structured_consistency` rejects `conditions` set with no expectation; rejects an expectation set with `conditions=None`; rejects empty-dict `conditions`).

## Phase 2: Diagnostic-log parser (Unit 3a)

- [x] 2.1 Create `backend/tests/fixtures/diagnostics/good.log` — canned raw text with an MT5-style timestamp/thread prefix before valid `RTB|<version>|SIGNAL_EVAL|...` lines, plus interleaved ordinary Journal noise lines (no `RTB|` substring) that must be silently skipped.
- [x] 2.2 Create `bad_version_mismatch.log` — well-formed `RTB|` lines whose version disagrees with `expected_kernel_version`.
- [x] 2.3 Create `bad_malformed.log` — a line containing `RTB|` that does not match the 4-field `RTB\|([^|]*)\|([^|]*)\|(.*)` shape (simulates a wrapped/truncated `Print()` line).
- [x] 2.4 Create `bad_payload_dup_key.log` and `bad_payload_missing_eq.log` — payload grammar violations (repeated key within one payload; a `;`-segment with no `=`).
- [x] 2.5 Create `bad_signal_eval_nonnumeric_extra.log` — a `SIGNAL_EVAL` payload with a non-numeric value on a non-reserved key.
- [x] 2.6 Create `bad_signal_eval_missing_reserved.log` — a `SIGNAL_EVAL` payload missing one of the six reserved keys (`bar_time`/`shift`/`signal`/`own_count`/`max_positions`/`lot`).
- [x] 2.7 Create `lookahead_violation.log`, `ownership_violation.log`, `risk_violation.log` — `SIGNAL_EVAL` sequences each isolating exactly one of the three structural-check violations (shift < 1 on closed-bar design; own_count > max_positions or max_positions mismatch; lot outside declared risk bounds), each internally consistent so only the targeted check fires.
- [x] 2.8 Create `backend/src/rtb/flow/diagnostics.py`: `SignalDecision` (StrEnum: `NONE`/`LONG`/`SHORT`), `DiagnosticRecord` (frozen dataclass: `sequence`, `event`, `fields`), `SignalEvalRecord` (frozen dataclass: `sequence`, `bar_time`, `shift`, `signal`, `own_count`, `max_positions`, `lot`, `conditions`).
- [x] 2.9 Implement `parse_diagnostic_log(text, *, expected_kernel_version) -> tuple[DiagnosticRecord, ...]`: substring `"RTB|"` line recognition (not `^`-anchored); non-matching lines silently skipped; matching-but-malformed-shape lines raise `DiagnosticParseError`; version mismatch raises `DiagnosticParseError`; payload grammar (`key=value` split on first `=`, `;`-separated, duplicate key or missing `=` raises); 1-based `sequence` numbering stable across RTB-marked lines only.
- [x] 2.10 Implement `extract_signal_evals(records) -> tuple[SignalEvalRecord, ...]`: filters to `event == "SIGNAL_EVAL"`, preserves original `sequence`; reserved-key extraction/type coercion (`shift`/`own_count`/`max_positions` as int, `lot` as float, `signal` as `SignalDecision`); missing/malformed reserved key raises `DiagnosticParseError`; every other key parsed as `float`, non-numeric raises `DiagnosticParseError`; non-`SIGNAL_EVAL` events silently skipped.
- [x] 2.11 Create `backend/tests/test_flow_diagnostics.py`: RTB-marker recognition tolerant of MT5-style prefix (fixture 2.1); non-RTB lines ignored; malformed-shape line raises (2.3); version mismatch raises (2.2); payload grammar dup-key/missing-`=` raise (2.4); `SIGNAL_EVAL` reserved-key extraction correctness + non-numeric extra key raises (2.5) + missing reserved key raises (2.6); `sequence` numbering stable and 1-based across a mixed log; non-`SIGNAL_EVAL` events pass through `parse_diagnostic_log` but are excluded by `extract_signal_evals`.

## Phase 3: Semantic evaluator (Unit 3a)

- [x] 3.1 Create `backend/src/rtb/flow/semantics.py`: `ExampleVerdict` (StrEnum: `VERIFIED`/`REFUTED`/`NOT_OBSERVED`/`UNCHECKED`), `SemanticOutcome` (StrEnum: `VERIFIED`/`REFUTED`/`INCONCLUSIVE`/`NOT_APPLICABLE`), `SemanticEvaluation` (frozen dataclass: `outcome`, `example_verdicts: Mapping[str, ExampleVerdict]`, `structural_violations: tuple[str, ...]`, `records_observed: int`).
- [x] 3.2 Module constants `_CONDITION_ABSOLUTE_TOLERANCE = 1e-6`, `_CONDITION_RELATIVE_TOLERANCE = 0.01`; implement the condition-match predicate (`abs(actual - expected) <= max(abs_tol, rel_tol * abs(expected))`, missing key on a bar counts as no-match via `dict.get` sentinel, never a crash).
- [x] 3.3 Implement per-example evaluation: `UNCHECKED` when `not example.is_structured`; else `NOT_OBSERVED` when zero bars match every declared `conditions` key; else `REFUTED` when any matching bar contradicts `expected_long_signal`/`expected_short_signal`; else `VERIFIED`. Iterate `design.acceptance_examples` in declared order (deterministic dict).
- [x] 3.4 Implement the three structural checks over every `SignalEvalRecord` (independent of `acceptance_examples`): anti-lookahead (`shift < 1` violation only when `design.execution.evaluate_on == closed_bar`, no-op on `tick`); own-position bound (`own_count > max_positions` OR `record.max_positions != design.execution.max_positions`); risk-sizing consistency (skip `lot == 0.0`; `fixed_lot` mode must equal `design.risk.fixed_lot` within tolerance; `fixed_cash_risk` mode must satisfy declared `min_lot`/`max_lot` bounds where present, undeclared bounds unchecked). Each violation produces one human-readable message string.
- [x] 3.5 Implement `evaluate_semantics(design, records) -> SemanticEvaluation`: combines per-example verdicts + structural violations into `SemanticOutcome` per the first-match-wins lattice (any structural violation OR any `REFUTED` example -> `REFUTED`; else any `VERIFIED` example -> `VERIFIED`; else at least one structured (non-`UNCHECKED`) example -> `INCONCLUSIVE`; else -> `NOT_APPLICABLE`). Pure, no IO, never raises for a failed-verification outcome.
- [x] 3.6 Create `backend/tests/test_flow_semantics.py`: each `ExampleVerdict` case individually (VERIFIED/REFUTED/NOT_OBSERVED/UNCHECKED); every `SemanticOutcome` combination per the lattice's first-match-wins order, including the `NOT_APPLICABLE` vs `INCONCLUSIVE` distinction (design decision table); anti-lookahead/ownership/risk-sizing structural violations individually (using fixtures 2.7) plus the `tick`-mode anti-lookahead no-op case and the `lot == 0.0` non-violation case; condition tolerance boundary (just-inside vs. just-outside both the absolute and relative bands); one-contradicting-bar-refutes-whole-example case (fail-closed, not outvoted by agreeing bars).

## Phase 4: Traceability (Unit 3a)

- [x] 4.1 Create `backend/src/rtb/flow/traceability.py`: implement `build_traceability_entries(design, *, static_report, semantic_evaluation) -> tuple[TraceabilityEntry, ...]` per the design's requirement-row table (`signals.entry_description`, `signals.exit_description`, risk rule, `execution.evaluate_on`, each `acceptance_examples[i]`) — populate `code_ref`, `static_check_codes`, `semantic_verdict`, `verification_record_ids`, and a short human-readable `evidence` string per row that never disagrees with the structured fields.
- [x] 4.2 Implement `write_traceability(project_dir, entries) -> None`: writes `project_dir/traceability.json` as `json.dumps([...], indent=2, sort_keys=True)` over each entry's `model_dump(mode="json")` — no wall clock, no randomness.
- [x] 4.3 Create `backend/tests/test_flow_traceability.py`: byte-identical re-build for identical `(design, static_report, semantic_evaluation)` inputs; every requirement row present exactly once; `evidence` string and structured fields never disagree (spot-check each row kind); empty `structural_violations`/`example_verdicts` edge cases (e.g. `NOT_APPLICABLE` design) produce well-formed entries, not crashes.
- [x] 4.4 Run `pytest backend/tests/test_flow_diagnostics.py backend/tests/test_flow_semantics.py backend/tests/test_flow_traceability.py backend/tests/test_flow_models.py -q` green before starting Unit 3b. -- 130 passed.

## Phase 5: Deps + loop wiring (Unit 3b, depends on 3a)

- [x] 5.1 Modify `backend/src/rtb/flow/deps.py`: add `DiagnosticBacktestFn = Callable[[Path], str]` type alias; add `diagnostic_backtest_fn: DiagnosticBacktestFn` as a new REQUIRED field (no default) on `GenerationDeps`.
- [x] 5.2 Modify `backend/src/rtb/flow/deps.py`: add `max_semantic_repairs: int` as a new REQUIRED field on `GenerationLimits`, folded into the existing `__post_init__` fail-closed guard (real int not bool, non-negative) alongside the other repair caps.
- [x] 5.3 Modify `backend/src/rtb/flow/generation.py`: add `SEMANTIC = "semantic"` to `GenerationStage` (after `SMOKE`), confirming `dict.fromkeys(GenerationStage, 0)` for `repairs` needs no other code change.
- [x] 5.4 Modify `backend/src/rtb/flow/generation.py`: wire the SEMANTIC branch into `run_generation_loop()` immediately after the existing SMOKE branch, before the SUCCESS return — per design's stage-order pseudocode: call `deps.diagnostic_backtest_fn(ex5_path)` as a separate backtest run; catch `DiagnosticParseError` from `parse_diagnostic_log`/`extract_signal_evals` inside the loop, converting it to repair feedback against `max_semantic_repairs` (never propagated, mirrors a `StaticFinding`); call `evaluate_semantics(design, signal_evals)`; write `project_dir/diagnostic_log.txt` on every attempt that reaches parseable evidence (success or repair); `REFUTED`/`INCONCLUSIVE` outcomes feed repair feedback (structural violations + `"{example_id}: {verdict.value}"` per example) and consume `max_semantic_repairs`, exhausting to `GENERATION_FAILED(failed_stage=SEMANTIC)`; `VERIFIED`/`NOT_APPLICABLE` proceed to success.
- [x] 5.5 Modify `backend/src/rtb/flow/generation.py`: on the success path, thread the already-computed `static_report` (from the earlier STATIC stage in the same attempt, no re-run) into `build_traceability_entries(design, static_report=static_report, semantic_evaluation=evaluation)` and call `write_traceability(project_dir, entries)` before the existing `ex5_sha256`/SUCCESS return.
- [x] 5.6 Modify `backend/src/rtb/flow/adapters.py`: add `make_real_diagnostic_fn(approved, *, symbol, period, from_date, to_date) -> DiagnosticBacktestFn` — forces `InpDiagnosticMode=True` via `run_backtest(..., inputs=...)`; documented contract only, real log file location/encoding left as an Open Question (mirrors `make_real_compile_fn`/`make_real_smoke_fn`'s "gated, unexecuted" discipline); constructed solely by the gated live test.
- [x] 5.7 Modify `backend/src/rtb/flow/__init__.py`: re-export `DiagnosticParseError`, `DiagnosticRecord`, `SignalDecision`, `SignalEvalRecord`, `parse_diagnostic_log`, `extract_signal_evals`, `ExampleVerdict`, `SemanticOutcome`, `SemanticEvaluation`, `evaluate_semantics`, `build_traceability_entries`, `write_traceability`, `DiagnosticBacktestFn`, `make_real_diagnostic_fn`, and the new `GenerationStage.SEMANTIC` member (already covered by the existing `GenerationStage` export).

## Phase 6: Backward-compat regression pin — CRITICAL (Unit 3b)

- [x] 6.1 In `backend/tests/test_flow_generation.py`: update EVERY existing `GenerationDeps(...)` construction call site (all pre-existing occurrences from Slice 2) to pass a `diagnostic_backtest_fn` argument — default fake returns a minimal valid `SIGNAL_EVAL`-bearing (or empty) diagnostic log text sufficient to reach the pre-Slice-3 expected outcome for that test's scenario.
- [x] 6.2 In `backend/tests/test_flow_generation.py`: update EVERY existing `GenerationLimits(...)` construction call site to pass `max_semantic_repairs` (a sane default, e.g. matching the other repair caps used in that test).
- [x] 6.3 RED/GREEN regression pin: run every PRE-EXISTING Slice 2 loop test (success path, per-stage repair-budget exhaustion for compile/static/smoke, feedback threading, `CompileLaunchError` propagation, kernel-hash drift) unmodified in assertions/behavior — only construction sites touched in 6.1/6.2 — and confirm all still pass with the fake `diagnostic_backtest_fn` defaulting to a `VERIFIED`/`NOT_APPLICABLE`-reaching log so the new SEMANTIC stage never blocks a test that predates it.
- [x] 6.4 In `backend/tests/test_flow_generation_live.py`: update its gated `@pytest.mark.real_terminal` test's `GenerationDeps`/`GenerationLimits` construction to also supply `make_real_diagnostic_fn(...)` and `max_semantic_repairs`; confirm it remains skipped by default (no env opt-in).

## Phase 7: New SEMANTIC-stage loop tests (Unit 3b)

- [x] 7.1 Test: SEMANTIC success path with a fake `diagnostic_backtest_fn` returning a `SIGNAL_EVAL` log that evaluates to `VERIFIED` -> loop reaches `GENERATED`; `traceability.json` written and well-formed.
- [x] 7.2 Test: SEMANTIC success path with `NOT_APPLICABLE` (prose-only examples, zero structured examples) -> loop reaches `GENERATED` unmodified (Slice 1/2 default-shape design).
- [x] 7.3 Test: SEMANTIC repair loop — fake `diagnostic_backtest_fn` returns a log producing `REFUTED` or `INCONCLUSIVE`; repair feedback (structural violations + per-example verdicts) threaded to the fake codegen; on exhausting `max_semantic_repairs`, result is `GENERATION_FAILED(failed_stage=GenerationStage.SEMANTIC)`.
- [x] 7.4 Test: a fake `diagnostic_backtest_fn` returning malformed diagnostic-log text raises `DiagnosticParseError` internally, caught by the loop, consumes semantic repair budget exactly like a structural/verdict failure (not propagated).
- [x] 7.5 Test: `diagnostic_log.txt` is written under `project_dir` on both a repair attempt and the final successful attempt (forensics discipline) whenever parseable evidence was reached; absent when the attempt never got past a `DiagnosticParseError`.
- [x] 7.6 Test: on the SUCCESS path, `build_traceability_entries` is called with the SAME `static_report` object computed earlier in that attempt's STATIC stage (no `run_static_checks()` re-run) — assert via a spy/counter on the static-check entry point.

## Phase 8: Final verification (both units)

- [x] 8.1 Run `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` — full suite green: zero regressions across Slice 1 (`AcceptanceExample`/`TraceabilityEntry` prose-only tests unmodified and passing), Slice 2 (every updated `GenerationDeps`/`GenerationLimits` call site passing), plus every new Slice 3 test. -- 2429 passed, 6 deselected.
- [x] 8.2 Confirm migrations 001-014 golden-hash tests unaffected and byte-identical (no migration file touched). -- 226 passed (`-k "migration or golden"`).
- [x] 8.3 Confirm whole-tree source-scan (`test_permissions.py`) stays green over `rtb/flow` including the three new modules (`diagnostics.py`, `semantics.py`, `traceability.py`) — pure Python, no MQL5 trade-call literal anywhere, no fragment-assembly discipline needed since none of these modules searches for a trade-call shape. -- 83 passed.
- [x] 8.4 Run `ruff check` clean under `target-version = "py314"` over all new/modified files. -- All checks passed.
- [x] 8.5 Confirm `test_flow_generation_live.py` is collected and reports `skipped` in the default run (no env opt-in) — including its updated 3b construction site. -- confirmed collected+skipped under `-m real_terminal`; deselected under default addopts.
- [x] 8.6 Confirm no file under `backend/src/rtb/campaign/`, `rtb/storage/`, `rtb/permissions/`, or `rtb/mcp/` was touched, and no `.mqh`/`.mq5` was authored or modified (`SignalLogger.mqh` consumed exactly as shipped). -- confirmed via `git status`.
