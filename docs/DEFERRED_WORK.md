# Deferred work: canonical project register

**Updated:** 2026-12-08. This is the canonical register of current open deferrals; other documents are evidence, not competing queues. Entries do not authorize implementation, operational activity, trading or changes to frozen evidence. Reopening requires the stated conditions and any separate authority. The [historical snapshot](archive/deferred-work-history.md) retains the previous register, including completed and rejected work.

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
| R8 | Per-window reoptimizing walk-forward (B): each window would re-optimize the full exploration grid on its IS segment and test the chosen parameters on the next segment, reporting IS/OOS metrics, chosen parameters, parameter stability, walk-forward efficiency and a forward “future” parameter row. Classic walk-forward uses fixed parameters; this evaluates a reoptimization procedure, not the fixed approved parameter set. M1 only, as selection evidence: an estimated additional 1.5–2.5 hours per candidate (~2.2× the 49-minute M1 exploration for 5 runs/20% OOS). Ranking a full-IS shortlist as in legacy true walk-forward leaks later-window data; each window needs the full grid. It needs a new funnel stage, append-only migration, new-campaign write-once pin, operator-declared pass criteria and deflated-Sharpe trial accounting. | The user explicitly decides to build it. | [Walk-forward decision](../odd/tasks/walk-forward-rich-presentation.md#log); [classic runner](../backend/src/rtb/walkforward/runner.py); [driver](../backend/src/rtb/orchestrator/driver.py#L4404); [legacy true walk-forward](../backend/src/rtb/walkforward/professional.py) |
| R9 | Walk-forward matrix (C), runs × OOS% (for example 5–10 × 20–30%): estimated ~60 hours per candidate on one terminal for 36 cells (~15 hours for 3×3); cells are highly correlated and selecting the best cell is itself overfitting. Depends on R8 and multi-terminal/native-optimizer execution; native optimization is separately deferred under R7. | R8 is delivered and parallel execution is available; use a reduced matrix for finalists only. | [Walk-forward decision](../odd/tasks/walk-forward-rich-presentation.md#log) |

Measured timings for mission `20261102-xauusd-h1-macd-rsi-004`: whole job 4h37m; M1 exploration 49 min; classic walk-forward 3 folds ~33 s; Model4 IS revalidation 2h27m versus ~11 s for an M1 full-IS backtest; final OOS Model4 1h17m.

## Presentation followups

| ID | Deferred work and why | Reopen when | Evidence |
| --- | --- | --- | --- |
| U1 | Campaign candidate/result/blocked aggregates: no aggregate contract was specified. | An explicit aggregate contract is designed. | [UI design](archive/plans/ui-results-interpretation/design.md#deferred-not-part-of-core) |
| U2 | Pair-selected generated-comparison discovery: filenames do not establish a pair relationship. | A typed pair relationship is available. | [UI design](archive/plans/ui-results-interpretation/design.md) |
| U3 | URL filter persistence on the original interpretation surfaces: it was outside the UX scope, not absent from every page. | Separate UX scope is approved. | [UI design](archive/plans/ui-results-interpretation/design.md#deferred-not-part-of-core) |
| U4 | Audit raw-summary redesign, cross-surface theme/localization, extra statistical charts and multi-candidate scoring: these are separate product scopes. | Their scope is separately approved. | [UI design](archive/plans/ui-results-interpretation/design.md#deferred-not-part-of-core) |
| U5 | Monte Carlo chart tick precision: a non-blocking visual followup. **To re-verify.** | A bounded presentation correction is authorized after verifying the current rendering. | [UI verification](archive/plans/ui-results-interpretation/verification.md) |
| U6 | Comparison-table header scope: an accessibility followup, not a claim about all report headers. **To re-verify.** | Current affected headers are confirmed and a bounded correction is authorized. | [UI verification](archive/plans/ui-results-interpretation/verification.md) |
| U7 | **Resolved:** WFO/sensitivity grid reports use per-column availability for sparse metrics. | — | `f18e8ff6`; [Report presentation](../frontend/report/README.md) |

## Open-backlog audit outcomes

Statuses below describe this branch, not GitHub administrative closure. Partial items remain open; the evidence does not authorize terminal execution.

- #165 — Incomplete or duplicate generated lifecycle: **resolved**, `95102b7f`; generation rejects it using shared `rtb/mql_lifecycle.py`.
- #214 — Fold geometry before database access: **resolved**, `110da182`; Doctor and unattended runner validate before DB open, while the driver reads the campaign read-only before migration and retains a post-connect fallback.
- #209 — Incomplete dispatch claims: **resolved**, `952c1495`, `9d515f0d`; durable pre-dispatch claim state (migration 104) permits a live owner to resume its own never-entered claim once.
- #182 — Report-bearing attestation refusal recovery: **resolved**, `96c05b59`; refusal is bound and recovered append-only, with a conservative OOS-overlap reservation guard.
- #199 — Owner loss and untrusted reports: **resolved**, `6247bc2a`; `owner_lost_untrusted_report` asserts only owner loss and an observed untrusted report, never cause or order.
- #84 — Acquisition and recovery policy: **resolved**, `a768ca1f`, `d3d9d9cf`; shared acquisition policy and atomic linked staged+professional replacement, with legacy unbound claims retaining the audited path. Audit notes: `tester/conversion_quote_probe.py:326-343` maps empty tick windows separately; `tester/process.py:2210-2213` accepts a caller tick reader without selector.
- #99 — Staged claim timestamps: **verified and fixed**, `775dbf24`; canonical timestamps and production-composition proof.
- #166 — Unconfirmed drive boundaries: **resolved**, `9f532567`; stops before causality and OOS content, retaining guard existence reads.
- #201 — First divergent segment: **resolved**, `ebee71a8`; fail-fast divergence and bounded stdin channel in `owned_process`.
- #275 — H1 BB-ATR delivery: **delivered and closable**, PRs #276–#282 merged, `a7d8cdfe` in main.
- #181 — Tick divergence launch authentication: **partial**, `6b6a86f2`; independent segment adapter, frame parser, diagnostic expert source and OOS overlap check. Open: owned no-trade Model4 launch authentication, read-only CLI, artifact and black-box tests; the captured native report has no Model setting, so model evidence needs live-terminal confirmation.
- #184 — Tick divergence diagnostic artifact: **partial**, `6b6a86f2`; same groundwork and open authentication, artifact and verification work as #181.
- #185 — Tick divergence read-only CLI: **partial**, `6b6a86f2`; same groundwork and open authentication, CLI and verification work as #181.
- #187 — Seconds-fast professional pipeline journey: **partial**, `bb8f8b64` independently collects the process-level test. Open: seconds-fast terminal journey; `tester/guard.py:321` refuses temporary terminals and supervised staged execution requires a pre-existing unclaimed dispatch (`staged_execution.py:220-231`) versus synchronous driver claims (`staged_optimization.py:107-110,146-149`).
- #191 — Supervised staged execution test: **partial**, `bb8f8b64`; independent process-level test collection, with the terminal journey and dispatch-claim blockers described under #187 still open.

Other audit outcomes: **S1** native tester reports carry no position identity; pairing now exposes attribution basis (`72688cd9`). **S2** tester times carry server-clock provenance, and UTC windows convert only with an evidenced broker clock (`c0bf61e7`).

## Operational and verification followups

| ID | Deferred work and why | Reopen when | Evidence |
| --- | --- | --- | --- |
| O1 | Protected Pi operations draft: wiring and tests remain unverified and the safeguard is paused. | A future explicit user decision authorizes reopening and verification. | [Protected operations](../odd/tasks/protected-pi-operations.md#current-status--deferred-and-pending-verification) |
| O2 | Global active-research binding recovery: identity and recovery evidence were not reconciled. **To re-verify.** | Authentic identity/recovery evidence and explicit authority are available. | [Historical register](archive/deferred-work-history.md) |
| O3 | Original ten-member operational pilot: one recovered run did not complete the cohort. | A frozen protocol and manifest, scoped runtime consent and any revised target approval are obtained. | [Final acceptance](archive/improvement-handoff/reports/07-final-acceptance.md) |
| O4 | Report/evidence colocation: current packaging closure was not established. **To re-verify.** | Packaging evidence is reconciled and any needed scope is authorized. | [Historical register](archive/deferred-work-history.md) |
| O5 | Broader multiprocess lease/profile selection: part of the old diagnosis was superseded, but profile-probe closure is uncertain. **To re-verify.** | Remaining profile-probe behavior is checked and any gap is scoped; arbitrary PID adoption is not authorized. | [Historical register](archive/deferred-work-history.md) |
| O6 | Long MT5 run visibility and completion notifications: existing continuation and notifications do not prove the desired end-to-end visibility. | Fresh explicit authorization covers bounded verification and visibility/notification work without bypassing gates or inventing progress. | [Historical register](archive/deferred-work-history.md) |
| O7 | Parallel multi-terminal pipeline execution (`research_01` + `research_02`): admission already permits distinct campaigns/candidates on distinct research terminals, but `C:\MT5\Research-02` is not installed, local tester journal reading is hardcoded to `Agent-127.0.0.1-3000` (host-wide TCP port collision), and `RTBPending/v1` creation has a first-run `mkdir()` race; sharing the Darwinex demo login across portable research terminals is viable without code conflicts. | Explicit user authorization approves installing `research_02` (with its own captured `TesterExecutionProfile`), removing the hardcoded `Agent-127.0.0.1-3000` assumption, and verifying two concurrent runs without weakening attested execution, journal sealing, or research/audit isolation (see also [NON-GOALS.md](NON-GOALS.md) N14). | [terminals.yaml](../config/terminals.yaml); [producers.py](../backend/src/rtb/orchestrator/producers.py); [adapters.py](../backend/src/rtb/flow/adapters.py); [pending_registry.py](../backend/src/rtb/tester/pending_registry.py); [schema.py](../backend/src/rtb/storage/schema.py); Engram `#15670` |
