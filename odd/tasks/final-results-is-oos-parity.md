# IS/OOS rich metric parity
Objective: expose the same evidenced supporting metrics for IS as the historical OOS comparison panel.
Branch: `fix/final-results-is-oos-parity`; base: `1205403410e99ae55d85b5b8c4c9923a9c3eef45`; delivery: feature-branch-chain; separate normal main merge/push authorization recorded in L8.
Checks: focused pytest, frontend Vitest tests, fresh API import boundary, differential shared-helper checks, independent verification, MCP Playwright against isolated runtime.

## Specs
- S1 — User: "Is debe tener los mismos campos con valor que OOS." Acceptance: for the reported operational GBPJPY candidate, all 20 evidenced lower-table OOS fields have own-IS values: profitability 9, risk 5, operations/duration 6. Compare like-for-like definitions, including gross closing deals versus net paired slices. Do not replace missing evidence with zeros or OOS values. Preserve existing OOS behavior and source identity.
- S2 — User: "orquesta los arreglos con la sesion de PI (gentle-shell):  01a16150-e600-763d-b8a4-554df953d41a". Implementation owner is that exact PI session; coordinator owns routing and acceptance verification. Test the authenticated archive and rejected evidence paths without weakening admission.
- S3 — User: "trabaja en un worktree el cual al finalizar y con mi autorizacion lo vamos a mergear/pushear a main/master". All source changes stay in this worktree. Push, PR creation, merge, main edits and production runtime replacement remain unauthorized until the user approves delivery.
- Scope context — Earlier user: "Estos errores, son generales para todos las estrategias que alcanzan aprobado a demo o rechazado!!". The fix must not depend on approval verdict or a hard-coded candidate. Genuinely absent/ambiguous source data must remain explicit; report any such case that prevents the requested parity.

## Tasks
- T1 | S1–S3 | delegated, read-only mapping needed to distinguish raw evidence from projection loss | complete: PI dispatch `ctx_18b9734730e5`, coordinator source spot check | no source commit.
- T2 | S1–S2 | delegated, explicit user-selected PI implementation | complete: existing calculations extracted with compatible exports; 408 focused/compatibility tests passed; exact baseline differential stdout/stderr/exit match | commit: `4117ab3c` (860 additions/673 deletions, including about690 moved source lines; indivisible extraction boundary).
- T3 | S1–S3 | delegated, same user-selected PI | complete: admitted own-archive rich details, count aliases, public API/DOM tests and docs | RED2 failed then GREEN; final focused333 passed; commit: `ca0114bd42172167bf0f39c9b8c964e16fb0209b`.
- T4 | S1–S3 | independent verifier for risk items 2 and 3, coordinator MCP Playwright, then PI probe preservation | complete: independent verification and live UI acceptance passed; five preserved public API probes passed; no stored evidence changes | verification closure commit: `200a5bf23825d89592d27aef5a1ee899cafe7222`; subsequent delivery authorization: L8.

## Log
### L1 — User request, 2026-10-21
> Is debe tener los mismos campos con valor que OOS.
> orquesta los arreglos con la sesion de PI (gentle-shell):  01a16150-e600-763d-b8a4-554df953d41a
> trabaja en un worktree el cual al finalizar y con mi autorizacion lo vamos a mergear/pushear a main/master

### L2 — Isolation and mapping, 2026-10-22 UTC
Created this worktree from main12054034 without changing primary. Orca run `run_cd42ef4cf67c`; exact PI session confirmed in terminal `term_10358084-0ff5-4949-8409-844456b11f2c`. The initial command quoting failure was local parsing only; task inventory proved no dispatch before the corrected invocation. Mapping succeeded, retained and acknowledged.

Live comparison: IS10 rows/7 populated, historical OOS20/20. Scalar mapper intentionally drops extended fields. Selected IS has no persisted winner-revalidation backtest association, but a valid receipt-bound native archive: attempt `2b42d4081de856a1778dfa57efbb47cd870c81648f967b4dbaaed3d6b9668b27`, report SHA `a12d92a39874775f58802c46012d796458fd6b09187d4b05639fa5c892dc685a`. PI verified actual bytes and parsed244 deals/244 orders/122 closes. Existing analyzer yielded valid pairing with zero ambiguous deals and sufficient own-IS information for all20 metrics. This is projection loss, not absent original data.

Existing analyzer imports reporting/tester launch surfaces transitively, prohibited by `backend/tests/test_permissions.py` with `-k test_importing_rtb_api_app_does_not_load_rtb_tester_at_runtime`. Reuse/extract minimal pure existing calculations with compatibility re-exports, not duplicate formulas, subprocess computation or weaker guards. Preserve snapshot absence; never manufacture an authenticated persisted snapshot.

Forecast650–1100 authored/moved/test lines; reduce extraction where possible without weakening boundaries. Chain strategy must be selected before the next commit. RDD is OFF (clone_local); do not start or enable native review. Risk items2 (evidence admission boundaries) and3 (shared helper contracts) require one independent verifier after self-checks. Primary DB/artifacts remain read-only; no migration, backfill, native test run or production restart.

### L3 — Historical next step (superseded by L4–L7)
Resolve the local delivery chain strategy, then issue a bounded writer task with exact edit surfaces and test commands. No source changes have been applied. Engram MCP transport is unavailable; mirror via independent project CLI save.

### L4 — Chain authorization, 2026-10-22 UTC
User reply verbatim: "si", in response to organizing the changes as a chain on the feature branch with push and merge pending final approval. Feature-branch-chain is selected. Local work-unit commits are authorized; no remote operation is authorized. Continue T2 and T3 through the same PI session, then T4 independently. Target reviewable slices around400 authored lines without artificial splits or changed formulas; report any indivisible extraction whose count exceeds the advisory target.


### L5 — T2 implementation boundary
Extract unchanged summary, native pairing adapters and net-slice statistics into API-safe native_report helpers; preserve reporting/tester import interfaces through re-exports. This indivisible compatibility slice includes moved source counted honestly, not a new calculation or a new evidence representation. Differential baseline captured in system TEMP rtb-is-oos-parity-bktn7vcz before source edits.

T2 evidence: 408 passed, one existing Starlette/httpx deprecation warning; Ruff import-order findings fixed. Full analyzer JSON output (102514 bytes), exception type/message, stderr and exit code identical against base for captured fixture and exact operational IS archive; TEMP rtb-is-oos-parity-bktn7vcz. Runtime N/A for extraction-only behavior; fresh-process no-reporting/no-tester import check passed. Rollback: revert this extraction unit; original interfaces unchanged. Moved code exceeds advisory400 because splitting adapter/value types from re-exports breaks dependencies; no formulas changed. Native assess unassessable at harness default root (untracked scan limit); RDD off, independent T4 required. A tracker encoding mistake was detected and corrected before commit; subsequent text reads explicitly use UTF-8.

### L6 — T3 own-archive parity and self-checks
RED: public GET tests for both approved/rejected first reached the real archive path and failed because the 20 evidenced supporting fields were absent (2 failed); a preceding fixture setup failure was not RED evidence. GREEN: the same two tests passed after using shared summary/pairing/extremes helpers and existing metric semantics. A test expected stagnation8 days incorrectly; the fixture advances entries by4 days, so its first high to final high spans12 days, and the expectation was corrected without changing calculation code.

The first focused six-module run reported327 passed/5 failed, all five byte-purity checks exposing unclosed disposable SQLite fixture connections and deferred WAL checkpoints, not writes by the GET reader. The single self-review correction batch explicitly checkpoints/closes the fixture before snapshots and withholds empty-sample paired counts/streaks rather than inventing zeros; targeted checks10 passed. Final focused rerun333 passed/2 warnings (Starlette/httpx deprecation and existing TesterDeal collection warning); no failures remain.

Existing reporting/analytics regression batch394 passed; initial extraction batch408 passed. Full102514-byte helper JSON, exceptions, stderr and exit code remain identical to base. Live actual API base-versus-change GETs both return200/exit0 with identical stderr and byte-equivalent complete final_oos/historical_reported_oos objects; current live DTO equals the changed TestClient route response. No persisted backfill, snapshot, authority or verdict is created.

The requested node --test command was invalid for these Vitest suites and the worktree lacks dependencies; it failed with ERR_MODULE_NOT_FOUND. Coordinator authorized a TEMP frontend copy plus dependency junction to primary frontend/node_modules, strictly for reads, with cacheDir/cache/temp outputs redirected. The first TEMP attempt correctly refused its incomplete repository layout; after copying actual backend/src without bypassing that guard, existing Vitest runner106 passed/3 documented offline-core skips. Primary dependency file size/mtime snapshots over4411 files remain identical. No installs or lockfile changes.

Authorized preview root: system TEMP rtb-is-oos-parity-bktn7vcz/preview; PID431732, port62197, started2026-10-22T02:26:40.336670Z. Ordinary create_app routes and admitted existing evidence only; lifespan=off was separately authorized solely to avoid copied job records reconciling real owners, so this is not production lifecycle proof. Source/evidence copy hashes, exact argv and20-row before/after matrix are in manifest.json/matrix.json there; backup DB bytes unchanged. Parent owns cleanup; no scratch removed. Preview was frozen before a final nonsemantic line-wrap lint correction; final manifest refresh/relaunch belongs to parent if exact byte-identical post-commit runtime is required.

T3 rollback boundary: revert the archive-detail enrichment, count alias selection, supporting tests and BACKTESTING section; T2 compatible pure calculation extraction can remain independently. Publication and production restart remain unauthorized. Independent T4 and coordinator Playwright acceptance are still pending.

T3 final local checks: touched-path Ruff clean, JS syntax clean, git diff --check clean; no broad/native/EA suite run. Applicable focused suites ran via background execution because observed runtime exceeded30 seconds; exact foreground command body and exit/output retained in tool job logs. The final suite included the fresh-process API import guard. T4 independent verification and final-byte runtime refresh remain coordinator-owned, not completed by this worker.


### L7 — T4 verification and acceptance closure, 2026-10-22 UTC
T4 is complete for S1–S3; publication still awaits explicit user authorization. Earlier next-step/pending statements in L2–L6 describe their historical checkpoints, not the current task state. No production fixes were needed.

**Independent verifier:** dispatch `ctx_b83ec4c46d97` returned NO REPRODUCIBLE BLOCKER for S1–S3 and risk items2/3; report and original probes are at `C:/Users/Administrator/AppData/Local/Temp/2/rtb-parity-verify-7ba37c760bbb4feb971f6b2ba3b77243/verifier-report.md` and sibling `test_independent.py`. Its20 backend tests and86 frontend tests passed, with3 documented offline-core skips. Full final_oos and historical_reported_oos DTOs match baseline; DB/archive SHA256 unchanged; shared stdout/stderr/exit and19 moved definition ASTs unchanged. The first default Vitest attempt refused missing scratch interpreter before tests; corrected explicit offline-core invocation passed, not a source fix.

**Coordinator acceptance:** independently reran existing approved/rejected20-field API tests:2 passed/39 deselected/1 existing deprecation warning. Refreshed preview source bytes match `ca0114bd`380/380. MCP Playwright observed identical20 supporting labels across IS and historical OOS, grouped9/5/6, all IS values populated, and no console errors/warnings. Both complete OOS DTO objects equal live8010 baseline; copied DB SHA256 `da70cc89997a1ea056c79c82a98132912f43c2dd04d677805b19a47e17d0bdcc` remained unchanged after GET. Values: gross averages139.24/-47.17, net averages143.47/-45.61, net extremes160.62/-89.31, DD498.21/4.39%, stagnation372.99 days, streaks2/8, closing deals122, deal rows244, paired wins37, net wins30.33%, mean/median duration6.03/2.53 days, balance11431.38.

**Preserved independent probes:** extended the existing disposable archive helper with explicit profits and reused its close/checkpoint boundary, without changing production code. Five collected public API cases now preserve genuinely distinct gross/net wins for both verdicts, receipt-hash corruption, a wrong-symbol archive whose report/receipt/outcome digests are all rebound, and a nonempty sample without winners. Each asserts HTTP200, exact values or refusal, missing retained snapshot, and unchanged DB/archive SHA256; no duplicate report-byte-hash/attempt/window/parameter cases were added. This preserves previously observed probes, not a new RED claim.

Command from the isolated worktree (primary pinned interpreter; PYTHONDONTWRITEBYTECODE=1; PYTHONPATH=backend/src):
```text
C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider --basetemp C:/Users/Administrator/AppData/Local/Temp/2/gpnsVM7K/rtb-parity-t4-closure-yi3e8ufm/pytest
  backend/tests/test_api_final_results_report.py::test_api_archive_keeps_gross_and_net_winning_populations_distinct[approved]
  backend/tests/test_api_final_results_report.py::test_api_archive_keeps_gross_and_net_winning_populations_distinct[rejected]
  backend/tests/test_api_final_results_report.py::test_api_archive_rejects_receipt_hash_or_rehashed_foreign_symbol[symbol]
  backend/tests/test_api_final_results_report.py::test_api_archive_rejects_receipt_hash_or_rehashed_foreign_symbol[receipt_hash]
  backend/tests/test_api_final_results_report.py::test_api_archive_with_no_winning_sample_preserves_absence
```
Observed:5 passed/1 existing Starlette/httpx deprecation warning, exit0,6.29 seconds. Command argv, stdout/stderr retained in `C:/Users/Administrator/AppData/Local/Temp/2/gpnsVM7K/rtb-parity-t4-closure-yi3e8ufm/command.json`, `pytest.stdout`, `pytest.stderr`; pytest scratch is its `pytest/` child. Nothing deleted; parent owns scratch cleanup. Changed-Python Ruff and git diff --check passed. Native assess was rooted to this worktree and returned reviewDue=false, RDDoff, self-verification only; no native review or receipt created.

Closure slice: tests and this tracker only; rollback removes these preserved probes/helper parameter and closure record without altering T2/T3 behavior. No full-suite rerun, new reviewer, install, production process/data operation or native EA execution. The authorized lifespanoff preview is route/UI evidence, not full production/native lifecycle proof. Local verification closure commit is authorized; push, PR, merge and production restart remain unauthorized at this historical checkpoint.

### L8 — Main publication authorization, 2026-10-22 UTC
Coordinator question verbatim: "Autorizas el merge y push a la rama principal?"
User reply verbatim: "si".

This separately authorizes ordinary Git fetch, ancestry-safe merge and normal `main:main` push for `https://github.com/ramtraderbook/RTB-MT5.git` using its configured HTTPS authentication. It does not authorize unrelated commits, force, reset, rebase, hook/protection bypass, credential discovery, PR creation, production/API restart, native execution, scratch deletion, or branch/worktree removal. Historical publication restrictions in earlier log entries describe their original authority boundary; this entry records the later explicit decision.

Delivery preflight: primary main and index/tracked tree clean at `1205403410e99ae55d85b5b8c4c9923a9c3eef45`; feature tracked-clean at `200a5bf23825d89592d27aef5a1ee899cafe7222`. Normal `git fetch origin main` exited0; FETCH_HEAD and origin/main remained that same main commit, with no pending remote changes. Main and origin/main are both ancestors of the verified feature. Configured hooks directory contains only inactive `.sample` hooks. The only unpublished commits are the three verified feature work units plus this authorization-only tracker update.

Production and test bytes must remain identical to `200a5bf2`; only this tracker may differ. No runtime/full-suite rerun is needed for identical verified bytes. Use fast-forward-only merge with ignored-file overwrite disabled, normal push, then independently compare local main, origin/main and `git ls-remote origin refs/heads/main`. This authorization record is not a claim that a remote publication has succeeded; record exact observed delivery hashes and command outcomes in project memory only after verification. Preserve all unrelated untracked files and running workloads, including existing preview384344/62197 and all TEMP roots; denied cleanup must not be retried.
