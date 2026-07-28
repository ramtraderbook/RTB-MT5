# Verification Report — `system-a-driver-cli`

**Verified**: 2026-07-28 | **Branch**: `system-a-driver-cli-pr2` (6 commits off `main`)
**Mode**: full spec-driven verification (proposal + spec + design + tasks all present)
**Verdict**: **PARTIAL — PASS WITH 2 CRITICAL SPEC-TEXT DEFECTS**
**Counts**: CRITICAL 2 · WARNING 6 · SUGGESTION 3

No source code was modified during verification. No commits, no pushes, no branch changes.

---

## 1. Gate evidence (re-run by the verifier, exact observed output)

| Command | Exit | Observed output |
|---|---|---|
| `./.venv/Scripts/python.exe -m pytest -q` | 0 | `3697 passed, 8 deselected, 1611 warnings in 73.50s (0:01:13)` |
| `./.venv/Scripts/python.exe -m ruff check backend/src backend/tests` | 0 | `All checks passed!` |
| `./.venv/Scripts/python.exe -m pytest backend/tests/test_permissions.py -q` | 0 | `108 passed in 3.10s` |

Additional gates run beyond those requested (a launcher that only passes unit tests is not proof it launches):

| Command | Exit | Observed |
|---|---|---|
| `python -m rtb.orchestrator --help` | 0 | Full usage printed; all 7 required + 6 optional flags present |
| `python -m rtb.orchestrator --candidate-id x` | 2 | **stdout = 0 bytes**; argparse usage on stderr |
| `pytest test_orchestrator_launcher.py test_orchestrator_bootstrap.py -q` | 0 | `68 passed in 1.82s` |
| `pytest test_storage_{campaigns,repositories,strategy_designs}.py -q` | 0 | `122 passed in 2.58s` |

The full-suite claim in tasks 8.6 (3697 passed / 8 deselected) reproduces exactly.

---

## 2. Per-requirement compliance matrix

| # | Requirement | Scenarios | Verdict | Evidence |
|---|---|---|---|---|
| R1 | One Candidate Per Invocation; Resume Is Re-Invocation | 2 | **PARTIAL** | S1 PASS (`test_every_preflight_step_runs_in_spec_order_before_dispatch`; `--candidate-id` is single-valued, no `nargs` — confirmed by executing `--help`). S2 half-PASS: "no resume flag exists" proven by the real argparse surface; "re-reads state and dispatches from `OUT_OF_SAMPLE_PASSED` onward, never re-running OOS" is NOT proven by this change — every launcher test seeds a `GENERATED` candidate and fakes the driver. The launcher-owned half (identity reuse across two `_drive()` calls) is proven by `TestResumeReusesIdentity`. |
| R2 | Refusal Ordering — every detectable refusal precedes any DB write | 2 | **PASS** | `test_every_preflight_step_runs_in_spec_order_before_dispatch` spies all 13 steps with real wrappers and asserts exact list equality. `test_unknown_candidate_id_refuses_with_zero_writes_downstream` asserts the truncated order AND `COUNT(*) FROM strategies == 0`. `test_audit_readonly_terminal_refused_before_db_connect_zero_calls` uses a spy that raises if called. Structurally confirmed by reading `_drive()`: `_approve` at `__main__.py:696`, `_connect_db` at `:697`, and `_connect_db` is the only caller of `db_connect` in the module. |
| R3 | Entry-State Validation Precedes Magic-Number Allocation | 2 | **PASS (strongest requirement in the change)** | `__main__.py:533` reads `driver._ENTRY_STATES` off the imported MODULE OBJECT at call time. Grep-verified: no restated state list exists anywhere in `__main__.py` or `bootstrap.py` — the only `CandidateState.` literal is `GENERATED` in `_compose_artifacts`, an artifact-class branch, not the entry-state contract. The anti-drift test genuinely discriminates (see section 4). `_ENTRY_STATES` contents verified at runtime to match the spec's 9-member list exactly. |
| R4 | Magic-Number Allocation Is CLI-Owned and Unique by Construction | 3 | **PASS with a wiring gap** | S1/S2 PASS at both levels (`test_first_drive_with_no_override_derives_and_registers`; `TestResumeReusesIdentity` asserts `register_calls == []`). S3 PASS at the `resolve_strategy_identity()` level (`test_operator_supplied_collision_refuses_without_retry` counts `register()` calls == 1). Gap: the `--magic-number` flag to `resolve_strategy_identity(magic_number=...)` wiring has zero launcher-level coverage (W3). |
| R5 | Config File-Sourced Every Drive; Canonical Fields Verified | 3 | **PASS with a gated caveat** | Contradicting-config and matching-config scenarios PASS at both the unit (`TestVerifyCampaignConfig`) and integration (`test_contradicting_config_refuses_before_magic_number_allocation`, asserting zero `strategies` rows) levels. The "first drive binds via `put_once()`" scenario is NOT proven by this change — `run_candidate_pipeline()` is faked in every launcher test, so `put_once()` never actually executes. It rests on the driver's own existing suite. |
| R6 | Machine-Legible Outcome Contract — exactly one JSON on stdout | 3 | **PARTIAL — CRITICAL** | C2: the spec's literal "fields MUST be EXACTLY `PipelineOutcome`'s own fields" is contradicted by the implementation. Scenarios: APPROVED PASS (capsys, 1 line); REFUSED PASS on stdout (stderr half untested, W4); argparse exception PASS (unit test AND real process execution — 0 bytes on stdout). FAILED / INCONCLUSIVE / REJECTED_BY_GATE have no `capsys`-level stdout evidence (W4). |
| R7 | Exit-Code Taxonomy Distinguishes All Five Outcome Classes | 5 | **PASS** | `_EXIT_CODES` (`bootstrap.py:577`) is `{APPROVED:0, FAILED:1, REJECTED_BY_GATE:3, INCONCLUSIVE:4, REFUSED:5}` and is pinned exhaustively over `LauncherOutcomeKind` by `test_every_reachable_outcome_document_carries_exactly_one_of_each_exit_code`. All five reproduced end-to-end through `_drive()`; exit `2` reproduced by executing the real process. Grep-verified: no stale mapping survives — `REJECTED_BY_GATE` appears in exactly one exit-code context in the whole tree. |
| R8 | INCONCLUSIVE Carries a Best-Effort Retryability Hint | 2 | **PARTIAL — CRITICAL** | S1 PASS. C1: S2 is factually FALSE — `__main__.py`'s module docstring never contains "best-effort" and never mentions `retry_hint` (verified by programmatic docstring inspection). Presence/omission discipline PASS: `retry_hint` is added only when non-`None`, set only in the `INCONCLUSIVE` branch, and its absence is pinned in 4 separate tests. |
| R9 | Safety — Research-Mode-Only, No New Capability | 3 | **PASS (strong)** | `git diff main..HEAD -- backend/src/rtb/permissions/ backend/tests/test_permissions.py` is EMPTY. No new `Capability`, `MODE_CAPABILITIES` unchanged, `audit_readonly` untouched, no-trade scan-target list unchanged. `TestRtbOrchestratorCoveredByStructuralScan` (pre-existing, `test_permissions.py:783+`) already `rglob`s `rtb/orchestrator/`, so `__main__.py` is covered with zero scan-list change. `TestSafetyNoNewCapability` uses literal-equality pins, not a no-signal before/after snapshot, exactly as task 8.3 claims. |

**Totals**: 9 numbered requirements, 25 scenarios. 20 fully satisfied with runtime evidence, 3 satisfied only against fakes or by the driver's own suite, 1 factually false (R8/S2), 1 contradicted by the implementation (R6 field-set literal).

---

## 3. CRITICAL issues (block archive)

Neither is a code defect. Both are FALSE CLAIMS IN THE DELTA SPEC, and archive merges this delta into `openspec/specs/orchestrator-cli-entrypoint/` as a permanent record of what the system does. This project already carries a standing memory note — "delta specs are claims, not records: verify every literal against the code before merging" — which is exactly the trap here.

### C1 — Spec R8 scenario "The hint is documented as best-effort" is FALSE

The spec requires the hint be documented as BEST-EFFORT "in this spec AND in the launcher's own module docstring". The launcher is `backend/src/rtb/orchestrator/__main__.py`. Its module docstring contains no occurrence of "best-effort", and never mentions `retry_hint` at all — the only retry-related text is the `--max-attempts` / `RetryPolicy` disambiguation, which is a different concept. `bootstrap.py`'s module docstring documents the best-effort caveat thoroughly, and task 4.5 placed it there (Phase 4 was the bootstrap slice), but `bootstrap.py` is not the launcher.

Fix: one paragraph in `__main__.py`'s docstring, or amend the spec scenario to name `bootstrap.py`. Either is acceptable; leaving both as-is is not.

### C2 — Spec R6's stdout field-set literal is contradicted by the implementation

Spec text: "The JSON document's fields MUST be EXACTLY `PipelineOutcome`'s own fields, serialized directly: `kind`, `final_state`, `oos_backtest_id`, `stopped_at`, `failure`, `attempts`."

Implementation (`bootstrap.build_result_document`) emits TEN always-present keys — `kind`, `exit_code`, `candidate_id`, `campaign_id`, `final_state`, `stopped_at`, `failure`, `attempts`, `oos_backtest_id`, `strategy` — plus conditional `retry_hint`. This is design D8 / the design's Interfaces table, deliberately and correctly followed, and pinned by `test_strategy_is_narrowed_to_exactly_three_fields`. The spec text is simply stale.

This is the SAME DEFECT CLASS as the three drifts that WERE reconciled in place during apply (exit codes, refusals-emit-stdout, `--strategy-id`). It was missed. Fix: correct the spec sentence to the design's field set.

---

## 4. Points requiring particular scrutiny — findings

### Entry-state anti-drift property — HOLDS, and the test genuinely proves it

The code does `if state not in driver._ENTRY_STATES` (`__main__.py:533`) against a module-level `from rtb.orchestrator import driver`. This is a live attribute read.

The test (`test_pre_check_reads_the_drivers_own_live_constant_not_a_copy`) monkeypatches `driver._ENTRY_STATES` to admit `IDEA` and asserts `_check_entry_state()` does NOT raise. This test DISCRIMINATES CORRECTLY: `test_idea_is_refused` independently establishes that `IDEA` is refused without the patch, and had the launcher used `from rtb.orchestrator.driver import _ENTRY_STATES`, the patched test would fail (the bound name would still reference the pre-patch frozenset). This is not a test that passes for the wrong reason. Structurally there is exactly one frozenset object, never two.

No restated copy of the state list exists anywhere in the launcher or bootstrap — grep-verified against every `CandidateState.` member name and every entry-state literal.

### Stdout purity — holds structurally; runtime evidence covers 2 of 5 outcome classes

- Grep across the entire `backend/src/rtb` tree finds exactly TWO `print(` calls: `orchestrator/__main__.py:774` (the one JSON document) and `api/__main__.py:293` (a different entrypoint, never imported on this path). No `sys.stdout` writes anywhere.
- `_configure_logging()` pins `stream=sys.stderr, force=True` and runs in `main()` before `_drive()`.
- The REFUSED capsys test is stronger than it looks: it goes through `main()`, the refusal path calls `logger.error(...)`, and the test asserts exactly one stdout line — so it DOES prove logging is not leaking to stdout on that path.
- NOT covered: no capsys test for FAILED (which emits a multi-line `logger.exception` traceback), INCONCLUSIVE, or REJECTED_BY_GATE. The property holds because `main()` is uniform and the handler is shared, but there is no runtime evidence for 3 of 5 classes.
- UNPROVABLE HERE: third-party stdout writes on the real drive path (MetaTrader5, mlflow when `--tracking-root` is set). Gated residual.

### Exit-code taxonomy — exact, no stale mapping

`0/1/2/3/4/5` = APPROVED/FAILED/argparse/REJECTED_BY_GATE/INCONCLUSIVE/REFUSED, verified in code and in tests, with exit `2` reproduced by executing the real process. The mapping exists in exactly one place (`_EXIT_CODES`) and is pinned exhaustively over the enum. No stale `1 = REJECTED_BY_GATE` survives anywhere.

### `retry_hint` — correct, and the D9 edge-case test genuinely exercises the misreport

Present only when `kind == "INCONCLUSIVE"`, omitted (never `null`) otherwise — enforced by `if retry_hint is not None` in `build_result_document` plus `retry_hint` being set only inside the `INCONCLUSIVE` branch of `outcome_to_document`. Absence pinned in the APPROVED, FAILED, REFUSED, and REJECTED paths.

`test_d9_edge_case_nonretryable_after_retryable_misreports_hint_but_failure_stays_verbatim` DOES exercise the edge case rather than hiding it: it constructs `attempts=3, max_attempts=3` with a NONRETRYABLE-class failure text (`InsufficientTradesError`), asserts the hint is the WRONG `"retry-may-help"`, and asserts `failure` survives verbatim. This is an honest pin of a known-wrong output, which is the correct treatment.

### The `test_storage_strategy_designs.py` fake — honestly scoped

`_FakeConnDuplicateCandidateBinding` wraps a real `sqlite3.Connection` and intercepts exactly one SQL shape (substring match on the `get_by_candidate` SELECT), forwarding everything else unchanged.

Assessment: HONEST, AND IT FAILS CLOSED. The `strategy_designs_candidate_id_unique` partial index (migration 016, `schema.py:1717`) genuinely makes the ">1 row" guard unreachable through any real write, so the fake is the only way to exercise the guard's own code path rather than leaving it untested dead code — and design D2's rationale was already corrected during apply to say exactly that. It cannot mask a defect in the SELECT itself, because `test_found_returns_the_bound_design` and `test_no_bound_design_returns_none` exercise the same method against the real connection. If the real query were ever reworded so the substring no longer matched, the fake would forward to the real connection, the guard would not fire, and the test would FAIL LOUDLY rather than silently pass.

---

## 5. WARNINGs

**W1 — Task 8.5's completeness claim is overstated.** It states "ONE additional drift was found beyond the three already-reconciled ones". Verification found THREE uncorrected drifts: the `--strategy-id` one it reports (correctly, and the spec WAS amended for it), plus C1 and C2 above. The task's claim of having verified the implementation against the delta spec is not supported by the result.

**W2 — Task 8.6's test accounting is wrong (the final number is right).** It claims "baseline 3665 + 32 new tests". Actual: this change adds 75 tests (32 launcher + 36 bootstrap + 7 storage, counted from the diff and from `--collect-only`), and 3697 minus 75 = 3622, which matches the main-branch baseline of "3622 passed, 8 deselected" independently recorded in `openspec/config.yaml`. The apply-progress "+32" counted only the launcher file. The verified total (3697) is correct and the arithmetic now closes cleanly, which CORROBORATES the zero-regressions claim — but the stated decomposition was wrong.

**W3 — Five CLI flags have zero launcher-level test coverage.** `--magic-number`, `--max-attempts`, `--strategy-version`, `--tracking-root`, and `--tick-pin-terminal-dir` are never passed through `_argv()` in any test. Their argparse-to-callee wiring is unverified. `--magic-number` matters most: it is the sole reachable path for spec R4's "operator-supplied colliding magic_number is refused, not retried" scenario, which is otherwise proven only at the `resolve_strategy_identity()` level. Flag existence is confirmed by real `--help` execution, but not the threading.

**W4 — Stdout/stderr evidence gaps.** No test asserts anything about stderr anywhere in either new test file (`caplog` and `capsys.readouterr().err` appear zero times). Spec R6's REFUSED scenario explicitly requires "the same reason is additionally written to stderr" — that half is untested. And 3 of 5 outcome classes have no `capsys`-level stdout-purity evidence.

**W5 — `test_derived_collision_retries_bounded_then_raises` can pass for the wrong reason.** It asserts only that the raised `MagicNumberAllocationExhaustedError` message matches `"3 attempt"` — but that message is built from the `max_attempts` PARAMETER, so it would read "3 attempt(s)" even if the loop had executed once. It does not count `register()` calls, unlike its sibling `test_operator_supplied_collision_refuses_without_retry` which correctly asserts one call. Reading `resolve_strategy_identity()` confirms the loop genuinely runs `max_attempts` times, so the PROPERTY HOLDS — but task 3.4's claim that a test proves "retries bounded 3x" is not supported by that test.

**W6 — The design's Data Flow diagram is stale.** `design.md:24-25` places config-file parse before `guard.approve()`; the implementation parses `--config` AFTER `db.connect()` and after the entry-state pre-check, following the spec's numbered Refusal Ordering list. The divergence is correct (spec is authoritative) and is disclosed in the launcher docstring, but the design diagram was not updated to match.

---

## 6. SUGGESTIONs

**S1 — `--help` is an undocumented third stdout shape.** It writes non-JSON to stdout and exits `0`, colliding with APPROVED's exit code. A machine operator that mis-invokes with `--help` gets exit 0 and unparseable stdout. Worth one sentence in the spec's stdout-exception paragraph.

**S2 — A non-`_Refusal` exception inside `_preflight_db_path` becomes FAILED/exit 1, not REFUSED/exit 5.** For example an `OSError` from `Path.resolve()`, which falls outside the caught tuple on `path.stat()`. Spec R7 assigns "an invalid `--db`" to exit 5. Narrow edge, no side effect either way.

**S3 — `openspec/config.yaml` (committed in `ea1ee9be`) records `user_version 20`,** while `CLAUDE.md` and the migration ledger say 19. Unrelated to this change's code, but it ships in this branch's diff and will become the project's config-of-record.

---

## 7. Fakes vs. gated — explicit statement

PROVEN AGAINST FAKES ONLY (but with real SQLite, real registry objects, and real `.mq5` files on disk): every launcher test monkeypatches `run_candidate_pipeline`. What this genuinely proves is everything the launcher OWNS — argument parsing, the 13-step preflight ordering, refusal classification, the read-only `--db` preflight, `guard.approve()` placement, candidate/campaign/design resolution, the entry-state pre-check and its anti-drift property, canonical config verify-compare, magic-number allocation and reuse, and outcome-to-JSON/exit-code translation.

NOT PROVEN ANYWHERE IN THIS CHANGE, and requiring a live MT5 research terminal:

- Any real MetaEditor compile or Strategy Tester backtest dispatch.
- That a real `PipelineOutcome` from a real drive maps correctly (only synthetic outcome objects were mapped).
- That the driver own `put_once()` call binds the campaign canonical config on a first drive (spec R5, scenario 1).
- That a resume genuinely dispatches from `OUT_OF_SAMPLE_PASSED` onward without re-running the completed OOS step (spec R1, scenario 2) — the launcher-owned identity-reuse half IS proven; the dispatch half belongs to `run_candidate_pipeline()` and its own spec.
- That no third-party library (MetaTrader5, mlflow) writes to stdout during a real drive, which would break the single-JSON-document contract.

This is the program-wide gated E2E residual that predates this change, correctly declared in the work-unit table in `tasks.md` and in the apply-progress report. Nothing here overstates it.

NOT VERIFIABLE IN THIS SESSION BY INSTRUCTION: the suite could not be run on `main` (branch switching was forbidden), so "zero regressions" is corroborated arithmetically (3622 baseline from `openspec/config.yaml` plus 75 new equals the 3697 observed) rather than executed directly.

---

## 8. Task completeness

37/37 ticked. Representative sample independently verified against the diff and by execution: 1.1-1.3 (three additive SELECT-only storage methods, all present with tests), 2.2-2.3 (config loader plus closed criterion registry), 3.1-3.4 (identity resolution, all five allocation paths tested — see W5), 4.3-4.5 (outcome mapping including the D9 edge case), 5.1 (both flag deviations honestly disclosed in the module docstring, not silently picked), 5.4-5.5 (`approve()` before `db.connect()`, spy asserts zero calls), 7.4-7.5 (the anti-drift claim — verified and it holds), 8.3 (108 permissions tests pass, zero scan-target-list change confirmed by an empty diff).

TWO TICKED TASKS MAKE CLAIMS NOT FULLY SUPPORTED BY THEIR OWN EVIDENCE: 8.5 (W1) and 8.6 (W2). Both boxes describe work that WAS done; the summaries attached to them are inaccurate. No box was found ticked for work that did not happen.

---

## 9. Verdict and next step

PARTIAL. The implementation is sound, the safety invariant is structurally intact, all three requested gates reproduce exactly, and the single hardest claim in this change — the entry-state anti-drift property — genuinely holds and is genuinely proven. The two CRITICAL findings are false statements in the DELTA SPEC, not defects in the code; they block ARCHIVE specifically, because archive would merge those claims into `openspec/specs/` as a permanent record.

RECOMMENDED NEXT STEP: a small `sdd-apply` reconciliation pass closing C1 (one docstring paragraph in `__main__.py`) and C2 (one corrected spec sentence), optionally W3 and W4 (flag-wiring and stderr tests). Then `sdd-archive`.
