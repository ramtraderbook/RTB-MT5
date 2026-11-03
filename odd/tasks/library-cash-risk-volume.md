# Validate bounded cash-risk library reuse
Fix only the read-only volume compatibility rule, then resume the already-authorized H4 RUN; no EA/economic-policy or historical-record changes.
Branch fix/library-cash-risk-volume; base ebb18a097c6eb6218a0dc9d3166d8fc12cc2ec17; ask-on-risk, forecast ~280 authored lines in one code/test/docs unit. Pinned Python3.14/pytest and ruff.

## Specs

- S1: Authorization question: "¿autorizás corregir esta validación del programa, con tests y sin cambiar la EA ni debilitar los controles de riesgo, para continuar H4?" Human response: "si".
- S2: Original continuation request: "pero siempre debes responder como te digo!!!\nahora cambiemos el tiem frame a 4H y con todas las demas anteriores configuraciones!!!!". Existing configuration and approvals: `odd/tasks/run-eurusd-h4-momentum-elder-library.md` in the primary workspace, S1-S4; EA/risk/source/manifest and old H1 verdict stay unchanged.
- S3: Reproduced refusal (evidence, not a new policy): "volume_prerequisites: unknown -- this version's published contract declares no lot bounds, so no volume minimum, maximum or step can be checked against it". Fix the cash-risk prerequisite with original immutable sizing bounds and selected native profile; no invented fixed lot or PASS.

Derived checks for S1-S3: public preview on isolated fixtures must accept a usable broker-grid volume within the original cash-risk envelope; unknown original/profile/bounds stays fail-closed; disjoint/no-grid envelopes refuse. Preserve existing fixed-lot behavior and the separate native qualification requirement. Preview remains read-only. This establishes prerequisites, not that USD50 can size every future stop or caps realized loss.

## Tasks

- T1 [S1,S3] inline, done; public-preview regression RED observed: exit1, unknown != compatible, one failed test before production edit; commit19be7f07.
- T2 [S1-S3] inline, done; minimal cash-risk branch/module docs implemented, focused GREEN13passed plus ruff/diff--check passed; shared regression is T3 verification; commit19be7f07.
- T3 [S1-S3] inline + independent gentle-ai-verify (Risk item3), done; shared regression1059passed(job-8exit0), independent15passed/no severe findings, differential checked, ruff/diff--check passed; RDD off/unmanaged; commit19be7f07.
- T4 [S2] inline controlled activation, done; active source/test bytes equal verified worktree, unrelated frontend hashes preserved, active13tests pass and native LONG/SHORT previews qualified/executable; commit19be7f07.

Risk: item 3 — shared compatibility criterion is consumed by preview/materialization and fixed-lot clients; preserve their unrequested behavior. RDD off, no native review started.

## Log

### L1 — Authorization (verbatim)

Assistant: ¿autorizás corregir esta validación del programa, con tests y sin cambiar la EA ni debilitar los controles de riesgo, para continuar H4?
User: si

### L2 — Isolation and scope

Maintenance worktree `.rtb-maintenance/library-cash-risk-volume` created from the primary clean backend HEAD and registered in the session. Primary branch feat/pipeline-closure-report-06 and unrelated frontend/report edits are preserved. No native RUN is active. Allowed source edits: backend/src/rtb/strategy_library/preview.py; tests backend/tests/test_strategy_library_cash_risk_volume.py (reuse existing fixture helpers, no production-state tests); documentation in preview module/this task record. No migrations, dependencies, kernel, EA, permissions, metadata/manifest changes or foreign-process control.
Native operational refusal already reproduced against exact qualified version and new H4profile with zero campaigns. Current criterion only accepts exposed lot inputs or an original positive pinned lot; fixed_cash_risk correctly uses an unused0 fixed-lot sentinel. The original frozen risk envelope and target broker volume contract must be checked rather than fabricating a lot.
The bounded correction will intersect original declared sizing clamps (where present) with native broker bounds, require at least one broker-grid point, keep absent original/both clamps/profile unknown, and retain runtime cash-risk sizing/fail-closed behavior. The shared fixed-lot path stays byte/behavior-equivalent; it never rounds a requested fixed lot.
One feature commit holds code/tests/docs; a small follow-up tracking closure may record that commit. No push/PR/merge authorized or planned. Verified maintenance diff can be applied locally to the same primary source/test paths for fresh native MCP processes, preserving unrelated changes; API server restart is not implied.

### L3 — RED observed

Before any production edit, pinned Python pytest of test_cash_risk_uses_original_bounds_not_an_unused_fixed_lot exited1: criterion.status was unknown instead of compatible. One failure, no setup error; existing Starlette/httpx deprecation warning also emitted. New fixtures use public preview and isolated store, query_only/readback/counter/artifact checks; no production DB or MT5.

### L4 — Initial GREEN

New public-preview regression file passes13tests with unchanged existing Starlette/httpx deprecation warning. Checks cover positive envelope, inclusive one-grid-point boundary, disjoint/no-grid refusal, one-sided clamps, historical unbounded/missing profile unknown, separate qualification gate, fixed-lot pin/off-grid behavior and read-only artifacts/counters/publiccatalog. Ruff check of touched source/tests and git diff --check passed. Shared library/perms regression suite launched as background job-8; result pending. Differential public-interface baseline comparisons and independent verifier remain pending; no active-source application yet.

### L5 — Differential and verification routing

Isolated Gitarchive copies of the full base and changed source ran the same ephemeral public HTTP/MCP probe under pytest isolation; both exited0, stderr identical. Full fixed-lot (ongrid/offgrid) payloads are identical. The missing-target MCP materialization refusal is identical for every case. All non-volume preview criteria and qualification values are identical. Only requested cash-risk results change: a valid bounded envelope unknown -> compatible/executable, a no-grid envelope unknown -> incompatible/non-executable. Evidence (primary workspace): .rtb-maintenance/cash-risk-diff.BwW26I/{base,change}.{stdout,stderr,exit}, comparison.json; synthetic fixtures, not native execution or full materialization success.
Read-only gentle_review assess with risk-item3 escalation returned risk high and the RDD-off self-verification plus independent-verifier plan. Its native candidate was unassessable because the new test/task files are untracked (no native review or approval claimed). Independent verifier will inspect the explicit authorized source/test/spec paths and run bounded existing tests; shared suite job-8 still awaits its completion event.

### L6 — Independent verification observed

gentle-ai-verify task mvvevu0w-5-8c3v returned no severe findings. Verdicts: S1 met; S2 preservation met, native H4 continuation pending; S3 sizing prerequisites met. Frozen source/test SHA bytes matched its tested scratch copy. One independent pytest check (new cash-risk file plus existing pinned-lot checks) exited0:15passed,111deselected,1existing Starlette/httpx deprecation warning,13.02s. No skips, retry or native execution. Original-design guards, positive finite ordered sizing model, scoped READY-profile authority, qualification and materialization rechecks were inspected; read-only guarantees checked. Optional additional probes were suggestions, not findings; no correction round needed. Broad job-8 completion remains pending and was not claimed by verifier. Its out-of-project scratch copy was retained by the worker, not removed by parent; no production data involved.




### L7 — Shared regression complete

Job-8 exited0:1059passed,1existing Starlette/httpx deprecation warning,792.59s. All18strategy-library test modules and permissions checks ran under default nonlive selection; no native execution/full-project-suite claim. Source/test stayed frozen during this suite and independent verification. T3 complete; conventional feature-branch work-unit commit and controlled source/test activation now proceeding, unrelated primary files excluded.

### L8 — Controlled activation and closure

Verified behavior/tests/docs committed as19be7f07 (226insertions/1deletion, no attribution). Applied only preview.py and new test file to primary after checking old target matches the base; exact new bytes equal verified worktree. No branch merge/reset/push/API restart. Four unrelated frontend fileSHA hashes are unchanged (primary .rtb-maintenance/cash-risk-application.json). Primary source/test edits remain local and uncommitted there; feature-branch commit is the source unit.
Fresh native read-only H4 previews for both LONG and SHORT now return compatible/qualifiedtrue/executabletrue/no blockers for the same exact version/manifest. Selected profile1 SHA07393eee24f2bded0e0e66487c85736f775a4b1d8f1b9eb6d8650e1c38c92d76 accepted all declared H4windows; campaigncount0 and connectionchanges0. Preview proof and selected-profile.json saved in H4 evidence. An initial evidence-export command exited1 after both successful previews because ExecutionProfileRecord has no period attribute; corrected only the export to name the validated requested period. No native gate failed and no campaign was written. Active new regression file then passed13tests once, same existingwarning.
Maintenance tasks complete; operational H4 preparation resumes under its own tracker. Risk:item3(shared preview/materialization contract); self-tests,differential,independent verifier completed. RDDoff/unmanaged; no native-review approval claimed. Native RUN/full-project-suite/live acceptance are not claimed by this maintenance proof.
