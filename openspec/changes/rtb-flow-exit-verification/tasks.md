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

- [ ] 1.1 Add `_OPTIONAL_SIGNAL_EVAL_KEYS = ("exit",)`; exclude from the `conditions` loop (`diagnostics.py:542`) alongside `_RESERVED_SIGNAL_EVAL_KEYS`.
- [ ] 1.2 Add `exit_reported: bool | None = None` to `SignalEvalRecord`; parse: absent→None, "0"→False, "1"→True, else `DiagnosticParseError`.
- [ ] 1.3 RED tests in `test_flow_diagnostics.py` (`_helper(**overrides)` style): exit=1, exit=0, absent, exit=maybe.
- [ ] 1.4 Backward-compat proof: parse every `backend/tests/fixtures/diagnostics/*.log` and assert `exit_reported is None` on every record — spec requirement, not optional.

## Phase 2: models.py — `expected_exit` (ONE-WAY DOOR)

- [ ] 2.1 Add `expected_exit: bool | None = None` to `AcceptanceExample` (near line 617).
- [ ] 2.2 Extend `_check_structured_consistency` (line 774) so `expected_exit` joins `structured_intent`.
- [ ] 2.3 Refuse `"exit"` as a `conditions` key (`_conditions_nonempty_when_present`, line 686), mirroring the `end` refusal (line 703).
- [ ] 2.4 ROLLBACK GATE: before landing, run `SELECT COUNT(*) FROM strategy_designs WHERE design_json LIKE '%expected_exit%'` on every reachable DB; confirm 0; record result in the commit. Non-zero after landing = field can never be removed, only refused at registration.
- [ ] 2.5 RED tests in `test_flow_models.py`: expected_exit w/o conditions rejected; conditions+only expected_exit valid; `conditions={"exit":1.0}` rejected; pre-change design still constructs via `model_validate_json`.

## Phase 3: semantics.py — verdict lattice + shared evidence floor

- [ ] 3.1 Add `ExampleVerdict.EXIT_UNOBSERVED` (line ~305).
- [ ] 3.2 Extend `_verdict_for_matches()` (line 628): contradicting `exit_reported` → REFUTED; every match `None` while `expected_exit` set → EXIT_UNOBSERVED; ≥1 agreeing, none contradicting → VERIFIED.
- [ ] 3.3 Restrict floor counting (lines 933-1010) so an exit-only VERIFIED example counts distinct `bar_time`s among exit-bearing agreeing matches only.
- [ ] 3.4 Confirm `freeze_and_mint()` and `rtb.flow.generation`'s bounded loop both still call the ONE `reaches_the_evidence_floor()` — no second copy (F8 contract). Add a cross-module test proving this.
- [ ] 3.5 Surface per-example exit-evidence counts in `verify_semantic`/`freeze_and_mint` payloads (additive keys only).
- [ ] 3.6 RED tests in `test_flow_semantics.py`: contradicting→REFUTED; all-absent→EXIT_UNOBSERVED (never VERIFIED/REFUTED); agreeing-no-contradiction→VERIFIED; 2 exit-bearing bars clear floor; 1 exit-bearing+1 non-exit-bearing does NOT clear floor; measured EURUSD D1 overstay + expected_exit example→REFUTED (regression).

## Phase 4: staticcheck.py — `EXIT_EXPECTATION_UNREFERENCED` (FAIL)

- [ ] 4.1 Add `EXIT_EXPECTATION_UNREFERENCED` to `StaticCheckCode` (line ~136).
- [ ] 4.2 Add `_check_exit_expectation_unreferenced()` mirroring `_check_param_unreferenced` (line 3126): FAIL if any `expected_exit` example exists and `\bexit\b` never matches `comment_free_view`; never fires otherwise.
- [ ] 4.3 Wire into `run_static_checks()`'s `findings.extend(...)` chain (~line 3204).
- [ ] 4.4 RED tests in `test_flow_staticcheck.py`: declared+unreferenced→FAIL; declared+referenced→no finding; none declared→never fires.

## Phase 5: Docs

- [ ] 5.1 `openspec/specs/flow-kernel-trade-surface/spec.md`: supersede ONLY the exit-field half of "Exit Signal Vocabulary Stays Unchanged"; retain the `SignalDecision`-three-valued half verbatim — do not drop it.
- [ ] 5.2 New `docs/NON-GOALS.md` entry: no fourth `SignalDecision` member; evidence `diagnostics.py:282`; reversal condition: a design needing per-direction exit claims a single boolean channel can't express.
- [ ] 5.3 Update `CLAUDE.md`'s RTB-Flow status section once merged.

## Phase 6: Regression guard — the two predicted test changes ONLY

- [ ] 6.1 Extend `TestNoNewRefutedMonotonicity` (`test_flow_semantics.py:1586`) reachability table for `EXIT_UNOBSERVED`; do not weaken existing assertions.
- [ ] 6.2 Locate and narrow the "closing bar is a semantic non-event" scenario (base spec `openspec/specs/flow-kernel-trade-surface/spec.md:145`) to add an `exit=1` case asserting `signal` stays `none`.
- [ ] 6.3 Run full suite before/after: ANY test outside 6.1/6.2 and Phase 1-4's new tests changing behavior is a red flag — STOP and report, do not fix silently.

## Phase 7: Full verification

- [ ] 7.1 GOTCHA: pytest resolves the WORKTREE source; `python -c "import rtb"` resolves MAIN's checkout instead. Any verification script must `sys.path.insert(0, "backend/src")` and run from worktree root `C:\Users\Administrator\Desktop\RTB-MT5-exitverif`.
- [ ] 7.2 Run `C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest` from the worktree root; zero unexpected changes per 6.3.
- [ ] 7.3 Run `ruff check`. Never run `ruff format` — not adopted by this project.
- [ ] 7.4 Only after 7.1-7.3 green: register the first real `expected_exit` design.
