# Validate the isolated position probe natively

Historical NP transaction: NP1 and NP4 completed; NP2 native long open/manual close independently observed but pytest exit1 remains FAIL. NP3 was NEVER admitted under this stopped authority, and its unused slot was not reused.

Later, separately authorized work in `odd/tasks/xauusd-h1-position-probe-json-management.md` corrected the JSON comparison (315 source tests) and executed ONE fresh MANAGEMENT/RR6 trial: native pytest1PASS, broker-confirmed BE/trailing/manual close on one0.01-lot long. Independent verdict PASS_WITH_IDENTITY_LIMITATIONS; new1of1 budget consumed. This fulfills the management-observation goal, not a replay/approval of historical NP2/NP3, original EA or full pipeline. Old FAIL and unexecuted later assertions remain unchanged.

## Historical NP human authority and fixed deadline

The user explicitly answered yes to native compilation and up to two Model1 probe executions, at most300 seconds per tester execution, within90 minutes INCLUDING preparation. Cases: CLOSE_ONLY, then MANAGEMENT with explicit probe-only RR6; XAUUSD/H1, one0.01-lot long, existing test dates2023-06-01 to2023-06-02. No original-EA/risk/min30 change, Model4, OOS, campaign, driver, semantic/mint, demo/live trading, publication or commit. All previous grants remain expired and unrelated.

First clock observation while processing this approval:2026-10-17T00:20:22.137550Z. The exact human-click timestamp is unavailable and is not invented. Enforce a conservative fixed expiry **2026-10-17T01:49:00Z**, earlier than90 minutes after that observation; preparation never restarts the clock. Admit a case only with at least660 seconds left, and bound its own newly created owned pytest tree to600 seconds. Compiler default120/tester300/report wait45 and owned cleanup must fit that envelope. A timeout/uncertain dispatch consumes its planned slot and stops work. No PID-discovered signalling, foreign-process killing, replay or retry.

At most one existing gated test invocation per planned case, two in total. Stop on a genuine fault, ownership/custody failure, missing/unverifiable evidence, nonzero result or expiry; do not seek activity by rerunning. MANAGEMENT occurs only after independently checked CLOSE_ONLY PASS and safe remaining admission. A legitimate partial/unobserved result is not success and is not automatic permission for another execution. No expectation of30 trades; original min30 remains unchanged and is not this fixture's coverage objective.

## Tasks

- [x] NP1 — Completed: bounded test-only capture correction RED13→GREEN310/1 native deselected/Ruff/diff, independently verified. Four passive JSON inputs frozen with faithful human-question/si transcription and fixed01:49UTC expiry. Independent technical gate at01:04:13.2392236UTC: PASS_READY_ONE_CLOSE_WITH_INDEPENDENT_POSTFLIGHT_GATE;20sourcepins/Q24P23C16/no target processes/no case artifacts or markers/0of2 used. Strict independent raw/report/owned-tree postflight remains mandatory; source capture does not prove closure. No native work occurred during NP1.
- [ ] NP2 — STOP after EXACTLY ONE invocation2026-10-17T01:09:51.773519Z–01:10:09.579602Z;17.806s owned wall time, one Model1 actual0.042s. Compile0errors/3sign-mismatchwarnings; native report1trade/2deals and preliminary explicit long0.01 open/manual-close evidence. Pytest exit1 at live.py:377 JSON round-trip comparison despite evidence.json statusPASS. Independently PROVEN sole mismatch: $.capture.logs[0].before_identity is a native tuple but a JSON list; JSON-normalized native dictionary equals saved JSON exactly. This is a test capture-metadata boundary defect, not a demonstrated close/kernel/EA defect. Later assertions were not executed; historical pytest remains FAIL. Case slot consumed; no retry/source correction performed.
- [x] NP3 — Superseded goal covered by separately authorized JM3/JM4: one fresh MANAGEMENT/RR6 native1PASS with independent broker BE/trailing/manual-close corroboration and explicit identity limitations. Historical NP3 was NOT ADMITTED after NP2 nonzero; no MANAGEMENT occurred under this old transaction and its unused slot remains unused, never retry permission.
- [x] NP4 — Completed independent read-only reconciliation: NATIVE_PATH_PASS_OBSERVED_LONG_CLOSE / HARNESS_SERIALIZATION_FAIL / STOP. Verified complete10896-byte raw delta/exact unique staged-expert start+finish/no overlap/six real1.15records; native explicit buy0.01@1962.99 then market-sell closing position2/deal3@1962.46 at broker01:01:00→01:01:20, not natural SL/TP or Tester cleanup. Canonical report1trade/2deals; compile0errors/3signwarnings;20sourcepins/Q24P23C16/four frozen inputs/15handoff/eightworkspace identities unchanged. Saved owned accounting9total/0active/natural/no termination; individual MetaTester image membership/full observation coverage independently UNKNOWN. Staged/runtime binary digest unknown; workspace EX5 only, compile receipt absent, actual.set cleaned by harness. Preserved failure and no NP3 invocation. Parent audit readback passed; no source fix or new native work.

## Historical NP final evidence and required next decision

Evidence: `backend/var/diagnostics/20261017-xauusd-h1-position-probe-001/close-only/independent-postflight.json`, faithful independent analysis; structural readback PASS5209bytes/SHAf182c1a97aa588561fc7fa79877b9f0a788525ddabb4c0a10ee186f60f6ed5d4. Raw10896bytes SHA1e2a71d00ce900f5b0f4dfa0c2430f0906849c6d23e873fdb57cc8d54e563d1b. Saved evidence.json176fe25e516b67c73b9cfd1a9301fce11bfe99e960860c4effe45d6a95b3b114 remains unchanged, not rewritten as a successful pytest outcome.

At the historical NP STOP, no native retry, MANAGEMENT, code correction, staging, commit or publication followed within that transaction; BE/trailing were then unobserved. Three compiler warnings and source-only310 checks remained separate from native pytest success. Later new authority and completed JM work are linked at the top; original-EA/USD50/entries/positions/shorts/min30/semantic/mint/economic/full-pipeline/trading acceptance remains unverified.

The next decision required at that historical STOP was a separately authorized deterministic JSON-boundary correction and new bounded management observation. That decision was subsequently granted and executed in the JM document, without production-helper/kernel/fixture/EA/threshold/old-evidence changes. The stopped NP transaction and its unused slot were never reused; its historical pytest FAIL remains unchanged.

## Existing native route, no alternate pipeline

Node: `backend/tests/test_flow_post_fill_bracket_live.py::TestPostFillBracketProbeLive::test_current_kernel_actual_fill_bracket_evidence`.

Pinned interpreter with `-B -m pytest -p no:cacheprovider -q -m real_terminal <exact-node>`. Select exactly that node, never a broad native suite. Use distinct fresh owned basetemp and evidence paths per case. The old ordinary suite excluded this node and its295 passes were source-only.

Environment whitelist:
- RTB_POST_FILL_BRACKET_E2E_OPT_IN=1
- RTB_POST_FILL_BRACKET_MODE=CLOSE_ONLY or MANAGEMENT
- RTB_POST_FILL_BRACKET_MANAGEMENT_RR=6 only for MANAGEMENT
- RTB_POST_FILL_BRACKET_TERMINAL_ID=research_01
- RTB_POST_FILL_BRACKET_EVIDENCE_PATH=<fresh case evidence JSON>

Registry remains config/terminals.yaml; native research target C:/MT5/Research-01/terminal64.exe. Existing test handles approve/install/mode checks, source copying, compilation, staging, one model1 backtest, log attribution and JSON projection. No SDK initialize or read tool that cold-starts a foreign terminal; no discovered terminal may be terminated. Verify no live target blocker by read-only inventory before dispatch; retain native guard's fail-closed refusal.

This is an existing explicitly authorized diagnostic fixture, not a campaign or new unattended mission. No DB/profile/Doctor capture or old mission helper invocation. No pending-order API is exercised and no old journal/namespace authority may be borrowed. Read-only preflight must verify current kernel/book/namespace behavior does not require or mutate old authority; stop if that premise fails.

## Allowed operational artifacts

Only fresh `backend/var/diagnostics/20261017-xauusd-h1-position-probe-001/**` for operational-worker writes. Parent owns this task document/mirror. Existing backend/native pytest generates its own owned temp/workspace, tester_jobs and terminal staging artifacts under its existing confinement; that is not permission for direct arbitrary terminal/global writes.

Freeze grant.json, source-manifest.json, case-inputs.json and passive readiness in that new root before invoking anything native. Case artifacts use exclusive once markers before dispatch, wall-clock checks and fsync; a replay marker is a STOP, not permission to redispatch. Preserve stdout/stderr, exit/timeout/process observation and evidence identities. Avoid new production wrappers or another research pipeline: invoke the existing gated test once using a small owned subprocess controller, not changed application/test sources.

The outer pytest tree must be created through the EXISTING `rtb.owned_process.OwnedProcessLauncher.start(unique_name, argv, environment=...)`, assigned to its new kill-on-close Job Object while suspended, then resumed. No bare-Popen timeout fallback, PID-discovered signals or new Job implementation. Use the existing owned object's drained output capture and persist returned stdout/stderr in owned files; do not add caller pipes or change native helpers. A600-second timer may request termination through this owned object's Job handle. Record termination evidence, accounting and uncertainty; timeout/owner loss consumes the slot and stops. No operator-job DB row is needed or authorized. Failure to assign/nested-job incompatibility must fail closed before payload execution.

Protect original EA, fixture, production kernel/adapters, management tests, registry, active binding, historical grants/journals and frozen inputs. A narrowly bounded test-only capture-wiring correction is now required by the concrete preflight finding below; its only source edit surfaces are `backend/tests/test_flow_post_fill_bracket_live.py` and `backend/tests/test_flow_post_fill_bracket_live_config.py`. This stays within the previously authorized remaining code preparation and does not alter EA logic or increase native authority. Observe source-regression RED/GREEN, independently verify, then freeze the corrected identities before any native invocation. No other source behavior change is permitted.

## Evidence attribution and bounded capture

Report path in the test's evidence JSON is authoritative for selecting its backtest job. Identify compilation artifacts by exact new directory-set delta plus source/job contents and the owned invocation, not newest mtime/first/latest PASS. Ambiguity remains unverified. Record before/after job identities and the node's case-specific basetemp. Preserve compile logs/receipt if available and workspace EX5 hash; a workspace digest is not direct staged-runtime binary proof.

Use existing bounded log snapshot/attribution helpers. Never read/hash whole large historical Agent logs; read only fixed anchors and at most8MiB new attributed delta, with read(limit+1) refusal and no oversized structured sidecar. Preserve exact raw bytes plus hashes where safe. Existing evidence events are fixture-self-reported; independently inspect the actual persisted report/deals and bounded new native journal for fills/manual close versus Tester cleanup and SL modifications. Do not fabricate stop values, settlements, native timing or unknown causality.

Exit0 may mean skipped, so require an actual fresh evidence file/status and native report. Errors before JSON writing can leave no evidence; preserve exact stdout/stderr/native job artifacts and report missing coverage. No blind retry. Inspection can continue read-only after expiry; no further native dispatch may.

## Separate preflight tooling incident

The first passive NP1 worker stopped without creating any artifact or marker: `make_real_compile_fn` defaults to `SubprocessRunner`, whose compiler Popen is NOT itself a kill-on-owner-death Job. The initial plan's assumption was false. No compile/tester/SDK work occurred and both planned slots remain unused; this does not reset the fixed deadline.

A separate read-only diagnosis mapped the existing generic OwnedProcessLauncher API (`owned_process.py:745–775`) and its real supervisor usage. Its start creates a new kill-on-close Job, creates the pytest root suspended, assigns it before resume and handles failed assignment/collisions fail-closed. Ordinary compiler/tester subprocesses at `process.py:695` specify no creationflags/breakaway, so they inherit the outer pytest Job. This evidence covers descendants launched through that path, not foreign/remote service processes. Existing owned capture drains stdout/stderr; no DB authority or invented operator-job row is needed. Recheck API semantics, native inheritance and runtime accounting before claiming containment. The passive plan now uses this existing API for the OUTER tree, not a claim that the legacy compiler default already owned it.

## Second demonstrated preflight gap: legacy capture

The revised passive NP1 worker also stopped without writes or native calls because the actual gated node still calls legacy `_snapshot_log` / `diagnostic_log_text_for_this_run`, which read entire historical files (`adapters.py:649,851`). The bounded capture used by smoke is a DIFFERENT existing route, so its mere existence does not prove the gated node was safe. Current inventory returned no terminal64/metaeditor64 processes; that observation must be refreshed at dispatch.

Parent spot-read confirmed canonical `_smoke_log_snapshot`, `_bounded_smoke_log` and `_capture_smoke_diagnostics` implement4096-byte anchors, an8MiB appended-delta cap/read(limit+1), fixed three-date Agent candidates and staged-expert start attribution. Independent review established the limitation below: captured/parsed does not prove a matching execution finish. Correct ONLY the diagnostic test adapter to reuse those existing functions, without modifying production adapters. Read its emitted structured artifact through an explicit8MiB+1 bounded reader with digest/status checks; refuse oversized data instead of increasing limits. Preserve the same status parser, cases, version and trade guards, and add source/control/read-limit regression tests before the correction. No old log may be whole-read while preparing or testing it.

The test-only correction observed RED13 failed/295 passed/1 native deselected plus a mock teardown error subsequently corrected; GREEN310 passed/1 native deselected/Ruff/diff. Fresh independent checks observed310 passed/1 deselected in2.28s, Ruff/diff and all protected pins plus Q24/P23/C16 preserved. Corrected live adapter8295c7918165c963ed98bc68b28150f93969cd9f563212baab091bfc3a4090ea; companionc6afd4744e37ae98ed3097db9655f4b1322d9e60c4887b5d694515db5460cb36. Legacy whole-file calls are absent from the actual node; bounded reader/control wiring passed. The independent reviewer did NOT approve complete start/finish attribution; no such verdict is invented.

Disposition of the established canonical-helper limitation: `_capture_smoke_diagnostics` is observational capture, not execution-closure authority; it can return captured/parsed after a valid start without a finish. Do not change this pre-existing production helper's failure-diagnostic semantics or describe its captured flag as full native proof. Instead, NP2/NP3 admission to a successful outcome REQUIRES independent postflight inspection of the complete bounded raw appended delta: exact unique staged-expert start AND matching finish in order, matching invocation/report/source identities, native completion and owned-tree evidence. A node JSON status PASS alone never closes NP2 or permits NP3. Missing/ambiguous finish or unmatched raw capture is UNVERIFIED and STOP, even with exit0/PASS. This preserves the overall closed-window evidence requirement; it is not waived. Record the helper's standalone limitation as a follow-up, not silently repaired production code.

The conservative deadline stays01:49UTC,0/2 native invocations used, and no passive artifact root or once marker existed at the earlier STOPs. If the bounded wiring and the composite independent evidence gate cannot be frozen/verified in time, stop without native dispatch. This is not a native retry or an authorization renewal.

## Frozen source baseline and prior evidence

- Live adapter after the bounded-capture safety correction:8295c7918165c963ed98bc68b28150f93969cd9f563212baab091bfc3a4090ea (earlier40ffc baseline retained in NS document).
- Companion after that correction:c6afd4744e37ae98ed3097db9655f4b1322d9e60c4887b5d694515db5460cb36 (earlier9a0d baseline retained in NS document).
- Fixture:fdd382988f599377d5a40d8f49abf3a84e9a0c649024642c62904286385f2e23.
- Kernel:59403bfdef291e72edbd3c8d1c29f84e5bc2764d774d8c68620a0d60cb2359d2.
- Management tests:09dd7d281a0a87e4cb23301b59d4de0f9a5e78a2cd0b887d0c68d980e0a8666c.
- StrategyContext:59d8fd99df0f111d9fa7c1f289d9a0a55f0dd2cbefdc542c9cdcf0ad49a108c6.

Exact old post-fill test/EA/design/Q-pipeline and Q24/P23/C16 manifest pins remain in prior PP/NS task documents; preserve all. Branchfeat/xauusd-h1-bb-atr-kernel-support and HEAD0b57f5835f035190cc009a534fb201221cc806ff were unchanged at source closeout.

Prior source verification295 passed/1 native deselected/Ruff/independentSOURCE-ONLY PASS does not prove compilation, .set enum consumption or native management. RDD off; no review authority, delivery permission or global-GREEN claim. No commit requested.

## Acceptance limit

Even a successful native probe validates only its exercised long-side API path under the observed scenario. It does not prove original EA entries/fills, original USD50 sizing/exit integration, shorts, semantic/mint/full pipeline, strategy economics or library/trading approval. Original A4/EX3/PC3 remain pending until their actual evidence exists. Keep absent BE/trailing crossings explicitly UNOBSERVED, not software failure by inference and not PASS.
