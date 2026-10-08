# Unify IS and OOS result metrics, persistence and presentation without changing decisions

**Decision date:** 2026-09-25. **Status:** implementation partially verified; visual acceptance remains open. See `odd/tasks/model1-is-results.md` for bounded runtime evidence and unresolved checks.
**Owner:** user-directed implementation by Pi, followed by an independent implementation audit.

**Approved scope revision, 2026-09-25:** this consolidated plan supersedes the initial-Model1-only
restriction. One delivery now covers initial Model1 IS, selected/revalidated IS, final OOS, and their
descriptive comparison. The filename and feature identity remain stable for existing references.
The user approved the complete expanded delivery and retained the explicit future deferrals below.
This document records scope and design; it does not authorize an MT5 run, campaign continuation,
OOS consumption, production database migration, deployment, trading, or a change of delivery policy.
The original planning session only inspected source and recorded this plan; subsequent bounded implementation and verification are tracked in `odd/tasks/model1-is-results.md`. This plan does not itself establish whole-feature completion.

**User clarification, 2026-09-25:** the target is professional global metrics over each complete test
window, separately for initial IS, selected IS and final OOS. The monthly example illustrated a future
comparison; it is not a requirement for new monthly series, rates, dashboards or normalization.
The displayed completed-trade count means one provable opening-through-full-close operation, counted once.
Native trade/deal counts retain their own definitions. This revision also requires a dedicated factual
backtesting module document with concise `CLAUDE.md` and general-guide links during Pi's implementation,
not in this planning session.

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
The operator guide must explain the implemented results and navigation accurately, with verified links.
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
   durations, supported breakdowns, statistical panels, and their quality/availability indicators.
   Global summaries cover the exact full test window. Preserve supported temporal panels without adding
   new monthly analytics, annual/monthly averages or time-normalized metrics to this delivery.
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
9. Add a distinctly defined completed-round-trip count where full lifecycle evidence proves it; keep
   original native Total Trades/Total Deals and existing summary/gate fields unchanged and separately labeled.
10. Create a comprehensive dedicated IS/OOS module document, with concise links from `CLAUDE.md`
    and the existing general operator guide, verified against implemented behavior (section H).

Wire existing initial ingestion, selected shortlist/revalidation producers and recoveries, and final professional
OOS producer/recovery paths to the shared snapshot service without expanding signed canonical report payloads.
Only the selected IS execution receives this role; enriching every shortlist/grid point is not required.
Prove integration with captured fixtures/fakes only: no new real backtests, OOS consumption or old campaign reruns.

Native labels and recomputed RTB metrics must remain distinct even when they describe similar quantities.
This delivery does not add unrelated native Sharpe/Recovery/etc. fields merely because the report contains them.
Existing significance, Sharpe and Monte Carlo logic remains unchanged and clearly labeled by its current basis.
In particular, an existing 95% win-rate confidence interval is not a future-performance prediction interval.

## Explicitly deferred, not canceled

**Scope reconciliation, 2026-09-25 (latest decision, Engram #9202):** the
[canonical status register](../DEFERRED_WORK.md) owns current scope status. Its separately approved A1/P2
work covers percent ranges, SPP statistics, optimization-profile diagnostics, existing Reports integration,
bounded selection with a configurable maximum of 1000 distinct optimization/profile backtests, and a
sensitivity-phase guide. That work is not implemented by this plan and is not a new requirement here.
Expanded joint-parameter robustness (P1) is explicitly **deferred**, while existing combinatorial
optimization is preserved; it is distinct from approved bounded selection. Monte Carlo enhancements
remain deferred. The approved ceiling is a maximum, not a minimum, runtime promise or implemented default.

The following remain accepted future directions, outside the first delivery:
- Richer sensitivity/robustness results beyond that exact approved subset, and uniform rich snapshots for every optimization grid point; additional joint robustness remains explicitly deferred.
- Future multi-metric demo/live compatibility monitoring, predictive/control bands, a new edge-loss statistical engine, and new suspension/approval thresholds; no count-only classifier or statistical method is selected here.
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
- Formula/algorithm version and basis: gross/net, balance/equity, native trade/deal, paired slice or completed round trip, clock, and observation window.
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
Preserve exact configured and observed window bounds and their clock meanings where known, rather than
inferring the full test period from first/last trades. Retain this evidence for future approved analysis;
it does not require new calendar-month coverage, frequency series or period normalization now.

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

**Completed-trade contract:** one operation runs from its provable opening through full closure and is
counted once. An entry and an exit are not two trades; partial-close slices are not separate completed
operations. Introduce an additive, explicitly named derived count (for example `completed_trade_count`)
for the user-facing completed-trade headline. Preserve native Total Trades/Total Deals and existing
`total_trades`/`trade_count` fields with their original bases, hash inputs, gate and objective semantics.
Do not relabel them as completed round trips unless their actual evidence proves that convention.

Reuse existing pairing and cost economics; aggregate slices into a full closed lifecycle only when
source identity, ordered volumes and closure evidence support that association. Positions still open
at the observation end are incomplete, excluded from the completed count and visibly reported as such.
Ambiguous linkage, reversals, concurrent positions or incomplete coverage must not become an invented
lifecycle or a zero count: expose unavailable/inconclusive with reason. Report incomplete counts only
where provable. Retain existing slice/native-based statistics with explicit denominators; do not silently
rebase win rates, averages, durations or costs onto the new headline count. This bounded derivation is
not an unrelated pairing, position-telemetry or execution-engine redesign.

| Synthetic lifecycle evidence | Completed operations | Native deal events in this example |
| --- | --- | --- |
| One entry, one full exit | 1 | 2 |
| One entry, two partial exits that fully close the position | 1 | 3 |
| One entry, position remains open at observation end | 0 completed; 1 incomplete if proven | 1 |
| Identity cannot resolve the opening-to-closing association | Unavailable/inconclusive, not 0 | Preserve the evidenced native count separately |

These examples define the derived operation count, not a universal MT5 Total Trades convention.

| Case | Required behavior |
| --- | --- |
| Complete evidence proves no completed operations | Completed count zero; incomplete positions reported separately if present; undefined conditional averages/ratios unavailable; deposit/provenance retained |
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
Keep the existing Reports index -> candidate -> IS / OOS / IS+OOS workflow. Place expanded grouped metrics
inside those backtest sections, with initial Model1 separately identifiable; retain later sensitivity,
robustness and Monte Carlo sections and their existing functions as distinct modules.
GET/UI reads preserve logical result and schema immutability: no application data/schema writes,
migrations, ingestion, backfills, metric/snapshot recalculation or regeneration, artifact publication/file writes,
application-initiated checkpoint/journal-mode changes, or tester/process launches.
The only filesystem exception is SQLite-native coordination of the exact declared source through its
`-wal`/`-shm` files during genuinely read-only `mode=ro`/`query_only` connections. It does not cover
application-written sidecars, arbitrary matching suffixes, appended application transactions, stale results,
`immutable=1`/`nolock` on mutable sources, or disabled safety checks. Native coordination effects do not
authorize logical result mutations; fresh committed data and transaction snapshot semantics remain intact.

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

### H. Required dedicated backtesting module document

> **Status (verified 2026-10-05, dispatch ctx_3979f5685e34):** `docs/BACKTESTING.md` now EXISTS
> (83,983 bytes) as the canonical detailed module reference and is linked from `CLAUDE.md:55` and
> `docs/GUIA_DE_USO.md:777,873`. It covers the three run roles, the descriptive IS+OOS comparison,
> the metric vocabulary and the full metric catalog. The earlier source-map claim "not yet created"
> was stale and is corrected above. Section H's content/verification contract below remains the
> authority for whether it FULLY satisfies AC23 (anchor/navigation and no-duplicated-formula checks
> are verified in the AC reconciliation, not asserted here).

Pi must create `docs/BACKTESTING.md` as the single canonical detailed technical/user reference for the
backtesting IS/OOS module. The scoped documentation inspection found no existing equivalent dedicated
manual, and this path was absent. Recheck before implementation and preserve any concurrent documentation.
This dedicated document, not merely a subsection of the general guide, is a required delivery artifact.
Use professional English for the new document under the repository's default artifact-language rule.

Add concise references from `CLAUDE.md` and `docs/GUIA_DE_USO.md` to `docs/BACKTESTING.md`.
The general guide's sections 11 (understanding tests) and 14 (observing/exporting/auditing) provide existing
navigation integration points: retain a short Spanish summary/link there rather than duplicating formulas
or the full module manual. Keep one authoritative detail source and reconcile contradictory summaries.
The CLAUDE addition is a locator, not a second manual or a change of operating permissions.
No guide, module document or CLAUDE change is made by this planning session.

Write for a user/operator who did not develop RTB. Required coverage:
- Purpose and responsibilities: what MT5 executes/reports versus what RTB parses, derives, stores and presents.
- Actual stage flow and eligibility: initial Model1 IS, selected/revalidated IS, final OOS and descriptive
  comparison; distinguish execution model, EA chart timeframe, test windows and clock provenance.
- Every displayed metric: definition, formula or native source, units, gross/net and balance/equity basis,
  completed-operation/native-deal/native-trade/slice denominator, availability and useful interpretation limits.
- Evidence -> persistence -> API -> existing UI flow, identity/version traceability, practical Reports
  navigation for approved/rejected candidates, and how to find initial versus selected IS without substitution.
- Legacy/missing evidence, no trades, still-open/partial or ambiguous lifecycles, unsupported attribution,
  balance curves versus native equity scalars, and per-metric comparison/reset-capital limitations.
- Execution safety/current gates, reproducibility and verification limits, actual capabilities/noncapabilities,
  and deferred multi-metric demo/live monitoring without profitability or automatic edge-loss promises.
- Verified links to existing sensitivity, robustness and Monte Carlo documentation as separate modules;
  explain their relationship without expanding their implementation or duplicating authoritative methodology.

Document implemented/evidenced behavior separately from legacy limitations and planned/deferred features.
Use labeled synthetic examples or captured examples with provenance; never describe this plan as runtime proof.
Validate navigation, metric coverage, formulas/count examples, current gate descriptions and local links/anchors
against the final tested candidate. Do not launch production services or campaigns merely to illustrate the guide.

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
| 1. Shared contract and parser extension | Typed optional native additions, units/statuses, distinct DD pairs, role identity and provable completed-lifecycle count; fixture/edge-case/count-basis tests and old canonical payload/hash proof | New extension parser/domain only |
| 2. Initial IS durable vertical slice | Additive schema/repository, raw evidence, reusable derivations, pure API and basic existing presentation for initial IS; atomicity, replay, reopen and legacy tests | Extension association/service/projection only; original rows preserved |
| 3. Selected IS and final OOS integration | Same service/contract in existing selected shortlist/revalidation and final professional producer/recovery seams; role/run collision, exactly-once replay and receipt/seal compatibility tests using fakes | New integration hooks only; original signed payloads and research execution unchanged |
| 4. Professional all-role presentation | Organized dossier/standalone/final details, explicit selectors/provenance, responsive accessible states for each role; functional/rendering tests | Extension sections and shared presentation wiring only |
| 5. Descriptive comparative view | Per-metric comparability, signed-unit differences, source context, overlap caveats and separate curves; missing/mismatch/zero/negative/reset-capital tests | Comparative read model/view only; individual snapshots unchanged |
| 6. Integrated and visual acceptance | All roles through producer/recovery, reopen/API/all surfaces, all tabs and approved/rejected states; isolated rendered screenshots, lifecycle-count assertions and compatibility/safety evidence | Test and extension integration, not unrelated work |
| 7. Dedicated module document and final handoff | Create docs/BACKTESTING.md covering section H and add concise CLAUDE/general-guide links; verify metric coverage, examples, navigation, implemented/legacy/future distinctions and links against the tested candidate | Dedicated document and concise guide/CLAUDE references only; no operating-policy changes or other-module rewrites |

Keep tests and documentation with each coherent behavior. About 400 authored changed lines per task is
an advisory planning heuristic, not a cap or reason to omit tests, minify, or split a coherent behavior artificially.
Record actual progress only after observing the outcome and applicable checks; checkboxes are not approvals.

## Acceptance and verification matrix

### Current bounded renderer evidence (2026-10-04; not whole-module acceptance)

The isolated current-renderer check under `.rtb-oos-visual-check/run-output-01/` through `run-output-03/` completed four distinct standalone/final-results × desktop/mobile cases. Final `run-output-03/result.json` SHA-256 `ce80c86e913959a6f365aee4d548e3f1b9bd7502246d2da005982c0b6e9b9ed5` contains 82 unique checks: 77 PASS, 5 inherited FAIL, none pending. Standalone is a labelled synthetic UI fixture rendered by the real pure emitter from preserved measurement samples with a coherent declared window; it is not authenticated strategy performance. Final-results uses pinned current assets and captured API payloads. The historical EURUSD/D1 OOS HTML was not passed off as current. Complete commands, source hashes, screenshots, partial-run/unknown browser-disconnect history, and the eight-finding matrix belong in `odd/tasks/model1-is-results.md`; Root must retain a separately verified S2 archive of these new runs before cleanup.

The bounded findings are: standalone mobile effective chart labels **7.093px**, below the 9px review criterion; final-results mobile labels **10px**; neither measured mobile page overflows horizontally. Both standalone last-point tooltips strictly escape the chart's top by **0.0078125px**, but a fractional rectangle failure alone does not establish visibly clipped content. The remaining two standalone-mobile selection FAILs are **harness artifacts**: the fixture's samples sit 23 hours within the declared window and their markers align with data-domain X, not the plot edges the harness incorrectly asserted. Final-results tooltip chart/viewport checks passed on both viewport classes; identical first samples across runs make first-run attribution ambiguous, not an invented `final_oos` identity. Do not turn either fixture's rendered numbers into an authenticated InitialM1/selectedM4/final-OOS financial claim.

This historical four-case result is partial evidence for AC17/AC18, **not** their closure. A later bounded correction of the standalone chart floor is recorded separately below. IS+OOS comparison, all three role contexts, approved/rejected/legacy/partial states, keyboard and local-scroll access, focus, contrast, non-color cues and full-page visual review still require their own applicable proof; static source sharing does not certify them.

**Later standalone correction (2026-10-04):** `frontend/report/shared/base.css` and `frontend/report/backtest/page.test.js` were changed for the mobile tick floor and scoped narrow/desktop layout. Independent `npm run test -- report` with the SHA-verified retained `RTB_U4B_REOPEN_PROOF` prerequisite passed **471/471** (16 files, exit 0). A fresh synthetic fixture emitted by the real renderer and inspected with isolated Playwright passed **74/74** checks at 390×844, 320×640 and 1440×900: minimum effective tick **9.1461px** on both mobile widths (unchanged 9px criterion), no document horizontal overflow, all six first/last pointer and tooltip identities, and nine hashed PNGs. The full-width desktop chart remained 1090px; small charts returned to their prior 608px SVG width. Evidence is `.rtb-oos-visual-check/mobile-tick-fix-01/run-output-04/result.json` SHA-256 `9e59721a875b46fa93d374b66a4088ab4685989a2b2e4e1328efb7f484d9e2cc`; its manifest lists the screenshots. This fixture has no InitialM1/selectedM4/final-OOS authority. The final-results asset closure was unchanged, not newly browser-tested. AC17/18/20 and whole-module completion remain **partial**. Later W3 isolated browser captures, when present, are separate synthetic fixture evidence, not authenticated MT5/native proof; the complete feature remains partial until all applicable acceptance checks are explicitly closed.

The AC01–AC23 crosswalk below separates prior bounded implementation evidence from each dated visual measurement. Historical VC04 reported 188 reporting + 277 capture + 421 UI = **886 functional passes**, plus its own Ruff/build proof, bound to its candidate rather than the later fixture. Those historical counts are not a new 886-test result and do not certify accessibility or all current browser scenarios.

| AC | Current evidence classification | Remaining boundary |
| --- | --- | --- |
| 01 | Prior bounded U1 parser evidence; not rerun | Distinct DD-event pairing remains bound to prior tests, not this UI capture. |
| 02 | Prior bounded U1 optional-value evidence; not rerun | Browser fixture does not sweep missing/nonfinite cases. |
| 03 | Prior bounded U1 economics/pairing evidence; not rerun | No new native deal calculation. |
| 04 | Prior bounded U3 signed-evidence compatibility; not rerun | Synthetic UI fixture grants no receipt or approval. |
| 05 | Prior bounded U2/U3 three-role identity evidence; not rerun | Never substitute the fixture for an InitialM1/selectedM4/OOS row. |
| 06 | Prior bounded U2/U3 reopen evidence; not rerun | No real database opened during visual work. |
| 07 | Prior bounded U2/U3 replay/recovery evidence; not rerun | No drive or OOS replay executed. |
| 08 | Prior bounded U2/U3 rollback/duplicate evidence; not rerun | No storage mutation attempted. |
| 09 | Prior bounded U2/U3 legacy-read evidence; not rerun | Browser fixture does not authenticate legacy evidence. |
| 10 | Prior bounded read-only GET evidence; not rerun | Isolated static routing is not a fresh SQL trace. |
| 11 | Prior bounded U4b.4 three-surface/reopen equality; this capture checks two presentation surfaces | Other roles and surfaces retain their separate proof obligation. |
| 12 | Prior bounded optional-sink producer evidence; not rerun | Pure emitter fixture is not a producer run. |
| 13 | Prior bounded U5 metric-specific comparability; not rerun | IS+OOS comparison was not rendered here. |
| 14 | Prior bounded U5 delta-label evidence; not rerun | No current comparison delta sampled. |
| 15 | Prior bounded U5 separate-curve evidence; not rerun | No current comparison curve sampled. |
| 16 | **Rendered role/state evidence added** (ctx_501d3c9638c1): React dossier `react-run-02` 768 PASS/0 FAIL and report `run-output-06` 723 PASS/0 FAIL cover initial/selected/final + IS+OOS comparison and approved/rejected/legacy/missing/one-run/partial/loading/error/empty on synthetic fixtures | Lifecycle/authenticated-role variants and exhaustive per-role metric comparison (bounded 6/role) remain open; synthetic, not authenticated. |
| 17 | **Partial current rendered evidence**; standalone 7.093px→9.1461px correction retained; new section-screenshot coverage inspected at 1440/390/320; a genuine 320px React availability overflow was fixed (`role-availability` wrap) | Named open finding: re-emitted final_oos synthetic equity trace is invisible because its captured curve (2019-20) precedes its captured OOS window (2021-22) — a synthetic-data coherence artifact, not a render bug; uncapped full-page/section-budget cells remain PENDING. |
| 18 | **Rendered accessibility evidence added**: keyboard stage nav, local table/chart scroll where actually overflowing, focus-visible, contrast measured (0 pending), non-color textual state, deliberate loading/error/empty with consumed response digests | Screen-reader certification and the exhaustive unknown-paint adjudication remain out of scope/open. |
| 19 | Boundary respected by this task: no real DB, MT5, OOS, trades or decision change | Historical broader scope tests not rerun. |
| 20 | **Partial delivery proof**: old FAILs retained; this round adds `react-run-02`/`run-output-06` result manifests, section-screenshot hashes, product-fix hashes and a PASS/FAIL/PENDING matrix | PENDING screenshot/section cells, the final_oos coherence finding and the bounded-metric/screen-reader gaps remain; not a whole-module pass. |
| 21 | Prior bounded full-lifecycle trade counting evidence; not rerun | Fixture numbers do not establish native deal accounting anew. |
| 22 | Prior bounded full-window metrics evidence; not rerun | Fixture window was intentionally relabelled for presentation, not financial authority. |
| 23 | Historical U7 documentation structurally Root-accepted | This update adds only the bounded visual status; links/content still governed by the established doc tests. |

> **Supersession note (2026-10-05) — documentation only; this is NOT new runtime validation, and NO suite was re-run to produce it.** The table directly above is the dated 2026-10-04 renderer record, and its AC16/AC17/AC18/AC20 rows still read their evidence as partial. That is left in place verbatim and every historical status, hash and locator above is preserved unchanged — this note annotates, it does not rewrite or delete. For the CURRENT status of record, read the accepted AC01–AC23 matrix at `odd/tasks/model1-is-results.md` §"AC01–23 evidence reconciliation — ctx_6ca431677929" (its status line reads **23 PASS · 0 PARTIAL**), granted as bounded **local functional** acceptance by Root's 2026-10-05 closure disposition at the top of that same file. The two documents disagree because they are dated measurements of different rounds, not because the rows above were ever wrong: where this table says partial and that matrix says PASS, the matrix is current and this table is history. Nothing here is a native review receipt, deployment authorization, profitability claim or live-MT5 validation, and no acceptance scope is changed by this note.

Root independently copied and SHA-checked **126 files / 11,849,959 bytes** into retained `S2/evidence/current-oos-ui-01/repo-local-final-02/`, including `evidence-manifest-run03.json` SHA-256 `c02c2c968b5052dd8b42d594ae986c03771d3f54cea6eca34db9e9a0d48cebbd` and three run roots. The earlier `repo-local-final-01/` remains an immutable pre-run archive. `.rtb-oos-visual-check/` still exists because cleanup was blocked before process creation by execution policy; no deletion retry belongs to this task.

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
| AC10 | Reads preserve logical result immutability | SQL tracing/authorizer and filesystem/process controls show no forbidden application write, migration, backfill, regeneration, checkpoint/journal change or launch on GET/render; distinguish exact-source SQLite-native WAL/SHM coordination and prove fresh committed reads with transaction snapshot semantics |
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
| AC21 | Completed trades count full lifecycles once | All-role fixture/reopen/API/render assertions: entry + exit = 1 completed/2 deals; entry + two closing slices = 1 completed/3 deals; open-at-end excluded and marked incomplete; ambiguous identity unavailable, not zero; native/legacy counts and statistical denominators unchanged |
| AC22 | Metrics retain the approved full-window scope | Global metrics bind each run's exact test window and evidenced clock; raw ordered deals remain reproducible; existing temporal panels preserved without new monthly series/rates, annual/monthly averages or normalization |
| AC23 | Dedicated module documentation is accurate and discoverable | docs/BACKTESTING.md exists as canonical detailed IS/OOS reference covering every displayed metric and section H topic against implemented evidence; synthetic/captured provenance labeled; Reports navigation and local module links/anchors validated; concise CLAUDE and general-guide links resolve without duplicated formulas or policy changes |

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
Include AC21-AC23 evidence, the completed-trade definition and limitations, and the verified operator-guide
locator. Guide completion is required; a plan, raw metric inventory or undocumented UI is not its substitute.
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
- `docs/GUIA_DE_USO.md`, sections 11 and 14: existing general operator guide and Reports navigation; concise future link to the dedicated module document.
- `docs/BACKTESTING.md`: **exists and is the canonical detailed module reference** (83,983 bytes, verified this dispatch). It covers the three run roles (`initial_is`/`selected_is`/`final_oos`), the descriptive IS+OOS comparison, the metric vocabulary and the full metric catalog, and is linked from `CLAUDE.md` and `docs/GUIA_DE_USO.md`. The earlier "required new dedicated module document, not yet created" note was stale; content and verification contract in H remain authoritative.
- `docs/DEFERRED_WORK.md`: canonical separately owned scope/deferment register; this plan does not edit it.

**Next step:** Pi implements all approved sequential slices when its current unrelated work is complete;
the planning/audit session then reviews the actual candidate and AC01-AC23 evidence. Initial Model1-only
completion, raw JSON-only exposure, missing mandatory visual proof or an unfinished operator guide is partial delivery.

## Pi handoff amendment — full-window metrics and completed operations

**Authoritative clarification, 2026-09-25:** this amendment supersedes any prior chat/prompt interpretation
that requested new monthly frequency analytics. Deliver professional global full-test-window metrics for
initial IS, selected IS and final OOS, plus the existing descriptive IS+OOS comparison; preserve supported
temporal panels, but add no monthly/annual averages, new monthly dashboard or normalization by assumption.
Completed trades mean provable full round trips counted once, including partial exits only once on full
closure; open operations are incomplete, ambiguity is unavailable, and native/legacy counts remain distinct.
Apply section D and AC21 without changing legacy economics, canonical identities, gates or objectives.

Keep expanded details in the existing Reports -> candidate -> IS/OOS/IS+OOS sections and retain
sensitivity/robustness/Monte Carlo as separate modules. Create section H's dedicated factual
`docs/BACKTESTING.md`, verified against actual implemented behavior, with concise links from `CLAUDE.md`
and `docs/GUIA_DE_USO.md`. The dedicated document owns full module detail; a general-guide subsection alone
does not satisfy delivery, and other modules are linked rather than rewritten.
Future multi-metric demo/live monitoring remains deferred until the stated prerequisites and explicit approval.
All original safety, isolation, testing, compatibility and user-owned delivery-authority requirements above
remain in force. This amendment adds no runtime authority or second workflow; this session edits only this plan.
