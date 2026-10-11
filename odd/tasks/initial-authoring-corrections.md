# Initial authoring corrections — bounded round 1

## State

- [x] **T1 - JD-001 RED/GREEN and writer self-verification.** Completed at code commit `3b52e0a608c4e40aac6f14f0c41aad60be8e5990`; root scoped re-judgment is recorded below.
- [x] **T2 - Root scoped re-judgment and independent verification.** Completed in round 1; evidence and limits are recorded below. No additional judges/refuters/4R or native RDD were launched.
- [x] **T3 — JD-002 offline characterization.** Fourteen synthetic rows observed, report delivered under owned artifacts, no production semantic correction. Evidence/bookkeeping committed; root must decide the observation contract.
- [x] **T4 - User-authorized JD002 incomplete declared-exit proof fix.** COMPLETE at `f3b3b5ee3811604fb533a149c6e7846f2d22f020`: native generation/mint RED before one shared-helper correction, normalized GREEN and focused regression observed; separate explicit bug-fix authority, not retrospective paired confirmation or another Judgment Day round.
- [x] **T5 - Independent root verification of T4.** COMPLETE: independent Codex verifier confirmed the frozen fix and repeated all four authorized checks; evidence below.
- [ ] **T6 - Final delivery verification gates.** BLOCKED - REQUIRED GATE FAILURE: the full default backend suite ran once and failed one required test (`backend/tests/test_api_final_results_report.py::test_api_projects_both_actual_captured_archives_through_readonly_get`, exit 1). Every other applicable ordinary check was observed, but a required failure keeps T6 open. T6a (below) repaired that required failure and is locally committed; ROOT independent/final proof for T6 remains PENDING. This is not a blanket green release, not a full-gate waiver, and the full suite was not rerun.
- [x] **T6a - Bounded archive checkout-integrity correction.** COMPLETE at `23fcf28cfbc7516f8d53b782e7f15f43398ae437`: focused RED, identical-command GREEN, whole-module regression, effective `text: unset`, unchanged index blob IDs and an isolated checkout proof were all observed. Evidence below and under `implementation/delivery/fixture-remediation/`. Parent T6 remains open for root independent verification and final gate selection.
- [ ] **T7 - Authorized sequential publication and local sync.** BLOCKED / NOT STARTED - T6 did not close, so no issue, PR, push, merge, commit or local sync began.

## Authority and boundaries

- Original target: `846b2f5d810920a0be00ca9a4b550ec39d97e128`.
- Frozen audit: 111 paths, scope SHA256 `c989771c4dabad43046e6f99c4a4c24421bd8d392936da97a74a7fde2e6695f8`.
- Authorization/plan: Engram #11413/#11414; workload decision #11417, fresh continuation `msg_65eff89b8d19`.
- Selected Pi session: `01a11dc8-1f55-7579-9bea-9d62cd299b6e`.
- Task/dispatch: `task_667792c4fb65` / `ctx_b74e9f9bd255`. Prior dispatch `ctx_6d7905177ccd` settled failed; never resume its lifecycle.
- Branch: `fix/initial-authoring-certified-resume`.
- Correction round 1; original root judges own scoped re-judgment and final independent verification.
- Root selected safe deduplication or coherent review slices, each at most 500 authored lines. No 850-line exception. No safety-case deletion, minification, or production-only/test-only split.

Allowed source/test paths only:

- `backend/src/rtb/flow/generation.py`
- `backend/tests/test_flow_generation.py`
- `backend/tests/test_autonomous_compile_handoff.py`

Bookkeeping: this file and `.rtb-oos-visual-check/authoring-judgment-846b2f5/implementation/**`. Original ledgers, comparison and correction plan remain frozen. No warning/suggestion fixes, historical T1–T5 reopening, backend confirmation feature, schema/persistence redesign, operational DB, real compiler/MT5/backtest/OOS/trading, installs/network, remote/push/PR/merge, or destructive Git. Native RDD remains OFF.

## Verified work units

| Unit | Outcome | Commit | Authored code/tests / including tracker | Observed checks |
|---|---|---|---:|---|
| U0 | Shared owned-path/layout guards and canonical input fingerprint; behavior-preserving prerequisite | `8a1bada01d77a01731fcbb20d407a833355a340b` | 181 / 217 | 207 focused tests; 2-file ruff clean |
| U1 | SUCCEEDED certified resume before scaffold and outside abort cleanup | `9920c8a5fea8abcf9542fe13a4eec1283f01d168` | 434 / 438 | 212 regression; 9 handoff recheck; ruff clean |
| U2a | SEEDED plus committed code authority resumes with the same checks | `25ec07e410d9f24bf16d7e908b9ade7a4273e7c4` | 136 / 142 | 216 regression recheck; 9 handoff; ruff clean |
| U2b | ALLOCATED/unfinished-input preflight, stored-seed continuation, remaining safety/integration tests | `3b52e0a608c4e40aac6f14f0c41aad60be8e5990` | 478 / 486 | 227 regression; 14 handoff; 3-file ruff clean |

Each code unit includes applicable tests and tracker evidence. U0 has no meaningful behavior RED: it is a pure extraction verified with guard regressions. JD-001 RED was observed before source implementation: handoff 1 failed/8 passed through deleted EX5; authority class 10 failed, including certified deletion and ALLOCATED preservation. The unfinished-seed test also had a missing dependency declaration, which was a fixture issue rather than JD-001 proof.

Intermediate failed checks were not waived: U1 cumulative callback recorder needed an exact first-generation snapshot; U2a junction fixture needed its explicit SUCCEEDED state. Both were corrected and rechecked. No production rule was weakened to repair fixture failures.

## Exact final checks

```bash
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_autonomous_compile_handoff.py
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_flow_generation.py backend/tests/test_generation_attempt_storage.py backend/tests/test_orchestrator_autonomous.py backend/tests/test_flow_verification.py
./.venv/Scripts/python.exe -m ruff check backend/src/rtb/flow/generation.py backend/tests/test_autonomous_compile_handoff.py backend/tests/test_flow_generation.py
```

Final logs: `implementation/u2b-handoff.log` (14 passed, exit 0, 11.07s), `u2b-regression.log` (227 passed, exit 0, 68.04s), `u2b-lint.log` (clean, exit 0). All selected tests passed; no skips or waivers. Earlier logs retain RED, intermediate fixture failures and rechecks. Whole backend suite/live checks intentionally not run; round-1 root independent verification is recorded below.

Coverage includes both certified states; canonical input, missing/drifted source, EX5 and kernel; ALLOCATED and unfinished foreign-input refusal before mutation; valid unfinished seed replay without another codegen; junction refusal; exact binary/receipt/telemetry preservation; no duplicate generation; and mint refusal for missing/drifted receipts. The SEEDED crash is staged with synthetic repository-seam exceptions, not a real process crash. Receipt checks remain in the existing mint verifier, not duplicated in generation.

Read-only ASSESS was unassessable: unrelated untracked inventory exceeded the native 8,388,608-byte limit (316,687 entries initially; 316,698 at final read-only assessment). Its fail-closed high-risk plan requires independent verification, fulfilled by delegated functional checks and the root verification recorded below. No native review START or switch change.

## JD-002 characterization

Artifacts: `implementation/JD002_PROBE.py`, `JD002_PROBE_PLAN.md`, `JD002_PROBE_RUN.log`, `JD002_PROBE_REPORT.md`. Independent read-only verifier observed 14 rows; its tool lacked exit/duration metadata. Parent captured the bounded read-only command afterward: exit 0, 0.7427924983203411s, complete native JSON. No actual mint/generation admission ran.

For expected exit true and false, repeating entry plus zero exit matches gives overall VERIFIED, exit NOT_OBSERVED, satisfied repeating-evidence floor, and empty `unobserved_declared_exit_ids`. Matching exit records without a key instead yield EXIT_UNOBSERVED and are selected by the helper. Contradiction, compliant-repeated and thin-evidence controls behaved as documented. Enum vocabulary is consistent; root must resolve whether the mandatory-observation helper should also stop zero-match declared exits. JD-002 remains single-judge suspect; no severity adjudication, ledger change or semantic correction.

## Immutable evidence and rollback

`implementation/FINAL_IDENTITY.json` binds the original/code-end commits, per-file hashes and probe/log hashes. `JD001_FINAL_DELTA.patch` SHA256: `e52b4f5a751567e2f92f558498968f73e497abbbfb775641a787030b78e31507`. Net aggregate code/test delta: 1103 authored lines (381 generation, 425 loop tests, 297 handoff); protect root review by retaining the ordered local slices rather than treating this aggregate as one review unit.

Historical blocked test-only draft and `implementation/BLOCKED.md` remain preserved; old patch SHA256 `673779c6c25afb9816708188dd1f198d9369aa7072138e01b3390900eea98c05` is not a completed-fix identity. Rollback, if explicitly authorized, is limited to these ordered local code/test/doc commits; no schema/data rollback, receipt repinning, or certified-authority deletion. A historically lost EX5 cannot be reconstructed by automatic recompilation.

## Routing and continuity

One source writer at a time; retained writer completed all four units. Functional commands were delegated to `gentle-ai-verify`; an independent bounded artifact writer prepared JD-002 after source writer completion, then a fresh verifier exercised it. No extra judge/refuter actor was launched. Parent performed only bounded structural/state/evidence readbacks and the final read-only probe metadata capture.

Full mirror: Engram #11415, topic `odd/initial-authoring-corrections/tasks`, project `rtb-mt5`. Supported CLI fallback uses its own `manual-save-rtb-mt5` identity; no fabricated/borrowed runtime registration. Bug-fix evidence #11420; JD-002 discovery #11421. Earlier note above is historical; T2 is now complete. Final round-1 root evidence and the tracker-only commit are recorded below; no source changes followed the code-end commit.


## Root round-1 closeout

- Root completed two fresh blind Astra xhigh / gpt-6.1-sol xhigh re-judgments against the frozen ledger and three-path immutable delta. Both returned `findings: []` and explicitly confirmed JD-001 closure: certified resume precedes scaffold generation (`generation.py:905-924`), same-input/source/binary/kernel checks remain in force, and abort cleanup stays outside the certified resume path. No new severe fix defect was identified. The original ledger was not modified.
- JD-002 remains suspect and unresolved. JD-003 through JD-006 remain four INFO items; no contradiction was found. This does not establish end-to-end admission proof or resolve JD-002 semantics.
- Root independently ran the exact tracker checks: handoff 14 passed (10.99s), regression 227 passed (67.97s), Ruff clean; all exited 0. `JD002_PROBE.py` separately returned 14 rows (exit 0, 0.754s), characterizing predicates only; it did not execute mint/generation. Root repeated the source diff spot check: empty.
- The source/code end is `3b52e0a608c4e40aac6f14f0c41aad60be8e5990`, based on `846b2f5d810920a0be00ca9a4b550ec39d97e128`; delta SHA256 is `e52b4f5a751567e2f92f558498968f73e497abbbfb775641a787030b78e31507`. Four coherent code units remain the review slices. Bookkeeping tree `8862ee05d93b8b277a83e6690821710b85f0bf75` matched.
- Phase verdict: **ESCALATED**, because JD-002 remains a severe suspect. The scoped JD-001 fix is accepted; next useful evidence is a bounded offline end-to-end admission regression before any semantic policy correction. Full suite/live checks were intentionally not run. RDD remains OFF; no approval, receipt, or publication is claimed.
- Detailed root evidence: `.rtb-oos-visual-check/authoring-judgment-846b2f5/implementation/ROOT_FINAL_REPORT.md`.

## T4 authorization and execution

Current dispatch `task_a95ec6d566f8` / `ctx_14e7e114fd37`, mapping `task_1003b26040f9` / `msg_7424351b13d6`. Baseline `a16e07cfdd42b0f992f409ea87ff83a090afd2ae` on the existing feature branch, clean tracked tree. Native RDD status read OFF (clone-local); preserve it.

T4-only allowed edits supersede the historical source restriction above: `backend/src/rtb/flow/semantics.py`, `backend/src/rtb/flow/verification.py` (docstring only), `backend/tests/test_flow_semantics.py`, `backend/tests/test_flow_generation.py`, `backend/tests/test_flow_verification.py`, this tracker, and `implementation/jd002/**` under the existing artifact root. No production generation.py change; frozen audit ledgers stay unchanged.

Route: one Pi `gentle-ai-worker` prepares tests only, independent `gentle-ai-verify` observes native generation/mint RED, same writer corrects the shared helper only after RED, verifier runs exact GREEN/regression/handoff/lint. Advisory forecast180-320 authored lines; coherent behavior-plus-tests unit, retain <=500 review-slice decision if actual growth requires it. No minification, arbitrary slicing or coverage removal. Skills injected: `C:/Users/Administrator/.config/opencode/skills/work-unit-commits/SKILL.md` plus loaded Gentle AI and cognitive-doc-design skills.

Acceptance: declared-ID intersection and `expected_exit is not None` retained; add NOT_OBSERVED to EXIT_UNOBSERVED admission refusal without altering enum meanings, aggregate outcome or existential evidence floor. Both true/false declarations require proof, real diagnostic parsing and mint receipts with fake external boundaries/temporary storage. Test token `declared_exit_zero_match`; finite repair budget, semantic-stage refusal, missing-proof IDs, no mint/no GENERATED. Preserve observed-false, contradictory-true, missing-key, undeclared/unmatched, no-exit and zero-record controls. Stop without production patch if native RED is not reproduced.

Exact authorized checks:
```bash
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_flow_semantics.py backend/tests/test_flow_generation.py backend/tests/test_flow_verification.py -k declared_exit_zero_match
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_flow_generation.py backend/tests/test_generation_attempt_storage.py backend/tests/test_orchestrator_autonomous.py backend/tests/test_flow_verification.py backend/tests/test_flow_semantics.py backend/tests/test_flow_traceability.py backend/tests/test_flow_staticcheck.py
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_autonomous_compile_handoff.py
./.venv/Scripts/python.exe -m ruff check backend/src/rtb/flow/semantics.py backend/src/rtb/flow/verification.py backend/tests/test_flow_semantics.py backend/tests/test_flow_generation.py backend/tests/test_flow_verification.py
```

No known base waivers. Initial RED observed9 failed/4 passed/369 deselected (3.50s), including both native generation/mint true/false acceptance failures; one floor-control fixture setup failure was corrected without weakening assertions. Rechecked behavioral RED captured in `implementation/jd002/red.log`: exit1,9 failed/4 passed/369 deselected, pytest3.99s, foreground4.945233002305031s, no setup failures. Native gates currently returned GENERATED/minted despite missing declared exit proof; helper unchanged before these runs. Tests-only delta372 authored lines (370+/2-), above advisory forecast but complete unit remains within500 including upcoming narrow helper/doc/tracker changes. Minimal shared helper corrected after RED; writer self-readback verified helper-only semantics and docstring-only verification.py AST (explicit UTF-8 readback). First GREEN13 passed/369 deselected (3.36s), focused regression749 passed (75.70s), JD001 handoff14 passed (11.28s), 5-file ruff clean; all exit0, logs in `implementation/jd002/`. Parent spotted and writer normalized a historical docstring claim contradicted by RED; no runtime change. Normalized final exact checks observed: GREEN13 passed/369 deselected (3.14s), regression749 passed (78.16s), JD001 handoff14 passed (11.42s), ruff clean; every exit0 with complete stdout/stderr/wall metadata in `implementation/jd002/final-{green,regression,handoff,lint}.log` and `normalized-final-checks.json`. No runtime/source changes follow final checks. Behavior work-unit `f3b3b5ee3811604fb533a149c6e7846f2d22f020` (`fix(flow): require evidence for every declared exit claim`):6 tracked files,426 additions/21 deletions =447 authored including tracker (425 source/tests). Original180-320 estimate was advisory; observed unit stayed within500 without count gaming. Engram bug-fix evidence11425. Final bookkeeping identity/delta hashes are recorded in `implementation/jd002/REPORT.md` after capture. Native read-only ASSESS unassessable at316700 untracked entries/8388608-byte limit, fail-closed high-risk plan followed; T5 independent root verification remains pending. Full suite/live/compiler/MT5/OOS/operational DB/network/install/publication and new judges are outside this task. Rollback is confined to T4 helper, associated tests/docstrings and tracker evidence from the stated baseline; no data rollback. T5 stays pending root. Report and exact logs belong in `implementation/jd002/REPORT.md`; full mirror remains Engram11415.

## T5 independent closeout

Root-delegated independent verifier `verify_jd002` (gpt-6.1-sol, medium) inspected the immutable T4 delta and directly reran the exact four authorized commands: focused 13 passed/369 deselected (4.07s), regression 749 passed (73.82s), JD001 handoff 14 passed (11.05s), Ruff clean. Every command exited 0; focused tests overlap regression and are not an additional unique test count. No scoped correctness findings. Pytest durations were observed; isolated foreground wall durations were not captured.

Before/after tracked differences against `26188aa872a2165d3433eab5b33f538f919eea86` were empty. Runtime AST in verification.py is unchanged after stripping docstrings, and production generation.py plus JD001 handoff tests have no T4 delta. Root repeated the explicit frozen-tree diff successfully. False declarations, declared-ID filtering, native gate execution, unchanged verdict lattice and existential floor were independently checked.

JD002 is now reproduced and corrected under the later explicit bug-fix authorization; the earlier suspect status and ESCALATED judgment above are historical, not the current implementation status. No retrospective paired confirmation or whole-phase approval is claimed. All five scoped tasks are complete. Full suite and real MT5/compiler/operational checks remain intentionally unrun; RDD remains OFF and nothing was published.

## T6a checkout-integrity authority

Dispatch `task_5731ff549fee` / `ctx_0eabbc4dbd7d`, same primary Pi session. Baseline `067bdceb7917c18b917cf7b24c9b4b1b62ddf644`; existing uncommitted delivery tracking belongs to this feature. Engram #11444 authorizes only two exact archive `-text` rules in `.gitattributes` and binary-safe materialization of the two existing HTML files from verified baseline Git blobs. Before writing either file, both current byte sequences must equal only the expected LF-to-CRLF expansion of the trusted blobs; any other difference stops to preserve human edits. Expected digests, test assertions, manifests, other attributes and Git configuration stay unchanged; both HTML index blob IDs must remain unchanged.

T6a acceptance: focused existing-test RED, identical-command GREEN, whole `test_api_final_results_report.py` regression, raw working SHA256 equals pinned/trusted blobs, effective `text: unset`, isolated checkout stability without touching unrelated paths, and `git diff --check`. Logs belong under `implementation/delivery/fixture-remediation/`. No full-suite rerun, publication, new judges, native review, live MT5/compiler, operational database or install. One small Conventional Commit includes only `.gitattributes` plus this tracker; root owns independent verification and any next delivery gate.

### T6a verified and committed evidence

Work-unit commit: `23fcf28cfbc7516f8d53b782e7f15f43398ae437` (`fix(fixtures): preserve hash-pinned report archive bytes`), only `.gitattributes` and this tracker, 164 additions / 1 deletion. A narrow post-commit archive stat refresh verified raw trusted-byte equality before refreshing only the two archive entries; both index blob IDs stayed unchanged and staged content stayed empty.

Every check below ran in the foreground exactly once; captures live under
`implementation/delivery/fixture-remediation/`. No test was added, weakened or re-pinned, and no full
suite was rerun. The prior full-suite result (9797 passed, 1 failed, 1 skipped, 14 deselected, ~46 min)
is retained as history and is not relabelled passed.

| Check | Exact command | Exit | Wall (s) | Observed result |
|---|---|---:|---:|---|
| Focused RED | `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_api_final_results_report.py -k test_api_projects_both_actual_captured_archives_through_readonly_get` | 1 | 4.130310598760843 | 1 failed, 29 deselected; pytest 3.21s; observed `7f41a0ee...` against expected `b6f3161c...` |
| Focused GREEN | same command, identical | 0 | 3.5113048031926155 | 1 passed, 29 deselected, 1 warning; pytest 2.62s |
| Module regression | `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_api_final_results_report.py` | 0 | 39.60803309828043 | 30 passed, 1 warning; pytest 38.74s |

The single warning is the pre-existing Starlette/httpx `TestClient` deprecation; no assertion was
edited or relaxed.

Attributes and blob proof (`materialization.json`, `checkout-proof.json` and its log):

- `.gitattributes` gained only two comment lines plus two exact-path `-text` rules; the six previous
  rules' raw prefix is byte-preserved (prefix SHA256 `2e139e33...` before and after, 323 -> 726 bytes).
- Effective `git check-attr text` and `git check-attr --cached text` both report `unset` for the two
  archives, and `git diff --check` exited 0.
- Raw working SHA256 equals the pinned `captured-api-dto.json` digests and the trusted Git blobs:
  in-sample `b6f3161c09819d99ab35711fd0e15262582c5810f6f226b590d4e9d7229a36ee` (243258 bytes), OOS
  `72b48e5bff9e02720e66ad57a7780b4c9b38a808023c4541bd6ef8449531b58f` (207027 bytes). Each archive was
  materialized only after its working copy matched exactly the LF-to-CRLF expansion of the trusted
  blob (3527 expansions each, no other difference), and neither source blob, expected content nor any
  Git configuration was changed.
- Index blob IDs are unchanged before and after: `aa326614...` (IS) and `f22b5559...` (OOS), equal to
  the HEAD blobs; the real index SHA256 `b13bb831...` is unchanged and tracked mutations are empty.
- Isolated checkout proof used a temporary index holding exactly three entries (the updated
  `.gitattributes` blob `37bb0e35...` plus the two archives at their original IDs) checked out into
  `fixture-remediation/sandbox-b3664339f5e244c7a5aacbbb813534f4/{default,autocrlf-true}`; both
  destinations preserved the expected bytes, so the rule holds under this machine's
  `core.autocrlf=true`. The sandbox stays unique under the owned fixture-remediation root and is
  retained; nothing outside it was cleaned up or deleted.
- `git status` still shows a stale ` M` for the two archives (their recorded index stat sizes predate
  the repair) while `git diff` for those paths is empty; the parent ensures only the attribute change
  plus this tracker are staged and that source identity stays stable.

Rollback: remove the two added `-text` rules and this tracker's T6a progress text; the two archives
return to their original Git bytes. No source, digest, manifest, test or Git-config rollback is
involved, and no global or local Git configuration was changed.

Commit is PENDING and no identity is fabricated here. Intended content is `.gitattributes` plus this
tracker, whose earlier uncommitted delivery history belongs to the same feature, with Conventional
message `fix(fixtures): preserve hash-pinned report archive bytes`. Root independent verification and
the final delivery gate follow the parent-recorded commit.

## T6-T7 delivery authority and progress

- Dispatch `task_c98489f45455` / `ctx_80fdbd31ca18`, same Pi session `01a11dc8-1f55-7579-9bea-9d62cd299b6e`.
- Final scoped blind rejudgment 2 of 2 (Engram #11436): both fresh judges returned empty findings and explicitly closed JD001 and JD002 on immutable `067bdceb7917c18b917cf7b24c9b4b1b62ddf644` versus `846b2f5d810920a0be00ca9a4b550ec39d97e128`. Four historical INFO items remain untouched; this is not full-phase or trading approval.
- Later explicit user authority supersedes historical no-network/no-publication restrictions for configured GitHub account access to `ramtraderbook/RTB-MT5` only: scoped issue creation/approval, sequential preserved-history PR integration and local main sync. Approved size exceptions apply only to 438-, 486- and 455-line PRs, never the aggregate change.
- Authorized edits: this tracker and `.rtb-oos-visual-check/authoring-judgment-846b2f5/implementation/delivery/**`. Production, tests and configuration remain frozen. No installs, dependency updates, mutating normalizers, new judges, RDD switch changes, live MT5/compiler/OOS/trading, operational database access or destructive Git.
- T6 starts with default-test safety and installed-runner inspection. Full default backend pytest, backend Ruff, scoped Pyright and available offline lock validation; existing frontend test/lint/build applicability is recorded from actual policy. Any required failure/unavailability leaves T6 partial and blocks integration; no silent fix or waiver.
- T7 waits for T6. Six immutable review endpoints remain `8a1bada01d77a01731fcbb20d407a833355a340b`, `9920c8a5fea8abcf9542fe13a4eec1283f01d168`, `25ec07e410d9f24bf16d7e908b9ade7a4273e7c4`, `3b52e0a608c4e40aac6f14f0c41aad60be8e5990`, `a16e07cfdd42b0f992f409ea87ff83a090afd2ae`, `067bdceb7917c18b917cf7b24c9b4b1b62ddf644` (217/438/142/486/85/455 lines). Only the final source PR closes the approved issue; earlier slices reference it.
- Before each remote mutation, revalidate destination and expected identities. Unknown outcomes stop for read-only reconciliation, never blind retry. No forced update, squash/rebase, bypass, autoqueue or branch deletion; unrelated main advancement stops for root. Unrelated untracked data is retained without an exhaustive audit claim.
- Delivery report and complete logs: `.rtb-oos-visual-check/authoring-judgment-846b2f5/implementation/delivery/REPORT.md`. Initial tracker changes are intentionally uncommitted so original six endpoints stay fixed; one later small documentation delivery may record verified closure.

### T6 observed state (partial) and remaining work

- T6 remains IN PROGRESS; T7 remains PENDING. Three of the four T6 checks are observed clean: backend Ruff `.venv/Scripts/python.exe -m ruff check backend/src backend/tests` exit0 wall0.140 `All checks passed!`; scoped Pyright `node .venv/Lib/site-packages/pyright/dist/index.js --project pyproject.toml` exit0 wall0.525 `0 errors, 0 warnings, 0 informations`; offline lock `uv --offline lock --check --python ./.venv/Scripts/python.exe --no-python-downloads --no-build` exit0 wall0.037 with empty stdout and stderr `Resolved 120 packages in 1ms`. Exact commands, stdout, stderr, exit and wall metadata are in `implementation/delivery/static-checks.json` and the sibling `ruff.log` / `pyright.log` / `lock.log`; no timestamps were invented.
- Safety qualification: all three are non-mutating; the lock check is offline verification only. No install, dependency update, `npm ci`, `npm audit`, end-to-end suite or network build was run, and the documented `uv` pin `0.12.5` is unchanged. Bundled Pyright avoids the Python launcher's Node download fallback. Declared installed toolchain: Python 3.14.4, pytest 9.1.1, Ruff 0.16.3, Pyright 1.1.411, node 24.14.1, npm 11.11.0, uv 0.12.17. Risky environment variables `PYTEST_ADDOPTS`, `PYTEST_PLUGINS` and `RTB_U4B_REOPEN_PROOF` were absent.
- Still pending, so T6 cannot close: full default backend `pytest`; frontend `npm test`, lint and build; and the fresh frontend proof destination, whose technical resolution is pending. No frontend test has been run, so no capture was produced.
- Frontend isolation is not currently available. The gate's owned tree is hardcoded to `.rtb-oos-visual-check/delivery-commits-01/`, so `RTB_U4B_GATE_DIR` cannot point at `implementation/delivery`, and the default capture directory already holds an unrelated capture (`u4b-reopen-proof.json` 14420561 bytes, `gate-producer.log` 606 bytes, `gate-stamp.json` absent; readback-verified). A bare run would set that capture aside as `<name>.stale-<stamp>` copies. Proposed and NOT created: `.rtb-oos-visual-check/delivery-commits-01/authoring-846b2f5-gate-01/` producing `u4b-reopen-proof.json`, `gate-producer.log`, `gate-stamp.json`, `tmp/**`, `vitest-report-<uuid>.json`, `vite-cache/**`, plus the suite's own fresh `gate-selftest-*` fixtures under the owned root.
- T7 preconditions re-verified readback-only: HEAD `067bdceb7917c18b917cf7b24c9b4b1b62ddf644`, original `main` `846b2f5d810920a0be00ca9a4b550ec39d97e128`, ancestry 11 ahead / 0 behind. The six endpoint budgets were re-derived by range diff and match 217/438/142/486/85/455 exactly; no endpoint moved and no issue was created. T1-T5 and the four historical INFO items remain untouched, and the `.rtb-oos-visual-check/delivery-commits-01/integration-01/wt` worktree remains preserved.
- Provenance: the three observed check results were transcribed verbatim from the T6 default-check run. This bookkeeping pass performed only read-only readback and did not re-execute those commands; no failure was waived and no gate was weakened. These checks rest on focused `pytest` with a fake tester, temporary databases and a `FastAPI` `TestClient` - not a browser, live MT5 or a real compiler - so they are not a whole-suite safety claim.

### T6 final observed state (blocked by a required gate failure) and T7 consequence

Supersedes the "remaining work" list in the partial subsection above, which described this same round
before the isolated frontend gate destination existed; that list is historical, not current state.
T1-T5 remain complete and untouched, and the four historical INFO items remain untouched.

Every check below ran exactly once in the foreground with complete captured stdout/stderr/exit/wall
metadata in this delivery root. No check was repeated and no extra flag was added.

| Check | Exact command | Exit | Wall (s) | Observed result |
|---|---|---:|---:|---|
| Backend suite | `./.venv/Scripts/python.exe -m pytest -q` | 1 | 2764.9742667004466 | 9797 passed, 1 failed, 1 skipped, 14 deselected, 1635 warnings; pytest-reported 2748.67s |
| Frontend tests | `npm test` with isolated `RTB_U4B_GATE_DIR` | 0 | 137.4350012987852 | 59 files, 1133 tests passed, 0 pending, 0 failed; producer called once, all 7 required labels passed |
| Frontend lint | `npm run lint` | 0 | 0.4415647014975548 | one pre-existing warning, not fixed (not authorized) |
| Frontend build | `npm run build` | 0 | 4.549941997975111 | `tsc -b && vite build` succeeded |
| Backend lint | `.venv/Scripts/python.exe -m ruff check backend/src backend/tests` | 0 | 0.140 | `All checks passed!` (plus an independent parent Ruff spot check, exit 0) |
| Scoped types | `node .venv/Lib/site-packages/pyright/dist/index.js --project pyproject.toml` | 0 | 0.525 | `0 errors, 0 warnings, 0 informations` |
| Offline lock | `uv --offline lock --check --python ./.venv/Scripts/python.exe --no-python-downloads --no-build` | 0 | 0.037 | stdout empty; stderr `Resolved 120 packages in 1ms` |

Failing check detail: `backend/tests/test_api_final_results_report.py:1159` asserts
`document["sha256"] == hashlib.sha256(source_path.read_bytes()).hexdigest()` and observed
`7f41a0ee2e840c859c6cdaa360e04f4c5cb078647e94516699a362335ca22cd5` against expected
`b6f3161c09819d99ab35711fd0e15262582c5810f6f226b590d4e9d7229a36ee`. Default `addopts` still exclude
`mt5live`/`real_terminal`; quiet `-q` output named neither the single skip/reason nor the individual
deselections, which stays explicitly unverified with no rerun or added flags. No baseline test was
executed and no full suite was rerun.

Bounded diagnosis (read-only):

- Nine bounded Git blobs (tests, helpers, schema, JSON and the two HTML fixtures) are byte-identical at
  `846b2f5d` and `067bdceb`. Several working copies contain checkout newline conversions; the failed
  raw-byte assertion authenticates the two HTML archives specifically.
- Both HTML raw Git blob hashes equal the manifest SHA; each working copy carries +3527 CRLF
  expansions (in-sample 243258 -> 246785 bytes, out-of-sample 207027 -> 210554) inherited from
  `core.autocrlf=true` (`file:C:/Program Files/Git/etc/gitconfig`), with `text`/`eol` unspecified for
  both paths. Working raw SHA256 is `7f41a0ee...` (IS) and `f3765e46...` (OOS) against expected
  `b6f3161c...` and `72b48e5b...`. An in-memory LF conversion of the working bytes matched expected
  exactly; no data, source or config was written and no hash was repinned.
- This explains the observed failure and a baseline input newline vulnerability. It does not show the
  baseline ran green, and it is not a waiver.

Root-needed future corrections (root owns the new scope and its verification; not executed here):

- Root `.gitattributes` exists. A future correction should be scoped exactly to `.gitattributes` plus
  the two HTML fixture paths, using root-scoped byte-preserving `-text` rules and trusted Git blob
  materialization after validating the manifest SHA.
- No expected-hash change, test weakening, broad attribute rule, global Git config change or report
  regeneration.
- Proposed and NOT run: `.venv/Scripts/python.exe -m pytest -q backend/tests/test_api_final_results_report.py::test_api_projects_both_actual_captured_archives_through_readonly_get`.
  A module-first regression under new authority comes later. This required failure blocks merge even
  though it is pre-existing; there is no silent waiver.

Preserved state and limits: HEAD stays `067bdceb7917c18b917cf7b24c9b4b1b62ddf644`; local and origin
`main` stay `846b2f5d810920a0be00ca9a4b550ec39d97e128`; ancestry is 11 ahead / 0 behind. Only this
tracker is uncommitted, so tracked-clean and publication-complete are not claimed. Local binding,
default gate proof/log and the unrelated `integration-01/wt` worktree metadata/hashes read back
unchanged under the declared bounded preservation scope; no exhaustive untracked inventory claim is
made. The fresh isolation gate `authoring-846b2f5-gate-01` was created by the checks (ordinary `dist`
and caches approved) and the old default capture tree was not overwritten. Frontend evidence rests on a
synthetic fake producer (fake tester, temporary DB, `FastAPI` `TestClient`), not a browser, live MT5 or
a real compiler; React `act(...)` warnings are recorded in full in `frontend-test.stderr.log`. Nine
authorized delegated heartbeats all exited 0 during the foreground suite; no orphan helper or
background loop remained. A verifier console `cp1252` encoding error occurred only while printing the
saved frontend-test summary after execution, never during gate execution or logging, and no check was
repeated. A parent JSON read-tool 50KB truncation caused a non-mutating parse failure, after which the
complete filtered diagnosis was used; it is a tooling note, not a failed functional check. Installed
`uv` is 0.12.17 against the documented pin 0.12.5: unchanged, with no install or dependency update.
Not run and not claimed: install, `uv sync`, `npm ci`, network audit, browser end-to-end, native
compiler/MT5/OOS, operational database, source-mutating normalizer, new judges, native RDD switch.
RDD remains OFF.

Routing incident (recorded once): a prior writer created a new untracked 400-byte root typo
`.rtb-oos-virtual-check-placeholder` outside the allowed paths; it was removed in the same work unit.
Root `lstat` confirms the path is absent and source is unchanged. No further touches or deletions were
performed. This is not an exhaustive claim that all untracked paths are pristine.

T7 consequence: blocked. No issue, PR, push, merge, commit or local sync began. The six immutable
review endpoints and their budgets remain `217/438/142/486/85/455`, with the approved size exceptions
for the 438-, 486- and 455-line slices unused. The approved issue-creation fallback was never
exercised.
