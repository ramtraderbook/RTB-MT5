# Extend the isolated post-fill position-management probe

Status: complete for authorized CODE-ONLY preparation. All three tasks independently checked/read back; native compilation/runtime were deferred and unauthorized at that historical checkpoint.

Later bounded native checkpoint: `odd/tasks/xauusd-h1-position-probe-native.md` records the historical long open/manual close followed by pytest tuple/list JSON FAIL, with MANAGEMENT not admitted under that transaction. Subsequently, new explicit authority tracked in `odd/tasks/xauusd-h1-position-probe-json-management.md` corrected the JSON boundary (315 source tests) and ran ONE MANAGEMENT/RR6: native1PASS, broker-confirmed BE/trailing/manual close,0compile errors/3warnings, independent PASS_WITH_IDENTITY_LIMITATIONS. New1of1 budget consumed; original-EA/full-pipeline acceptance remains unverified. This does not rewrite old FAIL or make historical source checks native proof.

Subsequent source-only follow-up: `odd/tasks/xauusd-h1-position-probe-test-setup.md` resolves the test's stale version pin, explicit mode/reward wiring and mode-aware evidence adjudication, with independent295 passed/1 native deselected. References below to deferred1.10/default-input setup describe the earlier PP3 closeout, not the current source state. No native execution or original-EA acceptance was added by that follow-up.

## Authority and acceptance boundary

The user explicitly approved extending only the existing development probe for close, breakeven and trailing, without changing the original EA or running another backtest. Parent additionally confines this preparation to source and deterministic checks: no MT5 SDK, Doctor/profile capture, MetaEditor/native compilation, tester, campaign, driver, semantic/mint, demo/live trading or publication. All previous native grants expired; unused conditional capacity is not carried over. No stage/commit/push/merge was requested.

This probe is a separate API exercise, not evidence that the approved BBATR entries fill, not an economic measurement and not full original-EA acceptance. Preserve the original EA, nine parameters, USD50 nominal initial risk policy, pending logic, reserved OOS and min30 gate. The probe's existing one 0.01-lot long is explicitly a development fixture, not the EA's sizing policy.

## Bounded design

Reuse `backend/tests/fixtures/mql5/post_fill_bracket_probe.mq5`; do not duplicate it. Keep BRACKET_ONLY as the default and preserve its tester-path one-attempt/0.01-lot/RR3/readback behavior. New modes are explicit opt-in. Reject probe use outside Strategy Tester; this is a fixture safety boundary, not production trading functionality.

PP1 adds CLOSE_ONLY with a checked retained ticket/position identity and exact one-owned-position/no-pending authority. Close only through `Trade_CloseOwn`, consume its result, then independently read the owned book to establish 1→0 positions and zero pending orders. An acknowledgement alone never proves flatness. Ambiguous book, identity change, read/tighten/close failure or unconfirmed state halts the probe; never redispatch an entry, weaken ownership, clear a kernel latch or retry a failed mutation.

PP2 adds opt-in MANAGEMENT for the long-side BE/trailing API exercise, with the EA-reference distances 25/35 gold pips (0.10 price per pip). Thresholds and same-ticket/tighten-only behavior are not original-EA edits. Record separately which API milestones were actually observed; no crossing means unobserved, not success. Close through the same checked ticket once both milestones are observed or an explicit fixture-only tick observation bound is reached. The bound is not a market frequency assertion. Failure/uncertainty remains absorbing, even if that prevents fixture-initiated cleanup.

The existing minimal bracket can put TP below the trailing trigger: for XAUUSD tick0.01, SL≈1 and RR3 imply TP≈3, less than trail activation3.5. Therefore management admission must require a planned TP span beyond activation plus one actual tick BEFORE dispatch; invalid/unreachable configurations refuse without an order. Reward multiple for new modes must be explicit, finite and positive, default3; never silently widen TP or lower thresholds to manufacture coverage. After fill, checked actual bracket reachability must be revalidated; an unobservable bracket is not a successful management test. Default BRACKET_ONLY keeps RR3 regardless of unrelated management inputs.

All new management mutations require checked live snapshots, stable ticket/identifier/side/volume/opened-price identity, retained TP and monotonic SL. Use checked kernel APIs only; no raw CTrade calls or production kernel changes. New gold-distance management is explicitly scoped to the fixture's XAUUSD/H1 scenario. Do not promise every native market path will cross BE or trailing.

## Tasks and review slices

- [x] PP1 — Implemented opt-in CLOSE_ONLY/Tester-only safety with checked entry book0/0, finalized readiness book1/0, retained BUY-ticket identity, one subsequent-tick close attempt, and acknowledgement PLUS independent post-close book0/0 proof. Default bracket-only/0.01/RR3 remains inactive after readback. Writer observed source-contract RED19→GREEN198; independent fresh198 passed/1 native test deselected, Ruff and scoped diff checks passed. Slice234 added/deleted lines including101-line new test. No native execution or commit.
- [x] PP2 — Implemented opt-in MANAGEMENT/explicit RR/planned and actual TP reachability, checked distinct BE/trailing milestones, monotonic same-ticket SL with retained TP, absorbing failures and bounded truthful close outcomes. Historical source RED26 failed/26 passed recovered from interrupted writer context; GREEN224 then229. Independent review found two fixture-only gaps; targeted regression RED4 failed/57 deselected→corrected GREEN233/1 native deselected. Fresh independent combined re-review: SOURCE-ONLY PASS,233 passed/1 deselected, Ruff/diff and preserved pins passed. No native compile/runtime evidence or commit.
- [x] PP3 — Recorded combined independent SOURCE-ONLY PASS,233 focused tests/1 native deselected/Ruff/scoped whitespace check, final three source hashes, unchanged production/EA/design/pipeline pins and old Q24/P23/C16 inputs. Final parent readback matched all three reviewed hashes. Every native, short-position, full-EA/economic/library and broader-suite check remains explicitly deferred. No native readiness/EA acceptance/trading claim or commit.

Keep the two behavioral slices separately reviewable, roughly <=350 diff lines each where cohesive. Do not code-golf, generalize a test interpreter or add unrelated production features to meet a number. Report material review-scope growth before broadening. Tests and behavior stay together; work-unit commits remain unmade because no commit was requested.

## Allowed source surfaces

- `backend/tests/fixtures/mql5/post_fill_bracket_probe.mq5`
- `backend/tests/test_flow_kernel_position_management_probe.py` (new, absent before preparation)
- `backend/tests/test_flow_post_fill_bracket_live.py` — only `TestPostFillBracketProbeSource`, adapting its unconditional lexical Trade_Close ban to enforce default-mode inactivity and checked opt-in closure. Do not weaken the single entry/0.01/no alternate open-API guards or modify native execution setup.

The parent owns this feature document and Engram mirror. No other repository/source surface is authorized. Mapping agent read only; writers remain single-threaded. Test execution goes through the verification role independently as applicable; no live/gated opt-ins.

## Current-state evidence before first source write

Branch `feat/xauusd-h1-bb-atr-kernel-support`, HEAD `0b57f5835f035190cc009a534fb201221cc806ff`. Bounded exact-surface git status shows only the pre-existing modified production `TradeManagement.mqh`; do not stage/reset/restore it. Existing fixture and live test are tracked and clean; the new focused test does not exist.

SHA256 pins:
- Fixture baseline: `6363e16ecbfc1beba03f5fa8fa50e6a36ddf4c894120bf9c9e4b145d980fd268` (2,596 bytes).
- Live-module baseline: `cfde6f4a606aded6066e58976d9beac10c070c79c48266c0f022e16f5fb9d259`.
- Existing post-fill kernel-test baseline: `1192c3e23bd92d998d0eb693f1f00980efa0bc8bbe012f8dbbb8552d3f8af4ad` (must not change).
- Production kernel: `59403bfdef291e72edbd3c8d1c29f84e5bc2764d774d8c68620a0d60cb2359d2` (pre-existing uncommitted work, preserve).
- StrategyContext: `59d8fd99df0f111d9fa7c1f289d9a0a55f0dd2cbefdc542c9cdcf0ad49a108c6`.
- Observational EA: `36339b1635a5d74b7afc886685376734d847f753081a52bd122d0d024a012589`.
- Canonical R2 EA: `c6f8b0cb1cb9b97528d3c775d075a3856678cb734db67920c70e49e981d91afe`.
- Corrected original design: `4ab8ae68b2a04cc000902606671489690c3b68aee4b30331f650227d967473a3`.
- Q mission-local pipeline: `3306b88ed16f632b8daceca2fbb9b3d15cc1ee955eb4c42d1ba0e8200758553c`.

## Verification and known limits

Runnable deterministic Python source-contract/extracted-predicate checks are applicable; observe RED before fixture behavior changes, then GREEN and adverse boundary cases. Such tests do not execute MQL5 or prove native SDK behavior. No meaningful native RED/GREEN is claimed. Avoid a mirror-only numerical oracle: bind/extract actual fixture decisions and separately assert that the real lifecycle calls them in safe order.

Existing related source tests include post-fill brackets, ticket-scoped stop tightening, owned-book and close-all. Run focused ordinary pytest selections with real-terminal/mt5live exclusions and no environment opt-ins; Ruff check, not Ruff format. Global suite baseline is not known green and is not a cleanup target.

Mapping found a pre-existing gated live module literal kernel version1.10.0 while the current kernel is1.15.0. Do not silently broaden this preparation to fix native-test configuration; report the deferred mismatch and require later explicit native setup review. That live path currently selects only diagnostic input/default BRACKET_ONLY, not the proposed management scenario.

No candidate manifest or operational evidence is to be prepared for a new native run. Preserve original pending journal/authority artifacts; all expired grants stay expired. No historical Agent log/structured sidecar scans are needed for this code-only work.

## PP1 observed evidence

Writer source-only RED19 failed for missing lifecycle helpers/default mode; final six-module selection198 passed/1 native deselected. An intermediate test-order helper error190 passed/1 failed was corrected; not a native defect or runtime RED. Independent verifier freshly observed198 passed/1 deselected, changed-Python Ruff and scoped diff whitespace checks passed. It inspected actual source/API control flow: halt/no retries; book0/0 before entry; book1/0 and checked stable identity before close; acknowledgement alone never flat proof; natural prior flatness is flat_unobserved_close, not verified manual close. Close checked only on a subsequent management tick.

Source-extracted close predicate exercised all16 acknowledgement/book/count Boolean combinations. Identity extraction tests reject ticket, identifier, side, volume, opened-price, TP and SL changes. Live-module text outside TestPostFillBracketProbeSource remained unchanged. Independent read-only hashing confirmed all supplied current pins, including both original EAs, corrected design, Q pipeline and untouched kernel/StrategyContext/post-fill tests. An initial baseline comparison failed on Git LF versus checkout CRLF; explicit CRLF hashing matched without rewriting files.

PP1 hashes: fixture `48e2273b3cf633293dabfd8345d9c2a01b91213b2e41f24b35947df2012ddfcc`; live module `93965f7378a120aae6246a269ac4f5596b67c941360406d8d542edd74ef57659`; new tests `1698ef690713f5a70b3fb96615f413ed5b0923b557c8b07d026d64b4f4d45191`.

ASSESS after writer: unassessable because316,864 unrelated untracked entries exceeded deterministic8MiB; RDD off. Followed self-check plus independent verifier, no global inventory cleanup or approval claim. Optional old Q24/P23/C16 manifests, global full suite and mutation inventory not assessed at PP1. Every MQL compile/native/SDK/profile/tester check remains unrun. No work-unit commit requested or made.

## PP2 interruption and bounded correction evidence

Continued writer `mvbib0rp-63-msvs` reported an unspecified assistant error after19 turns/15 tool calls. No blind replay or restoration occurred. Exact-surface read-only hashes established that three authorized files had changed while production kernel5940 remained intact. Source verification was routed separately before another writer. Looking only at session-directory metadata did not locate child logs; no listed large unrelated session was read.

An evidence-only continuation recovered actual historical stdout without executing any command or edit: PP2 new focused checks against unchanged PP1 fixture yielded **26 failed/26 passed**, naming missing management helpers/mode; then combined selection224 passed/1 deselected, later229 passed/1 deselected with extra adverse checks; final visible tool Ruff passed. Assistant error cause remains unavailable. This is source-contract/extracted TDD, not native MQL evidence.

Fresh independent verification observed229 passed/1 deselected, Ruff and scoped diff checks passed. However, it found two bounded fixture gaps: initial capture compared observed SL to requested SL with exact binary equality rather than the kernel's tick-relative matching contract; value-returning stops-level metadata retrieval could not distinguish failure from valid zero before MANAGEMENT dispatch. Correct these in the fixture only, with targeted regressions observed RED before correction and fresh independent re-verification. Never weaken retained actual SL identity or silently accept material price mismatch. Stops-level read failure must halt before entry, with no retry.

Current pre-correction PP2 hashes: fixture `dd735ab950065534632aaad6ee9bdfad3074967d4bb30c2d53f7cb1568889809`; focused test `7d7e9aafe1594235a88dcc9a7e3eae4ea8f58b8894959e3f81134f9c38604da8`; live module `7f68ce425508e0362bb330409f1f4d0de40bd07c7393d54666c0070e8ffb1b24`. Independent checks found all supplied unrelated pins unchanged and live-module text outside the allowed source class unchanged.

Review scope before correction: combined preparation478 added/deleted lines versus HEAD (fixture253 additions/2 deletions; live7/1; new tests215 lines). PP1 was independently checked as234 lines. Exact PP2-versus-PP1 churn is not reconstructible from hashes alone, so no invented count is claimed. These remain separately reviewed behavioral slices of the same three files, not a broad multi-area change. No PR or commit is being prepared. The bounded correction added/deleted45 lines (12 fixture/33 test), independently re-reviewed rather than treated as automatically safe.

## Corrected combined verification and deferred native boundary

Corrector observed targeted source regression RED4 failed/57 deselected against the unchanged faulty fixture; then six-module selection233 passed/1 native deselected, changed-Python Ruff and scoped diff whitespace check passed. Capture now uses the known checked entry tick with existing tick-relative bracket-match contract, retains the actual observed SL, rejects material one-tick mismatch and preserves strict subsequent actual-SL identity. Stops metadata uses a checked Boolean out-parameter call; read failure halts before dependent calculations or any dispatch. Valid zero stops distance remains admissible. No production kernel edit.

Fresh independent combined re-review found no blocking source defect. It freshly observed233 passed/1 native deselected in1.91s, Ruff and scoped git diff --check passed. Actual source wiring reviewed: pre-send planned and post-fill actual bracket reachability; separate checked BE then trailing; strictly higher actual SL, stable identity/TP and target readback before reference/milestone update; bounded observation and truthful partial outcomes; manual close only with acknowledgement AND independent fresh book0/0; natural flatness never claimed as an exercised manual close. Default BRACKET_ONLY and CLOSE_ONLY retain their documented behaviors. All checks are source-contract/extracted-predicate checks, not MQL execution.

Final source identities:
- Fixture320 lines: `fdd382988f599377d5a40d8f49abf3a84e9a0c649024642c62904286385f2e23`.
- New focused tests246 lines: `09dd7d281a0a87e4cb23301b59d4de0f9a5e78a2cd0b887d0c68d980e0a8666c`.
- Live module301 lines: `7f68ce425508e0362bb330409f1f4d0de40bd07c7393d54666c0070e8ffb1b24`; all text outside TestPostFillBracketProbeSource line-ending-normalized identical to HEAD.

Independent read-only hashes matched all supplied current pins, including unchanged kernel5940/StrategyContext59d8/old post-fill tests1192, both original EAs36339/c6f8, design4ab8 and mission-local pipeline3306. Old Q24/24, P23/23 and C16/16 frozen manifests freshly matched. These are bounded preservation claims, not a full unrelated-worktree mutation inventory or global-GREEN claim.

Deferred and not run: MetaEditor/native compilation, all MT5 SDK/profile/Doctor/tester/backtest/campaign/trading work, real fill/close/BE/trailing observations, short-position probe coverage, original-EA acceptance, semantics/library/economic approval, full suite and native mutation inventory. Existing live test kernel literal1.10 versus actual1.15 remains unchanged; its native input map selects default BRACKET_ONLY, not MANAGEMENT. A future separately authorized native plan must reconcile that setup and explicitly select an admissible scenario/reward multiple/diagnostics. Default management RR3 may be unreachable and correctly refuses; no new RR/native inputs or authority have been silently frozen.

One correction-worker precheck initially paused because its task used an unresolved skill shorthand; no files or tests changed. Parent supplied exact package skill paths and continued the same bounded unit without asking the user to bypass skill policy. No lost native execution or authority resulted. Earlier writer model-error cause remains unknown; historical RED/GREEN was recovered from its visible prior stdout without replaying any commands.

## Final preparation closeout

Final bounded metadata readback confirmed the reviewed fixture/new-test/live-module hashes and320/246/301 lines. Scoped git numstat: fixture259 additions/3 deletions; live-source guard7/1; untracked new focused test246 lines, **516 changed source/test lines total**. This is the accumulated same-three-file feature, not a single unreviewed task: PP1 was independently inspected at234 lines; PP2 and the45-line correction each received separate independent review. No PR/delivery operation or oversized multi-area expansion occurred. The new focused test remains untracked; nothing was staged or committed.

Source task outcomes are complete; do not conflate that with native execution. Before any future native proof, separately review the existing gated test's stale version/input assumptions, select the intended opt-in scenario with explicit admissible reward parameters/diagnostics, and obtain fresh bounded native authority. Old expired mission capacity cannot be reused. No operational config, profile, candidate or grant for such a run was authored here. The original BBATR EA still lacks filled-position evidence and is not newly approved by this fixture preparation.
