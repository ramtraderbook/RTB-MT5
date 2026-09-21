# Production cold-start and XAUUSD pilot

## Objective
Prove that the real `python -m rtb.mcp` production entrypoint can start from a fresh campaign-free research database, expose public mission preparation/authorization, create exactly one authorized campaign, bind it, and—only after verification succeeds—run one fresh unattended XAUUSD H1 operational pilot under native authority.

## Problem
The published mission workflow can prepare a professional profile without creating a campaign, but the production MCP launcher currently requires an existing campaign before it serves the public mission tools that create that campaign. Existing connected stdio coverage launches a helper server and contains a stale machine-specific source path, so it does not prove the production cold-start route.

## Why
The operational objective is natural-language strategy instruction → generated MQL5 → native research workflow with minimal interaction, while preserving funnel-v1 economics, authority, safety, and write-once OOS constraints.

## Scope
- Correct the general production MCP cold-start composition path; no XAUUSD-specific production logic.
- Exercise the real `python -m rtb.mcp` module in subprocess coverage.
- Preserve bound-session behavior and all campaign/design authorization checks.
- Remove relevant machine-specific test source-path assumptions.
- If all implementation checks pass, execute exactly one fresh isolated XAUUSD H1 unattended mission/pilot using the user-specified fixed plan and budgets.
- Preserve all existing files, databases, evidence, services, and unrelated local work.

## Constraints
- No live trading or order/account mutation capability.
- No dummy campaign, direct SQL operational seeding, private coordinator proof, or test-helper substitution for the production entrypoint.
- No gate weakening, invented optimization parameters, automatic replacement campaign, historical campaign/job reuse, repeated OOS, commit, push, blanket restart, or global active-binding mutation.
- External MT5/compiler/tester boundaries may be simulated only in automated tests and must be labeled as simulated.
- The pilot uses a fresh isolated database/workspace and explicit pilot-local binding.
- Freeze tested source identity before pilot; do not change production code during the pilot.
- Economic rejection and insufficient evidence are terminal legitimate outcomes.

## TDD and verification
- Mode: strict regression-first TDD, explicitly required by the user.
- Runner: `./.venv/Scripts/python.exe -m pytest` from repository root.
- Lint gate: `./.venv/Scripts/python.exe -m ruff check` on changed Python surfaces, then repository-applicable gate.
- Full backend suite: once after the correction stabilizes.
- Native RDD switch: disabled/unmanaged for this session; ordinary repository verification applies.

## Tasks
- [x] **T1 — Reproduce the production cold-start gap (RED).** The real module subprocess exited 2 before production edits, naming all seven formerly required campaign-binding flags.
- [x] **T2 — Implement the smallest general unbound preparation correction (GREEN/REFACTOR).** Unbound research startup exposes native mission authority and binding while campaign-dependent actions remain registered-but-refused until the same open session binds; bound behavior and authorization checks remain intact.
- [x] **T3 — Complete production-entrypoint coverage.** The real stdio process now proves preview/authorization/replay/binding/source identity and mismatch refusal; focused fake-seam coverage proves invalid mission authority reaches neither reservation nor tester; stale machine-specific paths are removed.
- [x] **T4 — Verify and freeze the candidate.** Focused regressions and Ruff pass. The backend suite ran exactly once: 8124 passed, 14 deselected, one candidate-caused stale expectation failed; that test was updated to the new explicit unbound contract and its complete file now passes 26 tests plus Ruff. The frozen production/test candidate is HEAD `9baec8ddd5fbf3cc2992abd318ec15ae726079ee` plus diff SHA-256 `64d892d90079b9221a94c8a1bf7e41676f40429513fe3ea18b2b6672131aac18` across the seven listed files. No further production-code mutation is permitted during the pilot.
- [x] **T5 — Prepare the isolated pilot conditionally.** Prepared `20260918-xauusd-h1-daily-r2-mission-001` with an empty schema-v81 database and one campaign-free Model4 professional profile. Fresh Darwinex-Demo/XAUUSD coverage has no missing tradable minutes across all required windows, including 1,413,996 minutes for 2021-01-01 → 2025-01-01 and 86,420 minutes for OOS 2025-01-01 → 2025-04-01. Root `research.db` has no matching family, while the known prior isolated `-002` database truthfully reports one measured matching attempt; the new authority explicitly allows that rerun. Fixed-plan/funnel-v1 declarations, one-candidate limits, native mission budgets, source identity, and pilot-local binding path were validated before campaign admission. No campaign, job, candidate, design, binding, or OOS row exists yet.
- [x] **T6 — Execute and reconcile exactly one pilot.** One mission/campaign/design/candidate/job ran through public MCP authority. Authoring smoke passed with 82 trades, semantic verification covered 23,619 records, and minting produced code identity `8e133ea99138a31603e1fa4d8a0e12dc0c08778072ba34e009fe5086c2cb0ddc`. The owned driver reached `OPTIMIZED` and stopped deterministically: walk-forward fold index 3 (the fourth fold, 2023-05-28 → 2024-03-14) produced 9 trades against the required 10. Native output was `INCONCLUSIVE`, exit 4, `retry-will-not-help`. There were 15 Model1 reservations and one drive admission, but zero Model4, final-OOS, or retry reservations; `oos_results` is empty. No retry, reconcile, patch, or replacement campaign was attempted.
- [x] **T7 — Deliver consolidated evidence.** Final evidence is `backend/var/pilots/20260918-xauusd-h1-daily-r2-mission-001/evidence/24-consolidated-final.json`; consolidated Engram is **#8528**. They record exact source/mission/campaign/request/design/candidate/job/profile identities, all dispatch counts, twelve real Model1 measurement summaries, timing, point-in-time cleanup, URLs, real/simulated boundaries, and bounded caveats. A pre-existing mission integration defect was exposed: deterministic exit-4 insufficient evidence is projected as `NEEDS_DECISION / technical_execution_failure` instead of terminal `INSUFFICIENT_EVIDENCE`; it is outside the frozen MCP cold-start diff and has no safe exact public recovery.

## Acceptance criteria
1. A fresh campaign-free database can launch through the real production module and reach public mission preview/authorization.
2. Authorized admission creates exactly one campaign; replay creates no additional campaign, job, or reservation.
3. Campaign-dependent actions cannot execute before a valid bind and refuse mismatched bindings.
4. Missing/invalid mission authority cannot dispatch tester work.
5. Existing bound research startup/session behavior remains compatible.
6. Subprocess imports are proven to come from the tested checkout/candidate.
7. Automated tests clearly identify simulated MT5/compiler/tester boundaries.
8. The pilot runs only after all correction checks pass, with the exact persisted native budgets and no code mutation after source freeze.
9. The pilot performs no trade/account/order mutation and consumes final OOS at most once.

## Progress
- Current repository revision verified as `9baec8ddd5fbf3cc2992abd318ec15ae726079ee`, matching the published reference.
- Existing unrelated tracked and untracked work was observed and must remain untouched.
- Read-only exploration confirmed the circular cold-start requirement in `backend/src/rtb/mcp/__main__.py` and helper-only connected stdio coverage with a stale hardcoded worktree path.
- T1 RED was observed before production edits: the real module subprocess exited 2 because research startup required `--campaign-id, --symbol, --period, --from-date, --to-date, --min-trades, --staging-root`.
- The stabilized correction passes 95 focused tests plus Ruff and independent verification now reports T1–T3 complete.
- Register-and-refuse is intentional: the MCP tool table remains stable while every campaign-dependent handler is side-effect-free refused until `bind_campaign` publishes the complete session.
- The real subprocess uses an explicit temporary binding path and proves the checkout-global binding bytes and timestamp remain unchanged.
- Pilot prefix: `backend/var/pilots/20260918-xauusd-h1-daily-r2-mission-001/`. The first profile-only doctor attempt failed before DB connection because the pipeline file was not directly under a directory named `config`; the supported isolated layout was adopted under the pilot prefix and the rerun completed. That failed attempt launched no terminal and mutated no database state.
- Profile-only preparation created profile id `1`, SHA-256 `09e31ed9c3577f362d77e1a75465b0f98bdbf74ea674de986bf747ed8b258a0f`, with observed Darwinex-Demo data, USD account currency, terminal build 6182, verified XAUUSD contract fields, and complete required real-tick coverage. Doctor's remaining blocker is expected before mission authorization: no campaign is bound yet.
- Prior-family evidence is deliberately split: root `research.db` mode-ro reports zero matching attempts, but prior isolated pilot `20260916-xauusd-h1-daily-r2-002/pilot.db` mode-ro reports one measured matching attempt. The user explicitly authorized this one rerun and the frozen mission policy is `prior_family_policy=allow`.
- Independent read-only verification found no admission-harness blockers. Production source remained frozen; the public bind created only the pilot-local binding.
- Operational identities: mission `mission-92489c31ede144f3b8009578815cd5c0`; request `b645dc7f2c2f4d64b73f47a9acbbebd2`; campaign/design/candidate `20260918-xauusd-h1-daily-r2-mission-001`; job `27c198f4bceb484292aecce961d52cee`.
- Candidate transitions: `GENERATED → COMPILED → SMOKE_TEST_PASSED → BACKTESTED → OPTIMIZED`. Full in-sample: 82 trades / 164 deals, net +326.06, PF 1.12, max DD 537.02 / 5.28%, return/DD 0.607, stagnation 580.3 days.
- Stop: walk-forward fold index 3 (fourth fold) had 9 trades versus minimum 10. Native outcome `INCONCLUSIVE`, exit 4, `retry-will-not-help`; zero Model4 and zero final OOS execution.
- Newly exposed pre-existing defect: the mission boundary treats every failed operator job as technical failure before interpreting deterministic inconclusive semantics, yielding `NEEDS_DECISION / technical_execution_failure` instead of `INSUFFICIENT_EVIDENCE`. The changed MCP files did not cause it, and immutable drive binding leaves no safe exact public recovery.
- Point-in-time cleanup: controller PID 108604 absent, owner PID 113600 absent, no `terminal64.exe`. Profile capture took 596.110415 s; mission authorization through authoring verification 26.696936 s; owned drive 174.890895 s.
- Reports and frontend were live with HTTP 200 at `http://127.0.0.1:8010/reports/index.html` and `http://localhost:5183`. Root active binding remained at SHA-256 `83bdac2df6911bd70bb36e233b182b69285021bc548734e2cec27daa43f54751`, but its earlier test-caused corruption remains unresolved because no exact pre-incident content was recoverable.

## Verification evidence
- RED: `test_real_module_cold_start_without_campaign_is_currently_refused` failed with exit 2 and the complete missing-binding flag list above.
- Focused GREEN: `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_mcp_launcher.py backend/tests/test_mcp_main.py backend/tests/test_unattended_mission_stdio.py` → 95 passed, one external deprecation warning.
- Ruff over changed MCP/test surfaces → passed.
- Independent verifier: complete for T1–T3.
- Parent spot check: production stdio lifecycle plus missing/mismatched mission tester-refusal tests → 2 passed, one external deprecation warning.
- Simulated/not exercised: professional capture fixture, compiler, tester, MT5, terminal launch, Model4, and OOS.
- Full backend suite, run once: 8124 passed, 14 deselected, 1 failed (`test_a_research_terminal_still_refuses_when_nothing_supplies_a_flag`) because the old assertion contradicted the newly authorized unbound startup contract; no live/real-terminal tests were selected.
- Targeted correction proof: `backend/tests/test_mcp_active_binding.py` → 26 passed; Ruff passed. The full suite was not repeated.
- Frozen identity: HEAD `9baec8ddd5fbf3cc2992abd318ec15ae726079ee`; candidate binary diff SHA-256 `64d892d90079b9221a94c8a1bf7e41676f40429513fe3ea18b2b6672131aac18`.
- Frozen file SHA-256 values: `__main__.py` `87ab36e493f688bf0fd88b45fffb90c0db87bbc309cfa7d5e49dc731dd0e313c`; `server.py` `78f49b74fe0905bd8fa1b970c868712baba5ea7c493da37fc9eb986ebc9fb6ef`; `research_workflow.py` `1508cc7d6881d0b90edaac891d102fdeb538e6cbbbe579d0f46cb5dea7bc3f61`; `test_mcp_active_binding.py` `1388831357d5d30bf01fa3903fac6d8adbef5078e905be5256745ae8df384818`; `test_mcp_launcher.py` `e339905972e6c98de1ff1b6486147a7404dc1f87f3ccdee17e0eb7bbd6b8194b`; `test_mcp_main.py` `9e2b5629516266eec77fefa10d4bb965e8b36af98b6a49639d253faced0e5b47`; `test_unattended_mission_stdio.py` `1ba7f85a7d076aaeb2a8bd54c520e3ec94ca6f5a94c31f0e75025bbb3753c42a`.

## Follow-up corrections — mission outcome and active binding

### Authorization and boundaries
- Scoped implementation is authorized for the pre-existing exit-4 mission-classification defect and test isolation around `config/active-research.json`.
- Preserve the completed pilot, its database, reports, and evidence byte-for-byte.
- No campaign, MT5, Model4, OOS, service restart, commit, push, threshold change, strategy change, or pipeline redesign.
- Strict TDD: reproduce the real controlled-subprocess exit-4 route before production edits; then focused GREEN/REFACTOR, lint/type checks, frontend/API contract checks, and one backend-suite run after stabilization.
- Global binding recovery requires exact trustworthy pre-incident bytes. If none exist, complete code/test work first and request one explicit operator campaign decision.

### Tasks
- [x] **F1 — Reinspect current contracts and recovery evidence.** Mapped supervisor/job/mission/public presentation behavior and searched for an exact pre-incident binding source without relying on earlier conclusions.
- [x] **F2 — Add the real exit-4 regression (RED).** A controlled subprocess emitted the canonical native `INCONCLUSIVE` document and exited 4; production supervision persisted `failed`/4 and the public MCP path reproduced the incorrect `NEEDS_DECISION` result before source edits.
- [x] **F3 — Correct native outcome classification (GREEN/REFACTOR).** The process remains failed while exact mission/campaign/candidate/job-bound canonical evidence derives terminal `INSUFFICIENT_EVIDENCE`; malformed, contradictory, mismatched, refusal, lost, and genuine technical evidence fail closed, while rejection and strict approval retain distinct paths.
- [x] **F4 — Keep API/frontend presentation consistent.** Operator-job API/read-model/filter and React presentation now expose `insufficient_evidence` separately while execution remains visibly failed and OOS summaries remain OOS-only.
- [x] **F5 — Harden active-binding test isolation.** Every real MCP subprocess names a temporary binding path; the autouse fixture asserts the checkout-global file's presence/absence, bytes, and overwrite-relevant metadata are unchanged after every test; helper tests cover existing and absent files.
- [x] **F6 — Verify the stabilized candidate.** Independent focused verification passed (224 backend tests; 138 frontend tests plus build; Ruff, configured Pyright, and diff check). The backend suite ran exactly once: 8,134 passed, 14 deselected, then four candidate-caused teardown errors exposed a `Path.stat` monkeypatch collision in the new guard. The guard now uses `os.stat`; its regression, all five affected recovery cases, and the complete focused candidate suite passed. The full suite was not rerun.
- [x] **F7 — Resolve or explicitly defer operational binding recovery.** No verified pre-incident bytes exist. The operator explicitly chose **Dejar pendiente**, so `config/active-research.json` remains unchanged at the known synthetic test binding and recovery is recorded as intentionally pending. Consolidated Engram observation `#8531` preserves the correction evidence.

### Current findings
- Current global binding bytes remain the synthetic test campaign `20260101-eurusd-h1-stdio-mission-001`, SHA-256 `83bdac2df6911bd70bb36e233b182b69285021bc548734e2cec27daa43f54751`, 232 bytes. They are preserved pending evidence-backed recovery.
- Native exit 4 remains operator job `failed`, as required. Exact canonical `INCONCLUSIVE` evidence now projects mission `INSUFFICIENT_EVIDENCE` and preserves the native failure detail; execution failure, refusal/lost, economic rejection, active work, and approval remain distinct.
- Focused outcome checks passed: 110 backend tests and Ruff; focused frontend API/page checks passed 138 tests before the final backend-only binding tightening.
- Focused binding-isolation checks passed: 177 backend tests, 3 deselected live-gated tests, and Ruff. The global binding hash remained `83bdac2df6911bd70bb36e233b182b69285021bc548734e2cec27daa43f54751`.
- No trustworthy exact pre-incident active-binding backup has been identified. Database backups are not binding-file backups and cannot authorize a campaign choice.
- Final verified identity before binding recovery: HEAD `9baec8ddd5fbf3cc2992abd318ec15ae726079ee`; candidate-scoped diff SHA-256 `68885205abfb87d9ca9bff6ed93f14e18f3c7888be66a5d0c181be9412c22a75`; binding-guard correction diff SHA-256 `8f5d59d4510c000718ade7917608b013da6d1b64e5010799b5877802f5037183`.

## Next step
No further action is authorized. If the operator later chooses an existing campaign, restore the binding through the sanctioned binding authority and verify the resulting bytes without launching a campaign or MT5. Until then, preserve the current file and its recorded SHA-256 exactly.
