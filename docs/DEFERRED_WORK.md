# Deferred work: canonical project register

**Updated:** 2026-11-30. This is the canonical register of current open deferrals; other documents are evidence, not competing queues. Entries do not authorize implementation, operational activity, trading or changes to frozen evidence. Reopening requires the stated conditions and any separate authority. The [historical snapshot](archive/deferred-work-history.md) retains the previous register, including completed and rejected work.

Items marked **to re-verify** have historical evidence but no established current closure in this review; they are retained rather than assumed closed. Conditional design exclusions and their reopening rationale are maintained in [NON-GOALS.md](NON-GOALS.md), not scheduled as work here.

## Authoring D1-D5

| ID | Deferred work and why | Reopen when | Evidence |
| --- | --- | --- | --- |
| D1 | Measure interpretation, authoring, compilation, verification and repair: intent fidelity took precedence over optimization. | Bounded measurement is authorized to identify the bottleneck. | [Author-intent decision](../odd/tasks/author-intent-confirmation.md#deferred-register--not-authorized-for-implementation) |
| D2 | Proven skeletons and repair feedback: author-quality work is separate from the delivered strategy library. | Repeated error classes and families are measured and the scope is approved. | [Author-intent decision](../odd/tasks/author-intent-confirmation.md#deferred-register--not-authorized-for-implementation) |
| D3 | Independent semantic verification, initially for one strategy: it needs independent design and consistent data. | A strategy and independent expected-behavior source are selected and authorized. | [Author-intent decision](../odd/tasks/author-intent-confirmation.md#deferred-register--not-authorized-for-implementation) |
| D4 | Reuse unchanged verification evidence: neither a performance need nor a complete equivalence contract is established. | D1 supplies evidence and an identity/invalidation design is reviewed; final verification must not be removed. | [Author-intent decision](../odd/tasks/author-intent-confirmation.md#deferred-register--not-authorized-for-implementation) |
| D5 | Restricted generator feasibility: arbitrary natural language is not a supported generator contract. | A feasibility investigation is separately requested and language and strategy limits are defined. | [Author-intent decision](../odd/tasks/author-intent-confirmation.md#deferred-register--not-authorized-for-implementation) |

## Results, monitoring and optimization

| ID | Deferred work and why | Reopen when | Evidence |
| --- | --- | --- | --- |
| P1 | Expanded joint-parameter robustness: additional combinations cost runtime; existing bounded optimization is distinct. | The user explicitly approves expansion. | [Results plan](archive/plans/model1-is-results.md#explicitly-deferred-not-canceled) |
| R1 | Monte Carlo enhancements beyond delivered functionality: additional scope was postponed. **To re-verify.** | A bounded scope is explicitly approved. | [Historical register](archive/deferred-work-history.md) |
| R2 | Richer sensitivity/robustness outputs and uniform rich snapshots for all optimization points: approved diagnostics and bounded selection do not imply this coverage. | Remaining scope is reconciled with delivered diagnostics and separately authorized. | [Results plan](archive/plans/model1-is-results.md#explicitly-deferred-not-canceled) |
| R3 | Predictive/control bands, edge-loss engine and new suspension/approval thresholds: these depend on prior result improvements and a separate decision. | Sensitivity/robustness improvements finish and the user explicitly approves the scope. | [Results plan](archive/plans/model1-is-results.md#explicitly-deferred-not-canceled) |
| R4 | System B raw-deal retention redesign and enhanced demo/live comparison: these must complement, not replace, the existing audit. | An evidence and presentation design is separately approved. | [Results plan](archive/plans/model1-is-results.md#explicitly-deferred-not-canceled) |
| R5 | Regular mark-to-market equity telemetry, daily returns and annualized risk-adjusted calculations: equity drawdown scalars are not a time series. | Collection and methodology scope is explicitly approved. | [Results plan](archive/plans/model1-is-results.md#explicitly-deferred-not-canceled) |
| R6 | R-multiple measurement and live slippage instrumentation: collection and operational scope remain undecided. | Measurement scope and operational authority are explicitly granted. | [Results plan](archive/plans/model1-is-results.md#explicitly-deferred-not-canceled) |
| R7 | Native MT5 optimization: a real native output fixture is needed before design. **To re-verify.** | Capture that fixture and authorize a design preserving RTB evidence and decisive validation. | [Historical register](archive/deferred-work-history.md) |

## Presentation followups

| ID | Deferred work and why | Reopen when | Evidence |
| --- | --- | --- | --- |
| U1 | Campaign candidate/result/blocked aggregates: no aggregate contract was specified. | An explicit aggregate contract is designed. | [UI design](archive/plans/ui-results-interpretation/design.md#deferred-not-part-of-core) |
| U2 | Pair-selected generated-comparison discovery: filenames do not establish a pair relationship. | A typed pair relationship is available. | [UI design](archive/plans/ui-results-interpretation/design.md) |
| U3 | URL filter persistence on the original interpretation surfaces: it was outside the UX scope, not absent from every page. | Separate UX scope is approved. | [UI design](archive/plans/ui-results-interpretation/design.md#deferred-not-part-of-core) |
| U4 | Audit raw-summary redesign, cross-surface theme/localization, extra statistical charts and multi-candidate scoring: these are separate product scopes. | Their scope is separately approved. | [UI design](archive/plans/ui-results-interpretation/design.md#deferred-not-part-of-core) |
| U5 | Monte Carlo chart tick precision: a non-blocking visual followup. **To re-verify.** | A bounded presentation correction is authorized after verifying the current rendering. | [UI verification](archive/plans/ui-results-interpretation/verification.md) |
| U6 | Comparison-table header scope: an accessibility followup, not a claim about all report headers. **To re-verify.** | Current affected headers are confirmed and a bounded correction is authorized. | [UI verification](archive/plans/ui-results-interpretation/verification.md) |
| U7 | Sparse WFO/sensitivity metric columns: partial availability needs a per-column design rather than a single detail flag. | Reconcile current diagnostics and agree the availability and expectancy contract. | [Report presentation](../frontend/report/README.md) |

## Operational and verification followups

| ID | Deferred work and why | Reopen when | Evidence |
| --- | --- | --- | --- |
| O1 | Protected Pi operations draft: wiring and tests remain unverified and the safeguard is paused. | A future explicit user decision authorizes reopening and verification. | [Protected operations](../odd/tasks/protected-pi-operations.md#current-status--deferred-and-pending-verification) |
| O2 | Global active-research binding recovery: identity and recovery evidence were not reconciled. **To re-verify.** | Authentic identity/recovery evidence and explicit authority are available. | [Historical register](archive/deferred-work-history.md) |
| O3 | Original ten-member operational pilot: one recovered run did not complete the cohort. | A frozen protocol and manifest, scoped runtime consent and any revised target approval are obtained. | [Final acceptance](archive/improvement-handoff/reports/07-final-acceptance.md) |
| O4 | Report/evidence colocation: current packaging closure was not established. **To re-verify.** | Packaging evidence is reconciled and any needed scope is authorized. | [Historical register](archive/deferred-work-history.md) |
| O5 | Broader multiprocess lease/profile selection: part of the old diagnosis was superseded, but profile-probe closure is uncertain. **To re-verify.** | Remaining profile-probe behavior is checked and any gap is scoped; arbitrary PID adoption is not authorized. | [Historical register](archive/deferred-work-history.md) |
| O6 | Long MT5 run visibility and completion notifications: existing continuation and notifications do not prove the desired end-to-end visibility. | Fresh explicit authorization covers bounded verification and visibility/notification work without bypassing gates or inventing progress. | [Historical register](archive/deferred-work-history.md) |
| FRC-05 | Final-results browser check against real registered sources: controlled fixture checks do not replace the isolated real-source check. | Prepare an isolated API with registered real sources and run the documented browser check; **never use the operational 8010 API**. | [Browser E2E](../frontend/report/README.md#final-results-browser-suites); [release readiness](../odd/tasks/public-release-readiness.md) |
| T-ISO | Test isolation: `test_unattended_mission_runner.py::test_runner_uses_actual_public_mcp_entrypoint_with_only_external_boundaries_fake` (2 cases) and two `test_production_path_integration.py` tests point at the real `C:/MT5/Research-01` terminal; drive admission refuses with "selected terminal is already attached" whenever a real research run holds it. | Give those tests a terminal tree under `tmp_path` and a faked process inventory in the MCP child, keeping real drive admission. | [Cleanup record](../odd/tasks/repo-docs-cleanup.md) |
