# Unify the default technical smoke minimum

Status: S1–S3 complete for the scoped code-only default change. Two pre-existing adjacent test failures remain documented. No native execution authorized.

## Objective
Use a default minimum of one trade for mechanical smoke verification through future MCP research bindings, matching the existing orchestrator smoke default. Preserve independent research/sample criteria and semantic requirements.

## Authorization and boundaries
The user explicitly answered `si` to this change, without changing the EA, reinterpreting the historical 6/30 failure, or running MT5. Existing explicit thresholds, active bindings, missions and historical evidence remain unchanged. Zero trades still fails. One trade establishes only this mechanical count criterion, not semantic verification, sufficient research evidence or pipeline approval.

No SDK/native calls, compilation, Doctor, API launches, operational database opens, campaigns, semantic/mint/driver execution, Model4, OOS, staging, publication or process control. Offline fake-boundary unit tests are permitted. No commits without an explicit user request; no commit is claimed for this work.

## Exploration and scope
- `backend/src/rtb/research_binding.py`: `DEFAULT_MIN_TRADES` is a technical smoke default consumed by `binding_for_campaign`; HTTP and developer bind paths omit an override and inherit it.
- `backend/src/rtb/orchestrator/models.py`: `SmokeConfig.min_smoke_trades` already defaults to 1.
- `config/pipeline-gbpjpy-h1-r2-breakout.json`: smoke already explicitly uses 1; other stage thresholds remain independent.
- MCP explicit flags/file values and live-session rebinds preserve explicitly selected thresholds. Full/compact mission preparation requires authored bind arguments and has no implicit 30 to change.
- Existing `config/active-research.json` explicitly selects 30 and must not be silently rewritten.

Allowed implementation surfaces:
- `backend/src/rtb/research_binding.py`
- `backend/tests/test_mcp_active_binding.py`

Documentation belongs in the changed default's docstring. If another required surface is demonstrated, the parent maps it before authorizing any write. No general policy/status framework.

## Work routing and review size
Route: delegated direct. A read-only explorer mapped the multi-file dependency; one bounded writer implements source/tests with observed RED then GREEN, and a separate verifier runs selected offline checks. Parent performs one structural readback. Forecast: under 150 authored diff lines excluding this tracking file. Delivery strategy: ask-on-risk, no PR/push requested. Existing unrelated dirty work stays untouched. Source and test surfaces were tracked-clean before this change; branch `feat/xauusd-h1-bb-atr-kernel-support`, HEAD `0b57f5835f035190cc009a534fb201221cc806ff`.

## Tasks
- [x] S1 — Implement the mechanical default and focused regressions, with a clear docstring. Verify default 1 agrees with the orchestrator; explicit 30 stays 30; invalid nonpositive thresholds refuse; zero-trade/one-trade fake-boundary behavior and separate research/semantic criteria remain unchanged. Route: one bounded writer; completed with observed RED/GREEN and independent proof that both adjacent failures predate this default-only change.
- [x] S2 — Independently verify focused offline tests, lint, scoped diff and selected protected-file preservation. Obtain native read-only ASSESS; if unavailable, follow high-risk independent verification without starting RDD or repairing repository inventory. Route: verifier; complete, with two explicitly retained pre-existing test failures and no global-GREEN claim.
- [x] S3 — Close the recorded evidence and distinguish future default behavior from unchanged existing authority. Full EA pipeline readiness stays pending; no native run or historical acceptance is implied. Route: parent synthesis; completed with local/memory/todo reconciliation and explicit remaining limits.

## Verification and preservation
Use `.venv/Scripts/python.exe -B`, disable bytecode and pytest cache, exclude `mt5live` and `real_terminal`. Use fake compiler/tester/process boundaries only. Run the focused binding module first for observed RED/GREEN, then selected adjacent MCP/adapter/front/pipeline/audit/robustness modules if present. Do not run full suites or global untracked inventory. Ruff check applies to changed Python files, not format.

Capture before/after hashes of the exact changed and protected paths, including the frozen EA/declaration, kernel headers, existing active binding, canonical pipeline config, semantic/mint predicates and current case002 independent postflight. No operational DB opens are necessary. Do not claim global clean/GREEN or all SQLite-sidecar immutability.

## Exact protected evidence locator
The current case is ONLY `backend/var/missions/20261017-xauusd-h1-bb-atr-continuous-is-002/`, not the position-probe or r2-002 families. Preserve its `evidence/frozen-ci1-input-hashes.json`, `evidence/independent-postflight.json`, and `inputs/strategy-design.json`. Identify the five pinned kernel source paths from that exact manifest (ROOT/key resolver); no unrelated case discovery is required. The frozen EA is `config/research-20261017-xauusd-h1-bb-atr-quote-causality/strategy.mq5`; canonical declaration is `config/strategy-20261014-xauusd-h1-bb-atr-001.json`. This resolves an engineering locator omitted from the first writer dispatch, before any source write or test.

## Evidence
- Parent scoped git check: source/test tracked-clean; no prior feature task file existed.
- S1 RED: focused binding module 1 failed / 34 passed, actual default30 versus expected1. GREEN: 37 passed / 2.58s; fake zeroFAIL/onePASS, explicit30 roundtrip and invalid adapter thresholds covered.
- Adjacent 8-module command: 316 passed, 2 failed, 1 deselected / 61.79s. Both failures are in `test_one_session_research_flow.py`, nodes `test_real_server_rebind_resolves_b_for_verification_and_refuses_stale_a` and `test_real_server_rebind_serializes_dispatch_and_keeps_prior_attempts_cross_campaign`; unexpected `diagnostic` keyword in a fake callable reported. S2 subsequently proved both failures occur with the exact pre-change binding source as well; no out-of-scope correction applied.
- Ruff on two changed files and scoped whitespace PASS. Source +6/-6, tests +69/-0 = 81 authored diff lines.
- Source SHA before 8ee9a60d44fe5d5c9a5b434a41be2dd875ddba58ad3ffc8340d451b25f94d2db; after 49d394cd74bacbc8825d2e1479c747643969c2f367f63527b798c244363276f3. Test SHA before a7d7a165649e8b9af428a0a21ff5f51b93563b2f96b16c34e5a21d5111293042; after 752b7cc01b2715b75d82917a080c45aa3e5b1d7f4c7f833bc0f3f2d1db688079.
- Fifteen selected protected hashes matched before/after, including EA6c6a, declaration51c7, active-bindingcc27, pipeline3960, semantics3286, minting812f, generationd8fd, case002 manifest9e0b/postflightb9bf/design4ab8 and five kernel headers. Full map retained in writer result.
- ASSESS: unassessable; deterministic 8MiB untracked-inventory limit, 316876 entries. RDD off; native plan requires independent verifier, treated high risk. No review START, cleanup or global inventory repair.
- S2 independent focused command: 37 passed / 1.88s. Same eight-module command: 316 passed, 2 failed, 1 deselected / 60.84s; no warnings/skips. The deselected test is an explicitly native test at `test_orchestrator_driver_front.py:885`.
- Differential control: same two one-session nodes fail with both current default1 source (8.29s) and exact original default30 source (8.24s), same fake-lambda `TypeError` for unexpected `diagnostic`, surfaced through `mcp/verification.py:697`; test assertions at lines897/1009, incompatible fakes886/989. These are pre-existing relative to this change, retained as follow-ups, not silently fixed or hidden.
- Baseline source was obtained by read-only `git show HEAD:backend/src/rtb/research_binding.py`. First inline diagnostic command stopped at a quoting SyntaxError before tests; a subsequent exact-byte assertion stopped because Git emitted LF whereas the original worktree used CRLF. Reconstructing CRLF matched the recorded original SHA8ee9... exactly before baseline execution. Both setup failures are recorded; no file restore/index/worktree changes occurred. The complete original module was then loaded only in a separate test process before pytest/tests.
- Independent Ruff with `--no-cache`, scoped diff/whitespace and all15 protected hashes PASS. All23 selected files (including six adjacent runtime/test leaves and both changed files) remained unchanged throughout verification. Existing active binding still30; canonical pipeline smoke1 and research30/fold10 unchanged; semantic distinct-bar floor2 unchanged.
- Parent structural spot-check reran the reported scoped `git diff --check`/numstat and read the complete bounded 81-line source/test diff: PASS. Production leaf remains stdlib-only; fake tests invoke the actual adapter without native execution.
- Commits: none; explicit user request required.

## Next step
No implementation task remains in this bounded feature. Future bindings with an omitted threshold now default to1; existing explicit30 configs/missions and the historical6/30 failure remain unchanged. A subsequent EA verification requires an explicitly prepared new configuration and applicable fresh execution authorization; neither is created here. Full EA pipeline readiness is still pending. The two unrelated mock-signature failures are documented follow-ups, not authorized extra edits.
