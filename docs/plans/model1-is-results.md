# Unify IS and OOS result metrics, persistence and presentation without changing decisions

**Decision date:** 2026-09-25. **Status:** planning approved; not implemented or runtime-verified.
**Owner:** user-directed implementation by Pi, followed by an independent implementation audit.

**Approved scope revision, 2026-09-25:** this consolidated plan supersedes the initial-Model1-only
restriction. One delivery now covers initial Model1 IS, selected/revalidated IS, final OOS, and their
descriptive comparison. The filename and feature identity remain stable for existing references.
The user approved the complete expanded delivery and retained the explicit future deferrals below.
This document records scope and design; it does not authorize an MT5 run, campaign continuation,
OOS consumption, production database migration, deployment, trading, or a change of delivery policy.
The planning session only inspected source and recorded this plan. An existing Pi task must not be interrupted.

## Objective and success condition

Give all three distinct run roles one reproducible, persisted metric contract, consistently available
through the backend and existing interfaces, with an organized, polished individual and comparative UI.
Reuse existing economics and analysis instead of creating competing calculations.
The aim is reliable evidence for future comparisons, not a promise of profitability or certainty.

**Completion boundary, for every run role:** captured native report -> existing producer/ingestion
and recovery seams under test doubles -> isolated database close/reopen -> API -> React dossier,
existing standalone report and applicable final-report sections all identify the same snapshot,
metric basis, values, provenance and availability. The selected-IS/final-OOS comparison consumes those snapshots.
Rounding and language may differ by presenter; semantic values and evidence identity must not.
Initial Model1, selected IS and final OOS remain separate; completing Model1 alone is not delivery.
Selected IS is normally authenticated Model4, but the actual model must come from evidence, never the role label.

## Existing baseline to preserve

Source observations were made on 2026-09-24/25 against a working tree being edited concurrently.
Recheck affected code before implementation; these observations are not a runtime proof.

| Existing layer | Current content | Preservation requirement |
| --- | --- | --- |
| Native parser | Nine metrics, including optional original `total_deals` | Preserve existing required-label/error behavior and original counts |
| `backtests` | Eight scalar metrics below | Do not rewrite immutable rows or repurpose fields |
| `PerformanceSummary` | Fifteen numeric fields plus four timestamps below | Preserve compatibility; document gross/net and time bases |
| Rich report | Paired net trades, costs, streaks, holding time, breakdowns and statistics | Reuse existing implementations and expose availability |
| Model1 optimization | Compact per-point profit/drawdown/trade-count/objective evidence | Not the initial full-window baseline; grid enrichment is deferred |

The eight persisted scalar names are `total_net_profit`, `gross_profit`, `gross_loss`,
`profit_factor`, `expected_payoff`, `total_trades`, `max_drawdown`, and `max_drawdown_percent`.

The complete enriched summary names are:
- Economics: `net_profit`, `gross_profit`, `gross_loss`, `profit_factor`, `expected_payoff`,
  `return_to_max_drawdown`, and `final_balance`.
- Counts/risk: `trade_count`, `deal_count`, `max_drawdown`, `max_drawdown_percent`, and `max_stagnation_days`.
- Closing-profit statistics: `win_rate_percent`, `average_win`, and `average_loss`.
- Time bounds: `first_trade_at`, `last_trade_at`, `balance_series_starts_at`, and `balance_series_ends_at`.

Semantics that must not drift:
- Model1 is one-minute OHLC simulation; it is not the EA's chart timeframe and not real-tick execution.
- Existing `max_drawdown` comes from native **Balance Drawdown Maximal**, in account currency.
  Its accompanying percentage is not necessarily the maximum relative percentage drawdown.
- `return_to_max_drawdown` is net profit divided by that balance-drawdown magnitude, not annualized Calmar.
- Summary win rate/average win/average loss currently use closing `deal.profit`, before commissions/swaps.
  Rich paired-trade analytics already provide net equivalents with entry and exit costs.
- A realized balance curve is not floating equity; importing native equity-DD scalars does not create an equity series.
- Stagnation currently ends at the last observed balance point, not necessarily the configured window end.
- Tester times may be naive broker-server times despite legacy `time_utc` column naming; preserve clock provenance.
- Original native Total Deals currently does not round-trip through the core schema; counting stored rows is not a substitute.

## Approved delivery scope

One shared contract applies to all appropriate metrics for these distinct persisted run roles:

| Run role | Required identity and presentation |
| --- | --- |
| Initial full-window Model1 IS | Exploratory baseline, separately accessible; do not substitute it for selected IS |
| Selected/revalidated IS | Exact selected execution/attempt; model and authentication from evidence, not a hardcoded Model4 claim |
| Final OOS | Exact final execution/attempt; preserve its existing outcome, provenance and sealed evidence |

Use existing stage associations and authenticated evidence where available, not name-based guesses.
Historical `selected_is` may be a reported-IS fallback; expose that actual source and missing authentication,
never silently upgrade it to a selected/revalidated Model4 result.
Apply the following consistently to each role wherever evidence supports the metric:

1. Persist/expose the existing enriched summary and reusable net/gross economics, costs, streaks,
   durations, temporal/directional breakdowns, statistical panels, and their quality/availability indicators.
2. Preserve native original Total Deals independently of reconstructed deal counts.
3. Add separately named **maximum relative balance drawdown percent and its associated money amount**.
4. Add native **equity absolute drawdown amount**, **maximum monetary equity drawdown and its
   associated percent**, and **maximum relative equity drawdown percent and its associated amount**, when present.
5. Preserve initial deposit, currency, execution model, EA timeframe, measured window, effective parameters,
   source context, and native history quality/bars/ticks as provenance, with explicit availability.
6. Preserve enough raw report/parser input and derived-analysis input to reproduce these outputs,
   including orders when a reused analysis depends on them.
7. Integrate existing screens/reports; keep four-card summaries if useful and add visible grouped detail sections.
8. Add a descriptive selected-IS versus final-OOS view with per-metric comparability and separate curves.

Wire existing initial ingestion, selected shortlist/revalidation producers and recoveries, and final professional
OOS producer/recovery paths to the shared snapshot service without expanding signed canonical report payloads.
Only the selected IS execution receives this role; enriching every shortlist/grid point is not required.
Prove integration with captured fixtures/fakes only: no new real backtests, OOS consumption or old campaign reruns.

Native labels and recomputed RTB metrics must remain distinct even when they describe similar quantities.
This delivery does not add unrelated native Sharpe/Recovery/etc. fields merely because the report contains them.
Existing significance, Sharpe and Monte Carlo logic remains unchanged and clearly labeled by its current basis.
In particular, an existing 95% win-rate confidence interval is not a future-performance prediction interval.

## Explicitly deferred, not canceled

**Scope reconciliation, 2026-09-25 (Engram #9168):** percent ranges, SPP statistics,
optimization-profile diagnostics and professional integration in the existing per-strategy Reports UI
are separately approved work, not covered by the earlier blanket robustness deferral and not implemented
by this plan update. Expanded joint-parameter robustness remains **pending user decision**;
Monte Carlo enhancements remain deferred. A configurable maximum-tests ceiling of 1000 is only an
undecided proposal, not a default or a runtime/coverage guarantee; count and time-budget policy need design.
Use the [canonical status register](../DEFERRED_WORK.md) for current scope ownership and remaining decisions.

The following remain accepted future directions, outside the first delivery:
- Richer sensitivity/robustness results beyond that exact approved subset, and uniform rich snapshots for every optimization grid point; no decision on joint expansion is inferred.
- Predictive/control bands, a new edge-loss statistical engine, and new suspension/approval thresholds.
- System B raw-deal retention redesign and demo/live comparison enhancements that complement the existing audit, without automatic trading shutdown.
- Regular mark-to-market equity telemetry and daily-return/annualized risk-adjusted calculations.
- R-multiple measurement and live slippage instrumentation.

**Sequencing decision:** design/implementation of predictive monitoring may begin only after the sensitivity
and robustness result improvements are complete **and** the user explicitly approves that future scope.
Finishing this plan or those prerequisites does not automatically authorize the next phase.

## Design contract

### A. Versioned additive snapshot

Introduce the smallest additive domain/repository service consistent with current project conventions.
Separate native extracted values from reused RTB derivations; do not enlarge existing canonical signed
payloads accidentally through `asdict`, implicit serialization, or changed hash inputs.
Keep existing scalar aliases, optimization objectives, gates, verdicts, receipts, seals and historical identities stable.
New extension identity/versioning is independent; existing bytes and immutable historical rows stay unchanged.
New optional-label extraction must not change legacy parser acceptance or selection outcomes: invalid added
values yield explicit inconclusive extension metrics, while existing required/optional parser refusals stay intact.

Each metric entry, or its referenced versioned registry definition, declares:
- Stable identifier, display meaning, unit/currency, source (`native_mt5` or `rtb_derived`), and value.
- Formula/algorithm version and basis: gross/net, balance/equity, deal/trade/slice, clock, and observation window.
- Availability (`available`, `unavailable`, `not_applicable`, or `inconclusive`) with a machine-readable reason.
- Applicable sample size and quality flags; do not attach a misleading universal sample size to every metric.

Treat zero as a measured value, never as missing. Use JSON-safe null plus a reason for undefined ratios.
Never serialize NaN/infinity or invent default zero values for missing evidence.
Retain original native values separately when native conventions differ from RTB's derived definitions.

### B. Provenance and identity

Bind each snapshot to the original run/backtest or authenticated execution identity, candidate, run role,
and actual stage/attempt association. Preserve existing identifiers rather than inventing an execution identity.
Record source report digest, evidence locator, snapshot schema/calculation versions and creation time.
Attach exact model, timeframe, parameters, measured window, code/profile/dataset identities and execution
receipt references only where supported by existing evidence; preserve the supporting source for each.
Do not infer these from filenames, directory names, stage labels, current candidate parameters or current profiles.
An unavailable/unauthenticated historical context is explicitly legacy/unverified, not retrospectively authenticated.
Do not rerun or reauthorize old campaigns to populate missing fields.

### C. Raw evidence and persistence

Recheck the latest migration and concurrent work before selecting the next migration number; none is reserved here.
Use a small additive schema/repository layer linked to the immutable original run; no broad persistence rewrite.
Never edit historical migration text or regenerate expected hashes merely to approve changed historical identities.
Persist the typed snapshot and either retained raw native evidence or a content-addressed artifact with
database registration, digest verification and an explicit availability contract.
Preserve opening balance/time, ordered deals/costs, source labels and any necessary order evidence.
Authenticated source facts and recomputed derivations must remain traceable independently.

The database association with the original run must be atomic and idempotent.
Uniqueness/collision scope includes exact run/attempt, role and extension version, not candidate alone:
the same candidate can have all three roles without overwriting or aliasing another run.
An identical import/version is a no-op; conflicting content for the same identity is refused, not overwritten.
If files are used, publish verified immutable bytes before transactional registration; rollback must never
leave a committed snapshot pointing to a missing/partial file. Document orphan-file handling without deleting user data.
Do not require a report sink or generated HTML for producing or loading the snapshot.
Fresh production/replay/recovery seams must converge on exactly one extension for the same identity.
Crash/retry handling must not relaunch MT5, consume OOS, change a verdict or reopen completed research to repair a snapshot.
Do not mutate `_report_payload` or other signed report/receipt/seal shapes by expanding existing dataclasses;
capture extension evidence independently and verify existing canonical payload compatibility.
Existing old rows remain readable with explicit missing-extension status; no silent global backfill.
This includes historical selected/final professional results whose sealed payload predates the extension.
Any future backfill is a separately authorized operation with source verification, not an API read side effect.

### D. Calculation and edge cases

Reuse existing paired-trade net calculation, including entry and exit commissions/swaps exactly once.
Do not double-count spread already reflected in execution prices; hypothetical cost scenarios stay labeled.
Use existing pairing validity, ambiguous-deal, orphan and concurrent-position diagnostics.
For partial closes/reversals/close-by, state the actual counting unit and mark unsupported attribution inconclusive.
Never force a metric by dropping inconvenient deals, assuming position linkage, or converting an empty sample to a win.

| Case | Required behavior |
| --- | --- |
| No trades | Count zero; undefined conditional averages/ratios unavailable; valid deposit/provenance retained |
| Gains only / losses only | Preserve measured values; absent opposite-side mean and undefined ratios remain explicit |
| Zero P&L / zero drawdown | Zero is retained; division by zero is undefined, never infinity or fabricated superiority |
| Missing optional native metric | Unavailable with reason; do not substitute balance for equity or reconstructed for native |
| Malformed/nonfinite value | Typed refusal or explicit extension invalidity per contract; never a plausible invented number |
| Partial/ambiguous pairing | Preserve raw rows; quality flags and degraded trade-level statistics remain visible |
| Historical unsupported context | Legacy/unverified availability; no retroactive reauthentication or campaign rerun |

### E. Read models and existing interfaces

Load one stored snapshot through a shared read model; presenters do not independently recompute or patch values.
Keep native/derived and gross/net labels visible, with units, dates, model and availability reasons.
Extend existing API contracts additively; keep existing role-specific properties and summary compatibility.
The React dossier, standalone report, and final report's initial-IS, selected-IS and final-OOS sections
read the same role-specific snapshots. Preserve historical fallback source/absence indicators.
Do not build a competing results viewer. Preserve Spanish UI copy where the project already uses Spanish;
new technical identifiers, documentation and comments are English unless an existing convention requires otherwise.
GET/UI reads perform no migration, ingestion, backfill, snapshot regeneration, tester launch or database write.

### F. Descriptive selected-IS versus final-OOS comparison

This is a read-only view of two results, **not a fourth backtest or a combined account**.
Use `Metric | Selected IS | Final OOS | Difference` within the same groups as individual results.
Initial exploratory Model1 remains separately accessible and never fills a missing selected-IS column.
Keep both run IDs, snapshot/calculation versions, windows, actual models, parameters, initial capital,
currency, risk/sizing basis and clock context visible or explicitly unavailable.

Define a small per-metric comparability registry, not a universal subtraction rule:
- Each metric declares the necessary matching semantic/source/unit/version and context evidence.
- Unknown or incompatible required evidence yields `not_comparable` plus a reason and no numeric delta;
  retain both original values. Relevant checks include currency, horizon/exposure, capital/risk, model and parameters.
- IS and OOS dates are distinct by design: do not require identical windows. Equal duration is not necessary
  for every descriptive ratio, but cumulative monetary/count deltas need a meaningful matched observation basis.
- No new currency conversion, rescaling, annualization or duration/exposure normalization is authorized.
- Define signed difference as `OOS - selected IS` where justified; percentage-rate differences use percentage points.
  Ratio differences remain ratio units. Do not label a positive risk difference as an improvement.
- Relative percent change is optional and allowed only with a meaningful positive baseline and compatible basis.
  A zero baseline produces null plus a reason; negative baselines must not create misleading improvement percentages.
- Display observed window overlap and any known contamination/selection caveats, with unavailable states.
  Separate run identities do not establish statistically independent samples.
- Label all changes descriptive, not statistical significance, predicted range, edge-loss or trading decisions.

Show curves separately with actual date axes, model/basis labels and reset-capital context.
Use separate panels/scales when necessary; never connect an IS endpoint to an OOS start as fictitious continuous equity.
Do not invent missing curves, sum drawdowns, average PF/Sharpe, pool win rates or publish a global IS+OOS result.
An independently authorized continuous-account methodology would be a different future scope.
Handle missing/legacy/partial/only-one-run states truthfully for both approved and rejected candidates.

### G. Mandatory visual and interaction acceptance

Reuse the project's design language, CSS and components; improve existing surfaces, not a competing viewer.
Keep a scannable summary at the top, then grouped profitability, risk, trades/costs/duration,
distribution/breakdowns, and data-quality/provenance details. All data must have genuine visible access,
not only raw JSON or hidden payload fields. Explanations should clarify basis without overwhelming the overview.

Require consistent typography, spacing, alignment, units/currency, decimal precision and missing-value presentation.
The stage selector and current run context remain visible and keyboard usable; initial Model1, selected IS,
final OOS and descriptive comparison must never be visually ambiguous. Preserve Spanish UI where already used.
Use deliberate loading, empty, error, legacy and partial states, non-color-only meaning, legible contrast and focus.

Check representative desktop `1440x900` and mobile `390x844` viewports, or document a justified equivalent.
There must be no viewport-level horizontal overflow, obscured values, overlapping elements or clipped critical labels.
Wide tables may have deliberate labeled local scrolling with usable keyboard access, not accidental page overflow.
Provide actual isolated rendered screenshots plus functional/accessibility assertions for all role tabs and comparison,
including approved/rejected candidates and representative unavailable/partial states on both viewport classes.
Screenshots support visual proof; they never replace numeric, provenance or persistence assertions.
If required rendered checks are unavailable, report pending/partial rather than claiming the delivery complete.

## Implementation sequence for Pi

This is a plan, not a completed task list. Upon starting authorized implementation, Pi should create
`odd/tasks/model1-is-results.md` and its project Engram mirror `odd/model1-is-results/tasks`,
following the active ODD contract. Retain this feature identity despite the expanded scope.
Do not create SDD state merely because the change spans files. Use one writer and preserve unrelated Pi changes.
Resolve effective TDD configuration at launch; currently `openspec/config.yaml` declares `strict_tdd: false`.
The presence of tests does not enable TDD. Recheck configuration; if enabled, record RED -> GREEN -> REFACTOR evidence.
The approved units form one delivery with sequential slices, not separately optional scope.
Continue through happy-path units without repeated approval requests; stop only for actual authority/scope/provenance blockers.

| Unit | Outcome and accompanying proof | Rollback boundary |
| --- | --- | --- |
| 1. Shared contract and parser extension | Typed optional native additions, units/statuses, distinct DD pairs and role identity; fixture/edge-case tests and old canonical payload/hash proof | New extension parser/domain only |
| 2. Initial IS durable vertical slice | Additive schema/repository, raw evidence, reusable derivations, pure API and basic existing presentation for initial IS; atomicity, replay, reopen and legacy tests | Extension association/service/projection only; original rows preserved |
| 3. Selected IS and final OOS integration | Same service/contract in existing selected shortlist/revalidation and final professional producer/recovery seams; role/run collision, exactly-once replay and receipt/seal compatibility tests using fakes | New integration hooks only; original signed payloads and research execution unchanged |
| 4. Professional all-role presentation | Organized dossier/standalone/final details, explicit selectors/provenance, responsive accessible states for each role; functional/rendering tests | Extension sections and shared presentation wiring only |
| 5. Descriptive comparative view | Per-metric comparability, signed-unit differences, source context, overlap caveats and separate curves; missing/mismatch/zero/negative/reset-capital tests | Comparative read model/view only; individual snapshots unchanged |
| 6. Integrated and visual acceptance | All roles through producer/recovery, reopen/API/all surfaces, all tabs and approved/rejected states; isolated rendered screenshots, numeric assertions, compatibility/safety evidence and docs | Test/docs and extension integration, not unrelated work |

Keep tests and documentation with each coherent behavior. About 400 authored changed lines per task is
an advisory planning heuristic, not a cap or reason to omit tests, minify, or split a coherent behavior artificially.
Record actual progress only after observing the outcome and applicable checks; checkboxes are not approvals.

## Acceptance and verification matrix

All execution below belongs to future implementation, using local captured fixtures/test doubles and temporary databases.
Do not run production MT5 or open/migrate the real `research.db` or its backups as part of validation.

| ID | Acceptance | Required test/evidence |
| --- | --- | --- |
| AC01 | Native extraction is correct | Fixture with different maximal-money and maximal-relative DD events; all associated amount/percent pairs and original Total Deals |
| AC02 | Optional values are safe | Missing, zero, gain-only, loss-only, no-trade, malformed/nonfinite, locale and unsupported-value cases; legacy parse acceptance preserved |
| AC03 | Economics/pairing are honest | Both-leg costs once; partial close, reversal/close-by, ambiguous/orphan scenarios; net/gross labels and counting units |
| AC04 | Signed evidence stays valid | Existing selected/final canonical report payloads, hashes, seals, receipt bindings, gates and objectives unchanged; no dataclass serialization drift |
| AC05 | Three roles remain distinct | All three identities/sentinel values coexist for one candidate; uniqueness is run/attempt + role + version, not candidate-only |
| AC06 | Persistence survives reopen | Each role's captured fixture -> producer/ingestion fake -> DB close/reopen -> original association, snapshot/basis/version and raw integrity |
| AC07 | Replay/recovery is idempotent | Initial, selected and final seams converge on one extension; exact replay no-op, conflicting replay refused, no reexecution/OOS spend |
| AC08 | Failure rollback is safe | Fail before/inside association and across artifact registration; no partial committed snapshot or broken reference; duplicate-race behavior |
| AC09 | Legacy evidence stays honest | Old immutable rows/payloads untouched; absent extension/artifact, unknown clocks/models and unauthenticated historical selected-IS fallback explicit |
| AC10 | Reads are pure | SQL tracing/authorizer and filesystem/process doubles show no migration, backfill, regeneration, write or tester launch on GET/render |
| AC11 | All surfaces agree | Every role after reopen in API, dossier, standalone and applicable final sections uses identical snapshot/basis/availability; only documented display rounding |
| AC12 | Reporting is optional | Producer/ingestion/recovery fixtures with report sink disabled still persist/load complete available snapshots |
| AC13 | Comparability is metric-specific | Valid and mismatched/unknown units, versions, currency, models, parameters, horizon/exposure/capital/risk cases preserve originals and return reasoned `not_comparable` |
| AC14 | Deltas are correctly labeled | OOS-minus-IS convention, rate percentage points, ratio units, meaningful cumulative basis, zero baseline unavailable and no negative-baseline improvement fiction |
| AC15 | Curves are not fabricated | Distinct dates/reset capitals, deliberate scales, missing/one-run curves and overlap caveats; no stitching, summed DD or pooled/averaged global result |
| AC16 | Candidate states are covered | Approved and rejected candidates, all individual tabs/comparison, legacy/missing/only-one-run/partial outcomes without Model1 substitution or invented authentication |
| AC17 | Visual quality is observed | Actual isolated screenshots at desktop/mobile, organized groups, consistent formatting, all role contexts visible, no clipping/overlap/viewport overflow |
| AC18 | Interaction/accessibility holds | Keyboard stage selector/local table scroll, focus/contrast, non-color-only meanings; deliberate loading/empty/error states and functional assertions |
| AC19 | Scope/operations remain unchanged | No real DB/MT5/OOS use, no new predictive/edge verdict or threshold, no sensitivity/grid expansion; existing decision outcomes unchanged |
| AC20 | Delivery proof is complete | Relevant test/static/build results, exact changed+untracked candidate evidence, screenshot artifacts, all failures/skips/unavailable checks; visual gaps leave delivery partial |

Verified runner/config references (commands below are proposed verification, not executed results):
- Repository root: `./.venv/Scripts/python.exe -m pytest -q -m "not mt5live and not real_terminal" <focused test paths>`.
- Required migration gate, repository root: `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_local_migration_gates.py`.
  Its current harness uses temporary/in-memory databases and a controlled CLI child, not the production database.
- Repository root: `./.venv/Scripts/python.exe -m ruff check backend/src backend/tests` (check-only; no automatic fixes).
- Frontend directory: `npm run test -- <focused test paths>`; `npm run lint`.
- Frontend directory: `npm run build` only in an owned isolated checkout/output; it writes build/cache artifacts.
- Recheck tool availability and test fixture behavior first; do not install dependencies or modify environments without authorization.

Relevant existing backend tests include `test_tester_report.py`, `test_tester_report_thousands_separator.py`,
`test_tester_performance.py`, `test_analytics_performance.py`, `test_storage_ingest.py`,
`test_storage_opening_balance.py`, `test_storage_ingest_race.py`, `test_storage_transaction_atomicity.py`,
`test_storage_schema.py`, `test_storage_attestation.py`, `test_local_migration_gates.py`,
`test_orchestrator_report_emission.py`, `test_orchestrator_driver_front.py`, `test_api_projections.py`,
`test_api_reports.py`, `test_api_final_results_report.py`, and `test_execution_fidelity.py` under `backend/tests/`.
Also cover existing standalone/snapshot rendering in `test_reporting.py` and `test_report_metrics_sidecar.py`.
Selected/final integration references include `test_professional_producers.py`, `test_professional_receipts.py`,
`test_final_oos_authority.py`, `test_final_results_evidence.py` and `test_staged_optimization_resume.py`;
inspect their fixtures/safety boundaries before choosing exact focused cases or adding new ones.
Select applicable existing tests and add focused tests for this contract; filenames alone are not proof of coverage.
Frontend starting points are `frontend/src/components/EvaluationDossier.test.tsx`,
`frontend/src/pages/ResultsViewerPage.test.tsx`, `frontend/src/pages/FinalResultsPage.test.tsx`,
and `frontend/src/api/dossiers.test.ts`.
For generated reports, frontend cwd: `npm run test -- report`; this is the existing local report-test collection.
Relevant comparative rendering tests include `frontend/report/final-results/page.test.mjs`
and `frontend/report/final-results/presentation.test.mjs`.
Existing shared fixtures inspect an operational binding and can detect concurrent edits; do not suppress such failures.
Use an isolated owned test workspace if required. No production-backed browser or full-suite safety is assumed.
Record exact command, cwd, exit code, counts/results, relevant scenario and unavailable checks for every run.
Never claim a build/test passed based only on reading it or on unrelated historical counts.

### Isolated rendered verification, not the operational website

The user's existing `localhost:8010` example identifies a route, not permission to query its API/database.
Do not browse that operational destination or reuse its running server for tests.
An isolated preview/browser harness may run only when its local destination/output ownership and authorization
are established; no server or browser is launched in this planning session.
Do not run the default `npm run test:e2e` indiscriminately: the current Vite proxy targets the existing API.
Use synthetic fixtures and a route-all isolation guard patterned on
`frontend/e2e/results-interpretation.spec.ts`, blocking unexpected API requests, external requests and mutations.
Verify isolation before navigation; set owned output paths and capture screenshots of the actual rendered candidate.
Do not install dependencies, change lockfiles, download browsers or alter operational configuration by default.
If isolation or the installed browser is unavailable, record the visual gate as pending and request only the missing authority/tooling.

## Safety, delivery and audit handoff

No production DB/backups, live research campaigns, MT5 terminals, OOS consumption, credentials,
order/trade mutation, remote execution/transfer, commits, push or deployment are authorized by this document.
No operational migration, automatic formatter or dependency/environment change is authorized either.
Do not inspect/control active Pi sessions or interrupt unrelated work; coordinate actual file conflicts explicitly.
Keep native delivery policy unchanged: do not enable/disable RDD, bypass gates or fabricate approval/receipts.
Consent remains user-owned. Ask only for a real unresolved scope/provenance conflict, not repeated happy-path approval.
If a required tool/check is unavailable, preserve work, record the limitation and do not invent a successful result.

Pi's final handoff must contain changed paths, design/schema/API versions, migration identity, exact verification
evidence, rendered screenshots with role/viewport/state, remaining limitations, regression/safety outcomes,
and the next step for independent audit. Identify the exact tested source candidate, including modified
and relevant untracked files and their hashes; a clean-HEAD reference alone does not identify a dirty tested tree.
Map evidence to AC01-AC20 and distinguish numeric, structural, functional and visual checks.
Distinguish implemented, tested, unavailable and deferred; no blanket claims of perfection or profitability.

## Source map

- `backend/src/rtb/native_report.py`: native metrics, deals/orders and drawdown extraction.
- `backend/src/rtb/analytics/performance.py` and `backend/src/rtb/tester/performance.py`: 19-field summary and extraction basis.
- `backend/src/rtb/reporting/analysis.py`, `trades.py`, `costs.py`, `significance.py`: reusable report derivations and limitations.
- `backend/src/rtb/storage/ingest.py`, `repositories.py`, `schema.py`: immutable run/deal persistence and additive migrations.
- `backend/src/rtb/orchestrator/driver.py`: initial IS execution/ingestion and report wiring.
- `backend/src/rtb/orchestrator/screening.py` and `backend/src/rtb/reporting/approval.py`: existing reconstruction/availability differences.
- `backend/src/rtb/fidelity.py` and `backend/src/rtb/orchestrator/producers.py`: Model1/Model4 distinction and evidence provenance.
- `backend/src/rtb/storage/final_results_report.py`: selected/final/exploratory roles, authenticated context and historical selected-IS fallback.
- `backend/src/rtb/campaign/professional_approval.py`: existing professional approval integration; preserve its authority and decisions.
- `backend/src/rtb/api/projections.py`, `frontend/src/api/types.ts`, `frontend/src/components/EvaluationDossier.tsx`: API/UI extension seams.
- `frontend/src/pages/FinalResultsPage.tsx` and `frontend/report/final-results/`: existing final-result surfaces and their rendering tests.
- `frontend/e2e/results-interpretation.spec.ts`, `frontend/playwright.config.ts`, `frontend/vite.config.ts`: isolation patterns and current proxy/server constraints, not permission to launch them.
- `backend/tests/fixtures/tester_reports/real_backtest_report.htm`: captured native report; not proof of all MT5 layouts.

**Next step:** Pi implements all approved sequential slices when its current unrelated work is complete;
the planning/audit session then reviews the actual candidate and AC01-AC20 evidence. Initial Model1-only
completion, raw JSON-only exposure, or missing mandatory visual proof is partial delivery, not completion.
