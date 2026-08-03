# Tasks: RTB-Flow Exit Verification

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~450-650 (source ~150, tests ~250-350, docs ~50) |
| 400-line budget risk | High |
| Chained PRs recommended | No — repo has no PR chain, merges straight to main |
| Suggested split | Single change, sequenced by rollback boundary (below) |
| Delivery strategy | single-pr-default |
| Chain strategy | size-exception (no PR-chain mechanism in this repo) |

Decision needed before apply: Yes
Chained PRs recommended: No
Chain strategy: size-exception
400-line budget risk: High

Honest note: estimate exceeds the 400-line budget on tests alone (4 files touched, backward-compat sweep, 2 pinned-test updates). Not trimmed to fit.

### Suggested Work Units (rollback boundaries, not separate PRs)

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | diagnostics.py optional `exit` key | single PR | `pytest backend/tests/test_flow_diagnostics.py` | N/A — pure parser | revert diagnostics.py hunk alone |
| 2 | models.py `expected_exit` (one-way door) | single PR | `pytest backend/tests/test_flow_models.py` | N/A — pure pydantic | revert ONLY if rollback gate (2.4) = 0 |
| 3 | semantics.py verdict + shared floor | single PR | `pytest backend/tests/test_flow_semantics.py` | N/A — pure function | revert alone; inert without Phase 2 |
| 4 | staticcheck.py FAIL check | single PR | `pytest backend/tests/test_flow_staticcheck.py` | N/A — text analysis | revert alone |
| 5 | docs + full suite | single PR | full `pytest` run | N/A — docs only | revert docs hunks alone |

## Phase 1: diagnostics.py (foundation — everything downstream consumes it)

- [x] 1.1 Add `_OPTIONAL_SIGNAL_EVAL_KEYS = ("exit",)`; exclude from the `conditions` loop (`diagnostics.py:542`) alongside `_RESERVED_SIGNAL_EVAL_KEYS`.
- [x] 1.2 Add `exit_reported: bool | None = None` to `SignalEvalRecord`; parse: absent→None, "0"→False, "1"→True, else `DiagnosticParseError`.
- [x] 1.3 RED tests in `test_flow_diagnostics.py` (`_helper(**overrides)` style): exit=1, exit=0, absent, exit=maybe.
- [x] 1.4 Backward-compat proof: parse every `backend/tests/fixtures/diagnostics/*.log` and assert `exit_reported is None` on every record — spec requirement, not optional.

## Phase 2: models.py — `expected_exit` (ONE-WAY DOOR)

- [x] 2.1 Add `expected_exit: bool | None = None` to `AcceptanceExample` (near line 617).
- [x] 2.2 Extend `_check_structured_consistency` (line 774) so `expected_exit` joins `structured_intent`.
- [x] 2.3 Refuse `"exit"` as a `conditions` key (`_conditions_nonempty_when_present`, line 686), mirroring the `end` refusal (line 703).
- [x] 2.4 ROLLBACK GATE: before landing, run `SELECT COUNT(*) FROM strategy_designs WHERE design_json LIKE '%expected_exit%'` on every reachable DB; confirm 0; record result in the commit. Non-zero after landing = field can never be removed, only refused at registration.
      **Result**: ran read-only (`mode=ro`) against every reachable database found on this box: `C:\Users\Administrator\Desktop\RTB-MT5\research.db` → COUNT = 0; `C:\Users\Administrator\Desktop\RTB-Flow-v1.0\rtbflow.db` and `C:\Users\Administrator\Desktop\RTB-Flow-v1.0 LAST\rtbflow.db` → no `strategy_designs` table at all. Gate clear.
- [x] 2.5 RED tests in `test_flow_models.py`: expected_exit w/o conditions rejected; conditions+only expected_exit valid; `conditions={"exit":1.0}` rejected; pre-change design still constructs via `model_validate_json`.

## Phase 3: semantics.py — verdict lattice + shared evidence floor

- [x] 3.1 Add `ExampleVerdict.EXIT_UNOBSERVED` (line ~305).
- [x] 3.2 Extend `_verdict_for_matches()` (line 628): contradicting `exit_reported` → REFUTED; every match `None` while `expected_exit` set → EXIT_UNOBSERVED; ≥1 agreeing, none contradicting → VERIFIED.
- [x] 3.3 Restrict floor counting (lines 933-1010) so an exit-only VERIFIED example counts distinct `bar_time`s among exit-bearing agreeing matches only.
- [x] 3.4 Confirm `freeze_and_mint()` and `rtb.flow.generation`'s bounded loop both still call the ONE `reaches_the_evidence_floor()` — no second copy (F8 contract). Add a cross-module test proving this.
- [x] 3.5 Surface per-example exit-evidence counts in `verify_semantic`/`freeze_and_mint` payloads (additive keys only).
- [x] 3.6 RED tests in `test_flow_semantics.py`: contradicting→REFUTED; all-absent→EXIT_UNOBSERVED (never VERIFIED/REFUTED); agreeing-no-contradiction→VERIFIED; 2 exit-bearing bars clear floor; 1 exit-bearing+1 non-exit-bearing does NOT clear floor; measured EURUSD D1 overstay + expected_exit example→REFUTED (regression).

## Phase 4: staticcheck.py — `EXIT_EXPECTATION_UNREFERENCED` (FAIL)

- [x] 4.1 Add `EXIT_EXPECTATION_UNREFERENCED` to `StaticCheckCode` (line ~136).
- [x] 4.2 Add `_check_exit_expectation_unreferenced()` mirroring `_check_param_unreferenced` (line 3126): FAIL if any `expected_exit` example exists and `\bexit\b` never matches `comment_free_view`; never fires otherwise.
- [x] 4.3 Wire into `run_static_checks()`'s `findings.extend(...)` chain (~line 3204).
- [x] 4.4 RED tests in `test_flow_staticcheck.py`: declared+unreferenced→FAIL; declared+referenced→no finding; none declared→never fires.

## Phase 5: Docs

- [x] 5.1 `openspec/specs/flow-kernel-trade-surface/spec.md`: supersede ONLY the exit-field half of "Exit Signal Vocabulary Stays Unchanged"; retain the `SignalDecision`-three-valued half verbatim — do not drop it.
- [x] 5.2 New `docs/NON-GOALS.md` entry: no fourth `SignalDecision` member; evidence `diagnostics.py:296` (line shifted from the tasks-time estimate of `:282` by this change's own earlier edits — cited the current, correct location); reversal condition: a design needing per-direction exit claims a single boolean channel can't express.
- [ ] 5.3 Update `CLAUDE.md`'s RTB-Flow status section once merged. **Deliberately NOT done in this apply batch** — the task itself says "once merged," and this change has not merged yet; doing it now would describe unmerged work as shipped. Left for the orchestrator/operator after merge.

## Phase 6: Regression guard — the two predicted test changes ONLY

- [x] 6.1 Extend `TestNoNewRefutedMonotonicity` (`test_flow_semantics.py:1586`) reachability table for `EXIT_UNOBSERVED`; do not weaken existing assertions.
- [x] 6.2 Locate and narrow the "closing bar is a semantic non-event" scenario (base spec `openspec/specs/flow-kernel-trade-surface/spec.md:145`) to add an `exit=1` case asserting `signal` stays `none`.
- [x] 6.3 Run full suite before/after: ANY test outside 6.1/6.2 and Phase 1-4's new tests changing behavior is a red flag — STOP and report, do not fix silently. **Result**: zero unexpected changes — every test outside the two named exceptions and the new exit-verification tests kept its prior outcome.

## Phase 7: Full verification

- [x] 7.1 GOTCHA: pytest resolves the WORKTREE source; `python -c "import rtb"` resolves MAIN's checkout instead. Any verification script must `sys.path.insert(0, "backend/src")` and run from worktree root `C:\Users\Administrator\Desktop\RTB-MT5-exitverif`. Honored — all verification below ran via `pytest`/`ruff` from the worktree root, which already resolves the worktree's own `backend/src` through `pyproject.toml`'s `pythonpath`.
- [x] 7.2 Run `C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest` from the worktree root; zero unexpected changes per 6.3. **Result**: `4442 passed, 7 deselected` (baseline was 4419 passed; +23 new tests, 0 failed, 0 regressions).
- [x] 7.3 Run `ruff check`. Never run `ruff format` — not adopted by this project. **Result**: `All checks passed!` (one `E501` in the new diagnostics test file was found and fixed during this batch).
- [ ] 7.4 Only after 7.1-7.3 green: register the first real `expected_exit` design. **Deliberately NOT done** — the orchestrator's explicit hard rules for this run forbid registering any strategy design or running `python -m rtb.orchestrator` in this apply batch (the orchestrator spends the campaign's single write-once out-of-sample look). Left for the operator to do explicitly, outside this apply batch.
