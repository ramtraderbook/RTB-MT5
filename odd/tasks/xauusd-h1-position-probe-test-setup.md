# Complete source-only position probe test setup

Status: complete for authorized source-only test setup; NS1/NS2/NS3 checked. Native compilation/execution were unverified and unauthorized at that historical NS closeout.

Later checkpoints: `odd/tasks/xauusd-h1-position-probe-native.md` records bounded capture (310 source checks) and the historical CLOSE_ONLY native open/manual close followed by pytest JSON FAIL. Separately authorized `odd/tasks/xauusd-h1-position-probe-json-management.md` then corrected the JSON boundary (315 source checks) and ran ONE MANAGEMENT/RR6: actual native pytest1PASS and independently corroborated broker BE/trailing/manual close, with documented identity limitations. New1of1 budget consumed. Original-EA/full-pipeline acceptance remains unverified; old CLOSE FAIL and unexecuted later assertions are preserved. Source295/310/315 are never substituted for native evidence.

## Scope and acceptance

The user asks to finish the remaining EA preparation. This unit completes the existing probe test adapter in code, not a campaign or native run. Preserve the original BBATR EA, current production kernel, nine parameters, USD50 nominal initial risk, independent pending orders, min30 and reserved OOS. The separate one-long/0.01-lot fixture is not original-EA entry, sizing, short-side or economic validation.

Previous feature `odd/tasks/xauusd-h1-position-management-probe.md` is complete for source only: independent233 passed/1 native deselected, Ruff/diff and preservation passed. All old native grants are expired. This request does not supply a fresh native window/budget/expiry. Do not invoke MT5 SDK, MetaEditor/compiler, Doctor/profile, tester/backtest, mission/campaign/driver, semantic/mint, OOS, trading, publication or commit. No operational run configuration or authority artifact is to be created.

## Tasks

- [x] NS1 — Implemented canonical/current and copied-workspace version checks, explicit single-run mode/reward selection, mode-specific truthful evidence status and companion regressions. Observed RED23 failed/233 passed/1 native deselected against original adapter; GREEN277 passed/1 native deselected, changed-Python Ruff and scoped diff checks passed. Scoped source/test churn304 lines versus HEAD including8 pre-existing source-class lines; NS1 contributes296. Independent verification is NS2; no native claims or commit.
- [x] NS2 — Independent review found one source-derived partial-path classification defect despite277 GREEN checks. Added real-parser regression RED1 failed/294 passed→corrected GREEN295 passed/1 native deselected. Fresh independent re-review SOURCE-ONLY PASS:295 passed/1 deselected in2.11s, Ruff/diff and all protected pins plus Q24/P23/C16 preserved; source class/default/native safeguards retained.
- [x] NS3 — Recorded final two identities, independent330-line scope (322 new), code-only source outcomes and all unrun native/EA/economic checks. No new native evidence, grant, config, commit or readiness claim. Fresh bounded native authorization remains a human decision.

## Authorized source surfaces

- `backend/tests/test_flow_post_fill_bracket_live.py` — configuration/version/evidence adapter and gated call wiring; preserve TestPostFillBracketProbeSource and safety opt-ins.
- `backend/tests/test_flow_post_fill_bracket_live_config.py` — new deterministic companion unit tests, with no native execution.

No fixture, production code, original strategy, old mission helper/config, journal or frozen input changes. Parent owns this task document/mirror. One bounded writer; independent command verification. Aim at <=350 added/deleted source/test lines in this cohesive two-file unit; report material expansion before writing it. No framework, second pipeline, run loops or retries.

## Read-only mapping

`test_flow_post_fill_bracket_live.py:31,78,190` pins1.10.0 while current StrategyContext declares1.15.0. Reuse existing test-side `tests.conftest.read_kernel_version` and public `rtb.flow.verification.read_workspace_kernel_version`; do not maintain another literal/parser or stop checking copied kernel identity.

The existing gated test has exactly one run_backtest call, selecting only InpDiagnosticMode=true. Fixture already supports BRACKET_ONLY/CLOSE_ONLY/MANAGEMENT and explicit reward multiple. New mode selection must remain explicit and single-run; default dictionary unchanged. MANAGEMENT requires explicit finite-positive reward input, never inferred/widened to manufacture coverage. Numeric enum source binding may be deterministically checked; native .set consumption remains unverified until a separately authorized run.

The existing evidence success chain and forbidden-outcome rule are BRACKET_ONLY-specific: CLOSE_ONLY/MANAGEMENT cannot pass even after successful behavior. Preserve common kernel event order and failures; distinguish terminal result fields, not event names alone. Management success needs correctly ordered unique BE/trail milestones and terminal flags plus verified-close outcome; missing/contradictory/duplicate/error records never PASS. Honest partial/unobserved outcomes are INCOMPLETE, never success. Preserve BRACKET_ONLY readback/TP checks and never apply its final readback tail to nondefault modes. Do not claim independent order/SL reconciliation from self-reported fixture telemetry.

Keep real-terminal markers, opt-in, required nonexisting evidence path, terminal/registry/approval setup, existing fixed dates/model1, attribution and log bounds unchanged. Add selected mode/inputs to future evidence projection only inside the existing gated test. No actual native evidence file is produced now. All existing probe control-flow/source tests must continue to pass.

## Baseline identities

- Existing live module: `7f68ce425508e0362bb330409f1f4d0de40bd07c7393d54666c0070e8ffb1b24`.
- Fixture unchanged: `fdd382988f599377d5a40d8f49abf3a84e9a0c649024642c62904286385f2e23`.
- Existing management tests unchanged: `09dd7d281a0a87e4cb23301b59d4de0f9a5e78a2cd0b887d0c68d980e0a8666c`.
- Production kernel unchanged: `59403bfdef291e72edbd3c8d1c29f84e5bc2764d774d8c68620a0d60cb2359d2`.
- StrategyContext unchanged: `59d8fd99df0f111d9fa7c1f289d9a0a55f0dd2cbefdc542c9cdcf0ad49a108c6`.
- Existing post-fill kernel tests unchanged: `1192c3e23bd92d998d0eb693f1f00980efa0bc8bbe012f8dbbb8552d3f8af4ad`.
- Observational EA36339, canonical EAc6f8, corrected design4ab8, Q mission-local pipeline3306 and old Q24/P23/C16 manifests remain unchanged; exact paths/pins in prior task document.

## Verification and unresolved boundaries

Run pinned interpreter with -B and pytest -p no:cacheprovider -q; companion tests plus the six-module prior233 selection, default native exclusions and no environment opt-ins. Ruff check changed Python files, not format. Source checks can use synthetic diagnostic records, isolated environment dictionaries and temporary files; never initialize SDK or call real compile/backtest.

Deterministic checks are applicable, so source behavior is test-first. They do not establish native MQL syntax, enum .set consumption, actual price crossings, bracket/close/BE/trailing execution, short-side behavior or original-EA acceptance. No promise of all paths being observable. Full suite/global mutation inventory not claimed; unrelated untracked inventory previously exceeded assessment limits and is not cleanup authority. RDD is off; follow self-check plus independent verification. No commit requested, so no staging/commit/push.

## NS1 source evidence

Writer observed original-adapter RED23 failed/233 passed/1 native deselected before implementation; final seven-module selection277 passed/1 deselected. Adverse tests include explicit modes and invalid rewards, current-version real-parser failures/mismatch, ordered chains, duplicate/missing milestones, contradictory flags, partial outcomes and failure precedence. Ruff and scoped git diff --check passed. This is deterministic Python/source evidence only.

Live module SHA256 `340e496870c9345e1153c6144317e15985c2b040b6dd589f3d90c27999b4fa6d`; new184-line companion SHA256 `b02c9f53fe4924a819bd657085b294cc1b009684b9821fa70bf29bf03355a32c`. Protected fixture/management tests/kernel/StrategyContext/old post-fill tests rehashed unchanged by writer. Original EA/design/pipeline and frozen old manifests still require NS2 independent preservation readback. Native enum consumption, actual execution and independent SL/order reconciliation remain unproven.

## Corrected final verification

Initial NS2 freshly observed277 passed/1 native deselected/Ruff/diff/preservation, but found that the unchanged fixture can report actual_bracket_unreachable, then READY, then natural flat_unobserved_close with flags0/0. The classifier incorrectly reported FAILED instead of INCOMPLETE for that exact legitimate partial path. Do not invent a ready-absent path: the fixture emits READY.

A bounded two-file correction added18 real-parser cases. Observed RED1 failed/294 passed/1 native deselected against the faulty adapter; GREEN295 passed/1 native deselected afterward. The exact ordered partial path now yields INCOMPLETE, never PASS; wrong/missing/duplicate/out-of-order fields/events, contradictory flags or a hard failure remain FAILED. Both successful management milestones and a successful terminal still remain required for PASS. No fixture or kernel edit.

Fresh independent final re-review observed295 passed/1 deselected in2.11s, changed-file Ruff and scoped git diff --check passed. It inspected actual version-helper roots, real-parser classification, explicit finite-positive RR, XAUUSD/H1 market/period compatibility, source-class text, original BRACKET_ONLY dictionary/readback math, June1→2/model1, evidence-path refusal, approval/registry/opt-ins, log attribution and one gated backtest call. Milestones remain fixture-self-reported rather than independent SL/order reconciliation.

Final source identities:
- Live module: `40ffc0913679317aca6c40f47c0396adb18362860be7dadd3920ff7b48e89dd7`.
- Companion: `9a0d19c5e9698263ca132baebec5da7e0e9ee5862a22ca9283c7eb9d39c2ce1b` (207 lines).

Independent reconstruction matched both pre-correction identities and prior7f68 baseline, confirming preserved source-class text. Its observed final scope is330 lines (123 tracked live-module additions/deletions plus207 new companion lines), including8 pre-existing source-class lines;322 belong to this feature. Its hash-checked reconstructed correction counts32 changed/26 net lines, superseding the writer's reported34/28 estimate. No work-unit commit was requested/made.

All supplied fixture fdd382, management-test09dd, kernel5940, Context59d8, post-fill-test1192, original EAs36339/c6f8, design4ab8 and Q mission-local pipeline3306 identities freshly matched. Old frozen Q24/24, P23/23 and C16/16 manifests matched. This is bounded preservation, not a global dirty-tree inventory or full-suite GREEN.

ASSESS remained unassessable because316,866 unrelated untracked entries exceeded8MiB; RDD off therefore followed writer self-check plus independent verification. Nothing was cleaned/staged/reset to bypass that limit.

Parent spot-check confirmed the gated adapter still has one run_backtest call with model1, fixed market/period/date constants and explicit selected inputs; the existing runner's default timeout is300 seconds (`backtest.py:1135`). No invocation occurred. These facts may support a future bounded request but are not execution authority.

## Remaining native and EA boundary

Native compilation, .set enum consumption, actual fill/close/BE/trailing crossings, independent SL/order readback, short positions, original-EA semantic/mint/pipeline and economic/library acceptance are NOT proven. Full suite was not run. No Model4, OOS, profile capture, campaign, driver or trading was invoked or authorized. The original EA still has no filled-position acceptance from the historical Q1 run; a successful separate probe would not automatically close that gap.

The previously deferred test version/input/adjudication blockers are now resolved in SOURCE. Do not keep describing the1.10 literal as a current unresolved source blocker. A future native plan must still declare its exact selected scenario/reward/window/budgets/expiry and get fresh human authority; every old grant stays expired. No actual native mission/config/evidence artifact or RR choice was created here.
