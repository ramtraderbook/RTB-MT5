# Propagate bounded verification limits through mint

Status: ML1–ML3 complete for the bounded code-only fix. No MT5 execution authorized; full-pipeline readiness remains pending.

## Objective and authorization
The user explicitly approved configurable execution-limit propagation to `freeze_and_mint`, with tests, without changing the EA, its acceptance examples or running MT5. This fixes a concrete integration gap: smoke/semantic accept configurable limits, but mint still uses default300s/8MiB although the measured run needed518.675s/77768404raw bytes.

This correction is NOT full-pipeline readiness. Offline semantic analysis found seven matching examples and two unobserved own-close examples; the native mint gate still requires their declared-exit evidence. Do not weaken examples, the two-distinct-bar floor, unobserved-exit refusal, research30, permissions or native execution authority.

## Scope and compatibility
- Reuse existing `TesterRunLimits`, validation, immutable diagnostic adapter cloning and mission reservation-duration fit.
- Expose the same optional fields on mint; forward selected limits to both the fresh diagnostic and its reservation before effects.
- Forward existing nondefault verification arguments from the shared client to mint. Full/compact preparation already accepts those settings; add no duplicate configuration surface.
- Keep defaults300s/8388608B, maximum3600s/134217728B, omitted/default payloads, intent hashes, idempotency/replay refusal and legacy two-argument ports compatible.
- Mint still requires fresh static/diagnostic verification, not a cached semantic result. Limits grant no extra budget, expiry extension, replay, OOS or trading authority.

## Allowed implementation surfaces
- `backend/src/rtb/mcp/verification.py`
- `backend/src/rtb/mcp/unattended_client.py`
- `backend/tests/test_mcp_verification.py`
- `backend/tests/test_unattended_mission_client.py`
- `backend/tests/test_unattended_mission_runner.py` (only if needed for existing full/compact mint-forwarding coverage)
- `docs/BACKTESTING.md` (existing verification-limit section only)

No other source, schema, dependency, EA/kernel/example/config/oldmission/evidence edits. No SDK/native/compiler/tester/Doctor/API/campaign/operationalDB/preparation calls. Temporary fake-boundary unit-test DBs are permitted. No commits/staging/publishing without explicit user request.

## Routing and review workload
Delegated direct: narrow explorer mapped schema/handler/shared-client seams; one writer owns all related source/tests/docs; an independent verifier follows assessment. Multi-file and verification triggers apply. Forecast180–250 authored diff lines, ask-on-risk if honest scope exceeds400. Branch `feat/xauusd-h1-bb-atr-kernel-support`, HEAD `0b57f5835f035190cc009a534fb201221cc806ff`. All target files already contain unrelated prior dirty changes: capture before hashes and actual edit-block/before-image deltas, never subtract HEAD numstats or restore previous work. No global untracked inventory/cleanup.

## Tasks
- [x] ML1 — Observe RED for missing mint limits/schema/client forwarding, implement the minimal coherent fix and focused compatibility regressions, update the existing docs. Route: one bounded writer; completed with observed RED/GREEN, end-to-end propagation and independently confirmed protected artifacts.
- [x] ML2 — Independently verify selected offline integration tests, lint/whitespace, default/idempotency/deadline/capability behavior and exact protected-file preservation. Native read-only ASSESS routes verification; if unavailable, treat high risk. Route: verifier; completed with all selected tests, structural checks and protected hashes passing.
- [x] ML3 — Close source evidence and report remaining semantic/native gates without promising full-pipeline readiness. Route: parent; completed with explicit remaining semantic/native blockers.

## Verification plan
Pinned interpreter `.venv/Scripts/python.exe -B`, case-local `PYTHONDONTWRITEBYTECODE=1`, cache-free pytest, exclude `mt5live` and `real_terminal`, fake compiler/tester/process boundaries. Focus first on `test_mcp_verification.py` and `test_unattended_mission_client.py`; integration selection adds runner, mission budgets, flow limits/adapters, permissions, MCP server and production-path wiring tests. Do not run the whole suite. Ruff check, not format; scoped whitespace plus explicit new task-file readback.

Required coverage: schema parity; configured900s/128MiB reaches mint's cloned diagnostic and atomic reservation-duration check; invalid values reject before effects; unsupported custom ports fail closed; defaults/explicit defaults preserve old behavior; rejected insufficient remaining time consumes no reservation; replay never authorizes execution; shared client forwards only nondefaults through existing full/compact settings. Preserve the no-generic-dispatch source guard and all semantic/mint evidence gates.

Known independently proven unrelated failures: two `test_one_session_research_flow.py` mocks reject the prior `diagnostic` keyword under both original/new smoke-binding defaults. They are outside this fix; do not edit them. Other historical whole-suite/Ruff failures are outside scope. ASSESS may fail8MiB untracked limit; no cleanup or RDD activation.

Protected checks include the frozen EA/declaration and five kernel headers, semantic/mint/generation gate source, current active binding/canonical research profile, smoke-default source/tests, exact003 design/frozenmanifest/independentpostflight and all existing research/example values. No large raw/derived artifact reads are needed for this code fix.

## Evidence
Exploration locators: mint handler~765–832 and schema~993–1010; existing configurable helper614–616; client nondefault arguments128–132, mint args303–309. ML1 observed RED23failed/267passed:19 intended mint gaps and4 fixture-argument errors, then corrected fixture and implemented. GREEN325passed; nine-module integration837passed/4nativeDeselected/1existingStarlette-httpx deprecation/no skips. Initial Ruff found one newly overlong assertion, corrected and revalidated; final Ruff/scopedwhitespace PASS. Authored +90/-33=123diff lines measured against reconstructed actual dirty before-images with matching baseline SHA, not HEAD subtraction. Five changed files, runner tests untouched. Source MCP before0686f402...→aeef240994a725a8afd5cbf6518a1951da14cb59e01d705892715dff976a985c; client20f2155...→6bf5538ef53e4867cc8a4f4fd9d589b9236b716ee5f586532b291cf8c36f25a0; MCPtests ae821a...→87fa237623d38cd1198dd063c9dd54a2c49788a5cf92ce98fd5c6a3098b48068; clienttests f2ed81...→fe9f442a429eaf1fc264ca712497f6a1849bb6c0d1e9988325822e9bbae215e6; docs e5a0d9...→35ff11b4f16e0d8a9fd6b106cfb0fdc96e163220f8acf415e08bb8dc51805605. Sixteen named protected-source/config/EA/kernel/test hashes matched before/after; writer did not resolve the exact canonical pipeline/003artifact locators, their preservation was initially unclaimed and was subsequently independently verified by ML2. Parent supplies these exact engineering locators to ML2 without a human path question. ASSESS unassessable8MiB/316877untracked/RDDoff: native plan requires independent verifier, treated high risk; no START/cleanup. No native grant exists; previous003 capacity spent1/1.

ML2 independent results: focused325passed/1existingStarlette-httpx deprecation/93.81s; nine-module837passed/4nativeDeselected/1samewarning/182.60s/no failures or skips. Existing `test_flow_verification.py -k unobserved`:3passed/111deselected(no warnings)/3.46s, preserving the declared-exit refusal. Ruff --no-cache on four changed Python files PASS; scoped diff --check PASS. Before/after25/25selected hashes matched (20protected+5authored), including all four previously unresolved canonical-pipeline/003-artifact locators; exact003postflight remains7591B0995eb... and no old manifest was rewritten. Full/compact runner normalization remains covered without changing its test file. No source defect found in independent review.

Parent structural readback reran scoped git diff --check PASS, inspected actual mint validation/configured-dependency/reservation lines799–832 and client mint argument spread303–309; selected limits are forwarded end-to-end without context mutation or changing the mandatory fresh static/diagnostic/evidence gates. Commit identity: none, explicit request required.

## Next step
No code task remains in this bounded fix. The mint execution-limit integration gap is corrected, but both own-close examples remain unobserved; native semantic attestation/mint and full-pipeline readiness remain pending. Any further diagnosis/execution needs its own explicit scope; no example deletion, weaker criterion, old-budget replay, automatic strategy rejection or new native run follows from this completion.
