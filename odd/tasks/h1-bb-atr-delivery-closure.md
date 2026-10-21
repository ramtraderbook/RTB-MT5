# Close H1 BB-ATR testing and synchronize delivery

Status: Feature-chain commits PUSHED and draft PRs confirmed; main integration remains PENDING. This is NOT a main-merge approval. EA testing is CLOSED; no more native runs are authorized by this task.

## Authority and scope
The operator explicitly authorized appropriate commits, pushes and integration, then selected `feature-branch-chain` for `github.com/ramtraderbook/RTB-MT5` using the existing Git session. Preserve all historical research, failed verdicts, operational databases, ignored artifacts and other worktrees. No force push, reset, destructive cleanup, account trading or unrelated feature work.

Deliver the coherent EA/kernel, bounded verification/runtime, post-mint authority, screening/checkpoint, strategy catalogue and portability work accumulated on `feat/xauusd-h1-bb-atr-kernel-support`. Exclude unrelated Turtle/final-results/Doctor task files, machine data, caches, backups, `HEAD/`, `NUL`, screenshots, test results and `backend/var/`. Never stage the entire workspace blindly.

## Delivery strategy and workload
Selected strategy: `feature-branch-chain`. Local observation before new writes: 67 tracked modified files, 6,448 additions + 470 deletions, plus relevant untracked code/tests/configuration/documentation. These are accumulated work units, not a new feature request. Make one honest cohesion/dependency slicing pass; report unavoidable over-budget units rather than code-golfing. Existing feature history contains additional commits; verify remote relations rather than infer from stale refs. No receipt review: RDD off; local checks remain mandatory.

## Tasks
- [x] D1 â€” Verified GitHub private target ramtraderbook/RTB-MT5, ADMIN session, default main, fetched origin: main...HEAD0/7. Operator approved feature-branch-chain and explicitly authorized issue creation with status:approved; issue275 created once and read back. Scope156 existing eligible files plus delivery manifest; six coherent dependency layers, six unrelated trackers excluded. No DB/cache/native-output staging.
- [x] D2 â€” DONE (all checks below OBSERVED, 2026-10-21). Removed the clean-clone dependency on ignored runtime data with a frozen declarative fixture; closed the EA side without rewriting native history. One delegated writer, test-first, no EA/contract changes, no Native/DB/MT5 reads.
  - RED (observed): added guard `test_design_fixture_is_tracked_source_and_runtime_var_free` (backend/tests/test_flow_bb_atr_own_close_observer.py:36) while `DESIGN` still pointed at ignored `backend/var/missions/20261017-xauusd-h1-bb-atr-continuous-is-003/inputs/strategy-design.json`. Command: `PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider backend/tests/test_flow_bb_atr_own_close_observer.py::test_design_fixture_is_tracked_source_and_runtime_var_free` â†’ `1 failed`: meaningful portability `AssertionError` (runtime path not under tracked fixture root), NOT a manufactured API/TypeError.
  - GREEN (observed): created frozen fixture `backend/tests/fixtures/strategy_designs/h1_bb_atr_own_close_observer.json` byte-identical to the legacy typed declaration (sha256 `4ab8ae68b2a04cc000902606671489690c3b68aee4b30331f650227d967473a3` both sides); flipped `DESIGN` to the fixture and introduced shared `load_design()`; both payload tests (`test_synthetic_official_payloads_consume_unchanged_examples`, `test_offline_static_actual_design_and_machine_contract`) now consume the fixture with unchanged semantics. Command: `PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider backend/tests/test_flow_bb_atr_own_close_observer.py` â†’ `16 passed in 1.43s` (whole module).
  - Portability guard: asserts fixture root under `backend/tests` and fixture under that root, then monkeypatches `Path.read_text` to refuse any resolved path under `backend/var` while re-loading the design â€” proves the module passes with `backend/var` unavailable, without moving/deleting/touching actual Native var content.
  - Fixture validation (pure JSON, observed): byte-identical to legacy; typed `StrategyDesign` model-equal to legacy; 9 acceptance examples + 9 parameters preserved; no forbidden keys (password/secret/token/credential/account/login/apikey scan, none present â€” no accounts/secrets/runtime private profiles).
  - Scoped lint: `./.venv/Scripts/python.exe -m ruff check backend/tests/test_flow_bb_atr_own_close_observer.py` â†’ `All checks passed!`.
  - Net test-file change: +1 guard test (~24 lines) + 4-line `load_design()` helper; `DESIGN` constant retarget. EA source, kernel and observation contract untouched.
- [x] D3 â€” Combined independently reconciled scoped ledger2970PASS/0remainingFAIL in51 backend modules,5native excluded; frontend1191PASS/7SKIP/buildPASS/lintPASS(unchangedwarning), changed/newPythonRuff82PASS. Three stale fake/default fixtures corrected RED3â†’GREEN3/whole37 thenindependent37PASS. Earlier stale toolset RED1â†’177PASS independently repeated. GlobalRuff35diagnostics in4files+configunchangedvsHEAD; NOTglobalclean/full-suite claim. No Native/operationalDB access.
  - D3 append (2026-10-21, bounded test-only correction; observed evidence, no overall green/merge claim):
    - RED (observed): `PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider backend/tests/test_mcp_authoring.py::TestResearchServerRegistersAuthoringTools::test_research_server_with_authoring_context_registers_exactly_the_ten_tools` â†’ `1 failed`: `AssertionError` â€” extra item in left (actual) set: `grant_post_mint_validation`. Same actual failure as the D3 prior observation; the independent expected set was stale, not the server.
    - Legitimacy check (observed, source read): `backend/src/rtb/mcp/verification.py:1195-1264` defines `grant_post_mint_validation` â€” description states it creates permission only: no native claim, reservation or execution; registered research-side at `backend/src/rtb/mcp/server.py:631` under `Capability.VERIFY_STRATEGY`. No trade/order-mutation capability introduced; structural-scan guard in `test_permissions.py` passed unchanged.
    - Minimal test fix (only edits in `backend/tests/test_mcp_authoring.py`): added `grant_post_mint_validation` to the independent explicit closed expected set `_KNOWN_RESEARCH_TOOL_NAMES` (NOT derived from actual server names); renamed the hand-kept count in the test name to `test_research_server_with_authoring_context_registers_the_expected_tool_set` (project rule against stale hand numbers). Equality assertion, audit-mode guards and fail-closed tests unchanged â€” no subset relaxation, no ignoring of unexpected tools.
    - GREEN (observed): `PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider backend/tests/test_mcp_authoring.py backend/tests/test_permissions.py` â†’ `177 passed in 43.71s` (default markers, non-Native; test fakes only, no real DB/MT5/compiler/MCP server launch).
    - Scoped lint: `./.venv/Scripts/python.exe -m ruff check backend/tests/test_mcp_authoring.py` â†’ `All checks passed!`.
    - Net scope: test-only, 1 file; no app source, no financial/gate changes, no Native/EA backtests, no Git writes. Prior D3 counts (881 PASS / 1 FAIL + 27 incomplete/timeouts) remain the standing full-suite observation; this correction does not overwrite them and no full-suite rerun was performed.
    - D3 append 2 (2026-10-21, bounded test-only correction of the 3 remaining legacy-fixture failures; observed evidence, no global green/PR-ready claim):
      - RED (observed, all three as expected): `PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider -m 'not mt5live and not real_terminal' backend/tests/test_one_session_research_flow.py::test_driver_honors_divergence_pause_without_pre_oos_confirmation backend/tests/test_one_session_research_flow.py::test_real_server_rebind_resolves_b_for_verification_and_refuses_stale_a backend/tests/test_one_session_research_flow.py::test_real_server_rebind_serializes_dispatch_and_keeps_prior_attempts_cross_campaign` â†’ `3 failed`. (1) `AttributeError: 'types.SimpleNamespace' object has no attribute 'stop_after_in_sample'` at `backend/src/rtb/orchestrator/driver.py:5314`; (2)/(3) fake `TypeError: <lambda>() got an unexpected keyword argument 'diagnostic'` â€” `ok: False` transport error, not a verdict change.
      - Legitimacy check (observed, source read): real `PipelineConfigs.stop_after_in_sample: bool = False` default (`backend/src/rtb/pipeline_config.py:106`); real `verify_smoke(..., *, design_id, evidence_sink=None, diagnostic: bool = False)` (`backend/src/rtb/flow/verification.py:1304`), called with the `diagnostic` keyword from the server smoke handler (`backend/src/rtb/mcp/verification.py:867`); real `verify_semantic(..., *, design_id)` takes no `diagnostic` (`flow/verification.py:1546`) â€” the semantic fakes were already correct. Failures are stale test fakes/fixture namespaces, same legacy SimpleNamespace pattern as the prior SC3 correction, not source defects.
      - Minimal fixture corrections (only edits in `backend/tests/test_one_session_research_flow.py`): (1) `configs` SimpleNamespace gains exact `stop_after_in_sample=False` matching the real default; divergence-precedence assertions (`OPERATOR_DECISION_REQUIRED`, incident id 7, per-state final state) untouched. (2)/(3) both `verify_smoke` fakes gain explicit `diagnostic=False` keyword matching the real signature (no `**kwargs` blanket); call-tracking tuples, stale-design refusal, rebind/current-binding and thread-serialization assertions unchanged; `verify_semantic` fakes and `ok` expectations untouched; no assertion deleted or weakened.
      - GREEN (observed): same 3-node focused command â†’ `3 passed in 3.01s`.
      - Whole module (observed): `PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider -m 'not mt5live and not real_terminal' backend/tests/test_one_session_research_flow.py` â†’ `37 passed in 6.67s` (under the 100s bound; no node chunking needed).
      - Scoped lint: `./.venv/Scripts/python.exe -m ruff check backend/tests/test_one_session_research_flow.py` â†’ `All checks passed!`.
      - Net scope: test-only, 1 file, 3 one-line fixture corrections; no app/EA logic, no Native/compiler/MT5/research runs, no network, no Git writes. This closes the 3 remaining failures of the D3 source-current coverage observation (2967 PASS / 3 FAIL); no full-suite rerun was performed, so no fresh global count is claimed.
- [x] D4 - DONE: seed72cd1f3e and six coherent units committed; atomic push confirmed all seven feature refs. Approved issue275; draft tracker276 and children277-282 confirmed with exact bases and one type label each. No force push, AI attribution, or Native continuation.
- [ ] D5 - MAIN MERGE BLOCKED/PENDING: global Ruff retains35 baseline diagnostics, review is outstanding and intermediate child trees were not individually executed. Feature refs are synchronized and tracked worktree clean. Six unrelated trackers and local runtime/cache/backups are deliberately preserved outside this delivery.

## Known blocker and evidence
`backend/tests/test_flow_bb_atr_own_close_observer.py` directly reads ignored `backend/var/missions/20261017-xauusd-h1-bb-atr-continuous-is-003/inputs/strategy-design.json` in two unguarded tests. A clean clone would fail; fix the fixture dependency before publication. Related new source configurations and sibling test modules must travel with their dependent tests.

EA result: EURUSD Model1 verification completed across 2022â€“2024 with 1,126 accepted pending stops (825 expired, 300 canceled, one filled). Actual input scale10000 and normal completion were verified from the original tester report and matched agent log. Wide declared entry geometry strongly supports sparse fills, not an early permanent stall. No blanket bug-free claim or economic approval. No semantic/mint/IS/optimization/Model4/OOS continuation occurred. Smoke failure1/30 remains historical; preparation mistakenly bound research30 into technical smoke instead of1. Do not rewrite that verdict or run another campaign.

## Committed chain and publication boundaries

Approved issue: https://github.com/ramtraderbook/RTB-MT5/issues/275. Tracker seed `72cd1f3e`; tracker branch `feat/h1-bb-atr-integration` retains the existing seven kernel-foundation commits.

| Unit | Commit | Branch | Diff lines |
|---|---|---|---|
| 1 | `806661f2` | `feat/h1-bb-atr-01-custody` | 7378 |
| 2 | `6b19c3bc` | `feat/h1-bb-atr-02-grants` | 1476 |
| 3 | `54bdcb30` | `feat/h1-bb-atr-03-catalogue` | 3335 |
| 4 | `9483ccd7` | `feat/h1-bb-atr-04-verification` | 6739 |
| 5 | `8c170f95` | `feat/h1-bb-atr-05-portability` | 2178 |

Closure documentation is the final child on `feat/xauusd-h1-bb-atr-kernel-support`, based on unit05. Several cohesive units exceed the advisory400-line budget; frozen source fixtures and shared control-plane integration were retained rather than code-golfed. This is a disclosed review-load risk, not a size-exception approval. PRs remain draft/review candidates; no main merge or global-green claim.

Two new test files had extra EOF blank lines detected by staged whitespace checking. Only EOF blank lines were removed, with byte-level newline preservation and AST equality asserted; staged whitespace check then passed. No EA source bytes changed.

## Published review chain

| Role | PR | Base | Head |
|---|---|---|---|
| Tracker | [#276](https://github.com/ramtraderbook/RTB-MT5/pull/276) | `main` | `feat/h1-bb-atr-integration` |
| Unit1 | [#277](https://github.com/ramtraderbook/RTB-MT5/pull/277) | `feat/h1-bb-atr-integration` | `feat/h1-bb-atr-01-custody` |
| Unit2 | [#278](https://github.com/ramtraderbook/RTB-MT5/pull/278) | `feat/h1-bb-atr-01-custody` | `feat/h1-bb-atr-02-grants` |
| Unit3 | [#279](https://github.com/ramtraderbook/RTB-MT5/pull/279) | `feat/h1-bb-atr-02-grants` | `feat/h1-bb-atr-03-catalogue` |
| Unit4 | [#280](https://github.com/ramtraderbook/RTB-MT5/pull/280) | `feat/h1-bb-atr-03-catalogue` | `feat/h1-bb-atr-04-verification` |
| Unit5 | [#281](https://github.com/ramtraderbook/RTB-MT5/pull/281) | `feat/h1-bb-atr-04-verification` | `feat/h1-bb-atr-05-portability` |
| Unit6 | [#282](https://github.com/ramtraderbook/RTB-MT5/pull/282) | `feat/h1-bb-atr-05-portability` | `feat/xauusd-h1-bb-atr-kernel-support` |

All PRs are DRAFT, with exactly one type label and nonclosing `Refs #275`. No protected size-exception label was inferred or applied. The operator-approved status:approved label belongs to issue275 only and is not a code-review verdict. Main remains unchanged. Runtime databases/profiles/tester outputs/backups and six unrelated task documents remain local and deliberately excluded.

## Final synchronization observation

Actual remote OID readback matched all seven local feature refs. Current branch upstream divergence0/0; tracked index/worktree clean. No backend/var database, EX5, tester output, backup or unrelated tracker entered the179-path delivered history. Both local main and origin/main remain69a62192. PR276 and PR282 read back OPEN/DRAFT; PR282 head82704b69 before this documentation-only completion commit. Main was not merged.
