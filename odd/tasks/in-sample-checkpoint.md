# Stop canonical research after the in-sample measurement

Status: Complete, scoped code-only. SC3 aggregate759 selected tests passed; no Native execution or EURUSD result.

## Outcome
An explicit optional `stop_after_in_sample` boolean in the existing pipeline profile stops the canonical driver at persisted BACKTESTED, before optimization, robustness, Model4 or OOS. Omission/false preserves normal behavior. The pause is an operator decision, never economic rejection, approval, budget exhaustion or a synthetic measurement.

User approved this bounded core change to enable the pending EURUSD H1 2022-2024 comparison. This is code/tests/docs authorization, not a fresh Native execution window. Original and portable H1 BB-ATR sources, research evidence, operational databases and kernel stay untouched. No commits/staging/push under the existing restriction.

## Contract
- Strict boolean only: reject explicit null, numbers, strings, objects and lists before dispatch. Default false. Propagate profile -> PipelineConfigs -> native driver via existing composition; no new CLI root, wrapper, migration or state.
- At BACKTESTED, check the knob before entering `_step_backtested`, grid generation, native reservations or downstream calls. Cover fresh completion and resume at that state. Preserve IS rows, reports and native economic verdicts.
- If a candidate is already beyond this checkpoint, refuse this incompatible requested scope before any further dispatch; never silently ignore the knob, downgrade, remeasure or claim an earlier stop. Existing terminal outcomes remain unchanged.
- Use the existing OPERATOR_DECISION_REQUIRED outcome with distinct retry hint `confirm-in-sample-checkpoint`; retain truthful BACKTESTED state.
- Progress must identify this checkpoint, not label it screening or OOS consent. Subject-bound native terminal evidence must project mission NEEDS_DECISION with a distinct reason, not INSUFFICIENT_EVIDENCE/approval or an ACTIVE polling loop. Existing screening classifier remains behaviorally unchanged.
- Resume is a new explicitly authorized invocation with the knob false; no automatic continuation or claim to have changed immutable campaign pins.

## Tasks
- [x] SC1 — Strict default-off profile/config propagation and native guard implemented. Driver behavioral RED3FAIL4PASS -> GREEN7; focused27PASS, config/front72PASS1native-deselected, compatibility15PASS, Ruff clean. Original/portable/kernel pins unchanged. No commit or Native.
- [x] SC2 — Older loader strict flag propagation, distinct progress, new exact subject-bound native classifier and persisted-BACKTESTED mission NEEDS_DECISION projection. Observed11behaviorRED5controls ->36focusedGREEN; bootstrap60PASS, mission59PASS, projection22PASS, Ruff. SC1/MQL/kernel pins preserved; no Native.
- [x] SC3 — Independent aggregate759 selected IDs passed (217 retained by byte/AST proof +542 newly executed), no selected failures/skips/timeouts;1 native-marker deselection remains unrun. Synthetic serializer/classifier/mission/client chain11PASS, Ruff/AST/coldAPI checks,18pins stable. Parent reread report and rehashed original/portable source successfully. No Native or same-candidate profile-bound whole-mission E2E claim.

## Routing and scope
Single writer per unit. SC1 candidates: `backend/src/rtb/pipeline_config.py`, `backend/src/rtb/orchestrator/models.py`, `backend/src/rtb/orchestrator/driver.py`, and focused existing/new tests. SC2 candidates: `backend/src/rtb/orchestrator/__main__.py`, `backend/src/rtb/operator_jobs/native_outcome.py`, `backend/src/rtb/mission/__init__.py`, narrow projection tests. Derive exact writer surfaces before dispatch. Preserve dirty preimages and EOL. Review work per behavior unit, target <=400 diff lines; stop before unexplained expansion, no code golf.

## Checks and evidence
Synthetic TEMP databases and fake tester/provider boundaries only. Pinned Python3.14 .venv -B, bytecode disabled, cache-free pytest; bounded foreground checks <=100s child /120s tool, no full suite or Native opt-ins. Genuine RED: first config behavior, then driver behavior after config accepts the flag, never TypeError from an unsupported constructor. Check strict booleans, early/resume stops, already-past refusal, false/omitted compatibility, native document identity and terminal reason. Native assessment off/unassessable -> independent high-risk verification. No test/source claim equals MQL compilation or an executed EURUSD backtest.
Evidence root: `backend/var/diagnostics/20261021-in-sample-checkpoint-001/` (inert evidence only; identifiers here are not campaign authorizations).

## Initial mapping
`rtb/pipeline_config.py` (root package, not orchestrator subpackage) already composes `PipelineConfigs`; CLI and staged service reuse this. Driver BACKTESTED branch is the single pre-optimization boundary. Existing screening pause comes after M1 robustness, and OOS=false after possible Model4. CLI progress currently treats unknown operator retry hints as screening. Native screening classifier recognizes OPTIMIZED only; a new narrowly bound in-sample classifier is required rather than mislabeling or widening existing acceptance.

## SC1 evidence
`sc1/report.md`: exact400-line source/test unit (37profile/38models/63driver/70configtests/192drivertests), 5modified files; fronttest untouched. Writer exceeded220testline aim by42 but met400scope cap; retain checks, do not code golf. PhaseA20reportedfailures include10unsupported-constructor TypeErrors: do NOT count them as10meaningful behavior RED. PhaseB after config support observed3real driver failures (fresh/resume wrongly reached gate rejection, past-stage scope did not refuse) and4controls; then7GREEN. Fresh case reserves1MODEL1 for actual IS; only downstream/grid reservations must be0. Parent ASSESS unavailable due deterministic untracked-size limit; independent high-risk verifier remains mandatory. Legacy bootstrap loader still rejects the new top-level field; SC2 must close this before canonical preparation is called ready. Distinct progress/mission pause still not wired, whole feature not ready.

## SC2 evidence and routing deviation
Writer reports source143/test309 total452 diff lines, exceeding400 hard stop by52 without stopping first: routing defect retained, not silently accepted as within budget. Preserve checks and split independent review into (a) source/progress/loader/mission behavior and (b) pure malformed-evidence refusal matrix. Do not rewrite/golf/drop tests to hide size. Worker mentions a revert/re-apply cycle in already-dirty mission source/tests; SC3 must first audit its evidence/preimages for exact preservation before functional checks. No permission for destructive Git recovery or historical rewriting is inferred. Pure classifier now requires divergence key present AND None; absent is not accepted as None.
`docs/IN_SAMPLE_CHECKPOINT.md` documents opt-in/strict types, actual pause, unchanged verdicts, already-past refusal, explicit future authority and non-Native verification limits.

## SC3 interrupted verification
Initial SC3 preservation audit proved exact dirty source/test preimages and protected MQL/kernel pins. One unintended raw `research.db` hash read (no SQLite connection/write) stopped that verifier; continuation excludes operational DB bytes and sidecars entirely. SC3-final then observed217unique selectedPASS/1FAIL/541notrun; actual native serialization -> classifier -> mission/client synthetic checks11PASS, Ruff/AST/compile/coldAPI import passed,18pins unchanged. Existing driver test at4116 supplies a minimal config without the newly defaulted field; AttributeError atdriver5314 precedes expected divergence pause. Determine whether fixture-only, then preserve all original behavior assertions. Correction worker mvhgzdoy-fh-3qbs was cancelled after4turns/9toolcalls, without a completed result; inspect current edit/evidence state before continuing. No Native work was launched. Old stop/failed evidence remains retained.

## Final scoped verification
`sc3-complete/final-report.md` and per-ID/XML provenance close the prior fixture failure: exactly one added defaultFalse on a minimal SimpleNamespace, real PipelineConfigs already defaultedFalse; original assertions/other AST unchanged. Writer repairRED1->GREEN1 +7focusedPASS; independent fixed-nodeGREEN andremaining541PASS. SC2 current-content preservation is proved; absence of unrecorded historical shell commands is not. Earlier accidental rawDBhashread/noSQLite/noWrite and all stop/failed logs retained. No current operational DB read was used in final verifier. SC2 reported452diff lines, independent aligned419 (19 over400), routing deviation remains recorded, not hidden. Same-candidate whole-mission fake-profile E2E was not run; tests use separate seeded candidates and fake providers, not Native.
No commits or RDD approval; RDD remains off/ASSESS unassessable. Completion is code-only and enables, but does not authorize or execute, the EURUSD comparison.

## Linked work
`odd/tasks/h1-bb-atr-instrument-portability.md` IP1/IP2 complete (56 scoped tests); IP3 waits for this checkpoint before EURUSD preparation. No actual EURUSD design/config/profile/grant/mission/native attempt exists.
