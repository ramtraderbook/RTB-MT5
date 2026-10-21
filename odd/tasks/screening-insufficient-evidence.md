# Classify insufficient screening evidence without weakening rejection gates

Status: CLOSED — scoped CODE-ONLY correction independently verified. No native execution or historical result rewrite. No native execution, backtest replay, operational database access or historical result changes.

## Authorization
The operator explicitly approved correcting only the insufficient-evidence error handling. Preserve the EA, nine inputs/eight fixed, minimum30 and all economic criteria. No further MT5/Model1/Model4/OOS, source generation, campaign/profile work, refunds/retries, publication or commits.

## Observed defect and intended scope
The authorized native attempt completed13 grid executions with6 trades each against30. The authenticated whole-grid sufficiently-measured-loss check correctly refused an economic rejection, but campaign/staged_optimization_gate.py raised an unclassified ValueError. The existing caller did not translate it, so jobexit1 projected technical_execution_failure rather than typed insufficient evidence.

The narrow candidate correction is to raise the existing NoSelectablePointError only at the logical not-sufficiently-measured-finite-loss branch. Do not catch all ValueError or change authentication/refusal conditions. Existing driver NONRETRYABLE_INCONCLUSIVE, CLIexit4 document and mission classifier must be verified end-to-end: insufficient evidence, no selected point/promotion, no retry, no economic rejection. Adequately measured finite negative grids must still reject; valid selectable grids must still promote; unknown/integrity errors must not be relabeled.

## Edit surfaces
Production: backend/src/rtb/campaign/staged_optimization_gate.py only.
Regression candidates: backend/tests/test_screening_metric_rejection.py, backend/tests/test_orchestrator_launcher.py, backend/tests/test_unattended_mission.py.
No other production files without a concrete mapped blocker and a reconciled plan. Preserve existing dirty bytes/EOL and unrelated tests.

## Tasks
- [x] IE1 — Captured exact dirty before-images; observed3RED/16passing controls; applied one import/one typed raise; focused19/19GREEN, Ruff4/4compile and exact AST/raw preservation passed.
- [x] IE2 — Fresh independent429/429 targeted compatibility tests PASS, no failures/errors/skips/deselections; Ruff4/memorycompile4/exactAST/API-import guard/integrity/rejection/promotion/nonretry/mission classification verified.
- [x] IE3 — Materialized final-verification.json and parent readback:429 distinct targeted passes,304changedlines,4finalpins, noNative/historyrewrite; closed task/mirror/todos with explicit non-global/non-live scope.

## Checks and routing
One bounded writer; verification commands through gentle-ai-verify. Writer first writes TESTS ONLY, then waits for observed RED before touching production. Python3.14 locked .venv interpreter-B/PYTHONDONTWRITEBYTECODE1; cache-free explicit pytest targets, child100s/tool120s, small chunks as needed. No native opt-ins, SDK initialization, server bootstrap or operational DB connection. Synthetic TEMP databases/authenticated report fixtures are allowed; they are never native evidence.

Before first source write save byte-exact preimages and hashes under backend/var/diagnostics/20261020-screening-insufficient-evidence-001. Protect the frozen EA/kernel/current and historical native DB/WAL/SHM bytes without connecting, prior source351/current359/parked21/reference artifacts and all active native input/result/report files. After correction exclude only the authorized changed paths when comparing the protected baseline; report exact changed files/lines. No EOL normalization for source/native authentication.

Applicable deterministic behavior tests must witness the existing plain ValueError as RED, then the intended typed stop as GREEN. Extend coverage to the existing exit4/native-document/mission insufficient-evidence route, not only the local exception name. Keep the old generic integrity refusals and finite sufficiently-measured negative rejection behavior explicit. Do not loosen existing expected-exception tuples across unrelated corrupt-input cases.

RDD remains user-owned/off. After delegated writer return use ASSESS; if unavailable/unassessable treat as high risk with independent checks. No automatic commit under the current operator restriction. No full-global-suite claim from focused checks.

## Historical boundary
Native mission mission-6ed42881f1b14af2868768b95e69035e remains NEEDS_DECISION/technical_execution_failure; job90198d06112844919a4bf4e5ac9a066b remains failedexit1. Its18Model1/1drive reservations remain SPENT, Model4/OOS0; candidateBACKTESTED/no selected point. The old run is not rewritten or resumed. Code correction does not make six operations sufficient or improve profitability.

## Evidence
Pending baseline, RED, GREEN and independent verification.

## IE1 baseline and test-only stage
Verifier authenticated byte-exact dirty before-images for the production gate and3candidate test files (allCRLF), branch/head metadata, native quiescence and frozen history. Before baseline351/359/21/9 references and164 files rechecked zero drift; no operational DB connection. Optional baseline pytest omitted; no pre-change GREEN claimed. Two evidence-script errors recorded without source/native mutation.

Single writer then changed TESTS ONLY in the3allowed test files. Added authenticated underfloor6-versus-sealed10 fixture regression (same predicate as native6-versus30, no criterion change); zero-trade/zero-DD typed inconclusive expectations split from nonfinite parse refusals; real retry/classifier/launcher exit4 controls; mission insufficient-evidence projection/replay control. Fixture mutation can target each TEMP sealed report; IF EXISTS trigger drop is test-only and needs independent compatibility review. Expected3 local gate RED; existing typed-route controls should already pass. No test execution/production edit yet. Review estimate about200testlines; exactdiff/counts pending verifier. Layered controlled tests are not claimed as native end-to-end reproduction.

## IE1 observed meaningful RED
Independent actual19nodes:3FAIL/16PASS, no collection/import/fixture/API errors. All3expected failures reached original gate405 plain ValueError after signed report/candidate/code/profile/metric authentication, not the intended NoSelectablePointError. Underfloor6-versus10, zero trades, zero DD are witnessed; no floor change.16controls pass:8integrity,2nonfinite parse,2measured negative rejection,1valid promotion and3typed retry/launcher/mission projections. Run15.78swall/15.04spytest; collection3.15s; child100/tool120s. E/red001/{results,collect-command,run-command,preservation}.json andlogs/XML retainactualevidence. Exacttestdiff+291/-10=301lines, notwriter200estimate; stillwithin400lineunit. ProductionSHA d689ecd9… remains baseline unchanged; all4CRLFpreimages authenticated, current4CRLF, native160stable/reference351/359/21/9 stable/CIM0. No Native or operationalDB access. Minimal production edit now authorized: one logical typed raise plus its import only.

## IE1 production correction applied, GREEN pending
Single writer changed only campaign/staged_optimization_gate.py: existing NoSelectablePointError import plus the one logical screening-loss raise, preserving its exact message and every condition/integrity refusal/sibling branch. No other production/test edits; CRLF readback passed. No test/lint/runtime commands by writer. Same19targetnodes and targeted lint/diff validation must run before IE1 closes; independent compatibility remains IE2.

## IE1 focused GREEN
Independent same19nodes19PASS/18.86swall. Ruffcheck4pathsPASS0.16s; in-memorycompile4/4; no bytecode. Whole-module AST differs ONLYbyexisting typed-error import and logical raise class; predicate/message/integrity/sibling branches identical. Exact combineddiff304lines: gate+2/-1, screeningtests+94/-10, launchertests+147/-0, missiontests+50/-0. All4CRLF, tests equalRED-stage hashes, exactpreimagesauthenticated. GateSHA5ee28828e277be227dd21c7d9070c42a13a231bc34e6b1d5cc0e0b15899b7c46. Protected350/350/current358/358 excluding only authorizedgate, parked21/21/cohort9/9/native160 unchanged; historicaljobfailedexit1 retained. E/green001/{results,commands,diffsummary,preservation}.json/authored.diff holdsactualevidence. One verification-script assumption error occurred before tests, corrected without source changes. No Native/operationalDB access. IE2 broader compatibility and independent semantic review remain pending.

## IE2 independent compatibility results
Fresh independent verification completed all8 requested modules in13explicit<=35-node chunks:427PASS/0FAIL/0ERROR/0SKIP/0DESELECTED,264.09s total; everychild100s/tool120s. Modulecounts screening16/staged81/producers56/approval29/launcher64/mission53/outcomes14/permissions114. Ruff4PASS/memorycompile4/ASTexactsingleimport+raise/API-import structuralguardPASS/CIMempty. Real current layered typed route and integrity/economic rejection/promotion/NaNInf preservation independently reviewed. Native160/protected350/current358/parked21/cohort9 and1428source .py/.pyc entries unchanged during verification; all4CRLF/preimagesauth/exact304diff. Evidence E/independent001 results/commands/chunklogs/XML/preservation/compile-diff/semantic-review/authored.diff. Caller grep found2 additional relevant test_orchestrator.py nodes; they are source-reviewed but NOTYETexecuted, so IE2 remains in progress pending this bounded final check. No Native/DBconnections/historyrewrites/code edits.

## IE2 final additional caller closure
Both discovered TestOptimizationWinnerProjection caller nodes passed:2/2 in3.70spytest/4.55swall, child100s/tool120s. Combined distinct targeted compatibility429=427+2; the earlier focused19 are a subset and are NOT added again. No global-suite claim. Extra evidence E/independent001/extra-callers001. Fourcurrenthashes/native160/protected350/current358/parked21/cohort9/514protectedpaths unchanged, operationalDBbytehashONLY. Prior Ruff4 remains applicable unchangedsource. No blockers or missing requested applicable checks. IE3 now materializes and reads back final evidence; no new implementation/native work.

## Final closure
E/final-verification.json statusPASS_SCOPED_CODE_ONLY materialized from actual independent evidence and read back by parent:429distincttargetedpasses/diff304/finalpins4/nativeNONE/historyRewritefalse. Focused19areincludedin429, notadded. Sameoriginalpredicate/message/floor/authentication; future insufficient authenticated screening loss follows existingnonretryableINCONCLUSIVE/exit4/native subject-bounddocument/MissionINSUFFICIENT_EVIDENCE. Sufficiently measured negative rejection, valid promotion and unknown/integrity technical refusals remain.

All3tasks complete. Tests and Ruff/compile/structural checks pass; no pending requested applicable checks. Global suite/frontend/browser/liveNativeE2E were not run (backendtype-only,Nativeforbidden); no Native review receipt claimed withRDDoff/ASSESSunassessable8MiBinventory, independentHIGH-riskplanfulfilled. No commits/staging/publication. Original nativejobexit1/missiontechnicalfailure/history18M1+1drive/sixtrades30floor/noM4/OOS remain immutable and unchanged. The correction applies to future handling only and grants no replay, rule relaxation or financial/demo approval.
