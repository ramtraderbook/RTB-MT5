# Backtesting evidence: in-sample, out-of-sample and their descriptive comparison

This is the detailed reference for the backtesting results module of RTB-MT5: what
MetaTrader 5 (MT5) executes and reports, what this program parses, derives and
persists on top of it, every metric the existing surfaces display, how to reach
those numbers in the running interfaces, and what the numbers cannot support.

It is written for an operator or reviewer who did not build this codebase. It is a
manual, not a plan and not an inventory of raw JSON.

**Where this document sits.** It is the single authoritative detailed source for
this module. `CLAUDE.md` links to it as a locator only, and the general operator
guide (`GUIA_DE_USO.md`, sections 11 and 14) carries a short summary and a link
instead of duplicating the formulas. Sensitivity, robustness and Monte Carlo remain
separate modules; this document links to them and does not restate their
methodology.

## Status of the evidence behind this document

Definitions are not measurements. Controlled tests and captures with doubled MT5
boundaries are not live-MT5 evidence. Visual layout and accessibility acceptance
remain unestablished.

No claim in this document is a profitability guarantee, a prediction, or a
statement about a strategy's future behaviour. The planning document
(`archive/plans/model1-is-results.md`) records scope and design intent; it is not runtime
proof and is not a substitute for measurement.

---

## 1. Who does what: MT5 executes, RTB interprets

The division of responsibility is the reason most misunderstandings of these
numbers happen, so it comes first.

| Layer | Owns | Does not own |
| --- | --- | --- |
| **MT5 Strategy Tester** | Executing the Expert Advisor and writing a native HTML report: the results grid, the deals table, the orders table, the initial deposit row | The meaning of the numbers in an operator workflow, currency handling, lifecycle counting, comparison policy |
| **RTB parser** (`native_report.py`) | Reading the native report bytes into typed values. It refuses the report outright, as a hard parse error, when a required summary label is missing, when `Balance Drawdown Maximal:` is not in its expected form, when a present `Total Deals:` is not a non-negative integer, or when a count is negative or non-finite | Adding metrics MT5 never printed, repairing a malformed report, returning a partial or default-filled result |
| **RTB derivations** (`analytics`, `reporting`, `backtest_snapshot_analysis.py`) | Reusing the existing economics: the 19-field performance summary, paired net slices, streaks, hold-time statistics, cost accounting, sampling error, integrity findings | Re-implementing a metric a second time |
| **RTB persistence** (`storage/backtest_snapshots.py`, `storage/ingest.py`) | Committing the extension together with the run it describes; refusing mismatched evidence | Migrating, backfilling or rewriting historical rows |
| **RTB presentation** (React dossier, standalone report pages, final-results report) | Copying persisted values, statuses, units, bases and reasons onto a page | Recomputing, inferring or substituting a value |

A direct consequence you should internalise: **MT5 shows you its own summary grid,
and RTB shows you its own reading of the same run.** Where the two disagree, they
are usually describing different quantities, not contradicting each other. Section
4.2 explains the two disagreements that matter most (gross vs net, and balance vs
equity).

### How MT5 reproduces a run

| MT5 model | Replays from | RTB label | May approve a strategy? |
| --- | --- | --- | --- |
| `Model = 1` | The terminal's M1 bar cache (one-minute OHLC) | non-decisive / selection-only | **No.** Selection and rejection only |
| `Model = 4` | Real tick data | decisive | Yes, when the whole evidence chain verifies |

The distinction is enforced by type, not by convention: the exploratory receipt
refuses to become decisive, and a decisive profile requires `model == 4`
(`fidelity.py`). The closed `funnel-v1` policy fixes exploration and robustness at
Model1, the decisive revalidation and the final out-of-sample run at Model4, and a
two-point ordered shortlist (one finalist is valid when the frozen minimum is one).

Promotion v1 uses the frozen radius, epsilon and minimum-neighbour plateau filter;
its first finalist ranks by worst, median, objective and canonical parameters, and
its second is the farthest eligible point. Existing pins retain that rule. An
explicit automatic-profile configuration may pin `promotion_rule: "zone-median-v2"`
and `promotion_plateau_radius: "0.5"`: every selectable point is eligible, and its
zone score is the median quantized objective within normalized Euclidean radius 0.5,
including itself. If any selectable point has a selectable neighbour within that radius,
the first finalist is chosen only among such supported points; otherwise all selectable
points compete. It maximizes zone score, then its own objective, then canonical
parameters. The second is farthest among points at least 50% of
its positive objective, with ties by zone score, objective and parameters; for a
non-positive first objective the floor is disabled. A floor that excludes all
other points leaves one finalist. Persisted `plateau_worst` is the minimum in the
zone and `plateau_median` is its score. To use v2, a new campaign must declare
`promotion_rule: "zone-median-v2"` and `promotion_plateau_radius: "0.5"` in
**both** its creation request and its pipeline profile. V2 fixes the radius and
floor at 0.5, and requires the unused v1 epsilon and minimum-neighbour controls
to remain at zero. An absent rule means v1; there is no automatic new-campaign
default.
V2 was unreleased before commit 1769f472; no database contains earlier v2 promotions, which do not reconstruct under the supported-first rule.

For profile-bound campaigns, ordinary Model1 runs
from every driver entry point and the owned exploration grid use the frozen
execution profile's deposit, currency and leverage. New classic walk-forward provenance records these
account values; historical evidence is not rewritten. Campaigns without a
profile retain the ordinary tester defaults or their explicitly supplied tester
settings, which new walk-forward provenance records.

**`Model = 1` is not the EA's chart timeframe.** The Explorer is a one-minute OHLC
simulation; the chart timeframe (`H1`, `D1`, ...) is a property of the Expert and
of the requested period. A `D1` strategy evaluated on Model1 is still replayed on
one-minute bars. Do not read "M1" in a stage name as "the strategy trades M1".

---

## 2. The three run roles

Every retained extension belongs to exactly one **run role**. The roles are
declared once in the contract and iterated in a fixed order wherever they are
presented, so a fourth role added later cannot silently disappear from one surface.

| Role (contract value) | Stage it is bound to | Meaning | Authentication is normally | May substitute for another role? |
| --- | --- | --- | --- | --- |
| `initial_is` | `in-sample` | The initial **full-window** in-sample run. The exploratory Model1 baseline | Not applicable — this role carries no professional attempt | **No** |
| `selected_is` | `winner-revalidation` | The selected/revalidated in-sample run that the funnel promoted | Authenticated Model4, when the receipt chain verifies | **No** |
| `final_oos` | `out-of-sample` | The campaign's one reserved out-of-sample look | Authenticated Model4, when the binding chain verifies | **No** |

Three rules follow, and they are the ones most often got wrong:

1. **The initial Model1 run never fills a missing selected-IS column.** It is
   separately accessible and stays separately labelled.
2. **The model is read from evidence, never from the role label.** The heading on a
   card names the model that phase exists for; the measured model is the retained
   context fact `model`, an evidenced MT5 integer. A model the evidence does not
   declare stays unknown, with its reason.
3. **Authentication is read from persisted evidence, never inferred from a name,
   a directory or a stage label.** A historical selected-IS result that cannot prove
   its attempt binding is reported as a documented historical fallback, not upgraded
   into authenticated evidence.

### 2.1 Initial full-window in-sample (`initial_is`)

The first complete in-sample measurement of a minted candidate. Produced by the
standard driver's in-sample step, which retains the exact native report bytes that
step produced. Its extension states `stage = "in-sample"` and an absent attempt
identity, because no professional attempt exists for it.

This is the run to use when you want "what does this strategy look like over its
whole training window, before selection". It is **not** the run to use when you want
"what did the funnel actually pick and revalidate" — that is `selected_is`.

### 2.2 Selected / revalidated in-sample (`selected_is`)

The decisive Model4 revalidation of the shortlist member the funnel promoted. It is
the run whose parameters were chosen, so its evidence is *selection-aware*: the
comparison view says so explicitly, and the value it was chosen for is not
discounted anywhere.

An extension for this role is attached **only when the authenticated attempt
binding verified**. When it does not, the read path reports the absence with its
reason (for example `no_authenticated_attempt_binding_for_this_role`) and never
substitutes another run. Two limitations are disclosed by the read model itself and
should be quoted together with the numbers when they appear:

- `curve_attempt_binding_available` / `curve_attempt_binding_limitation`: the stage
  curve and the professional attempt are bound only when the persisted inputs,
  receipt digest, report digest, parameters and measured metrics all match.
- `curve_authentication`: `authenticated` when the curve matches its explicit
  attempt, receipt and report; `candidate_stage_only` when a curve exists but its
  link to the attempt receipt was not verified.

**Verified native archive without a retained extension.** A selected run may have an
exact receipt-bound native report but no persisted backtest association from which to
read a retained extension. Its separate `archive_detail` copies available native
profit/risk/count scalars and the existing run's derived return/DD and final balance.
The page uses the same summary cards and grouped tables, explicitly labels the verified
archive source, and folds the original extension-absence reason into technical evidence.
It does not set `snapshot.available`, create snapshot identity, or backfill storage.
Native MT5 trade/deal counts remain native counts, not paired slices or proven completed
lifecycles. Stagnation, hit rate and other analyses not supplied by this scalar projection
remain unavailable; no missing value is zero. Receipt hash, attempt, symbol, parameters,
window, outcome and capital checks must all pass before this detail can be attached.

**The same scalar mapping also serves recorded runs in all three roles.** A separate
`recorded_detail` is bound to the caller-resolved role and exact persisted backtest ID;
it neither authenticates a `recorded_only` run nor creates a retained snapshot. An
accepted retained summary remains preferred. Only a genuinely absent extension allows
own-run scalar fallback; a malformed, mismatched or unsupported retained payload keeps
its refusal. The initial IS card exposes its own results in an expandable disclosure,
while selected IS and final OOS use their own existing views. No role borrows another
run's metrics, and documented historical alternatives remain separately identified.

### 2.3 Final out-of-sample (`final_oos`)

The single reserved look at the campaign's out-of-sample period, run on Model4. Its
recorded run, its persisted stage association, its attempt, its binding authority
digest and its receipt are each checked against the others; a mismatch anywhere
leaves the role `recorded_only` rather than authenticated.

Two further facts belong in any honest sentence about this role:

- **The OOS window is past data by construction.** It is a slice of history that was
  reserved before exploration; it is never a future window to be waited for.
- **A campaign can declare that its out-of-sample data was already explored**
  (`OOS_IS_CONTAMINATED`). When it does, the page shows the declaration and states
  that an approval records the completion of the process rather than validating an
  independent out-of-sample result. A contamination declaration is not converted
  into a metric.

### 2.4 The descriptive comparison (not a fourth run)

`Metric | Selected IS | Final OOS | Difference (OOS − selected IS)` is a **read-only
view of two results**, in the same groups as the individual views, from the same
two runs. It is not a fourth backtest, not a combined account and not a global
result. Section 8 gives the per-metric policy.

### 2.5 Models, timeframes, windows and clocks in one place

| Concept | Where it comes from | How it is kept distinct |
| --- | --- | --- |
| Execution model | Retained context fact `model`, evidenced integer 0..4 | Never inferred from a role, a stage or a filename |
| EA chart timeframe requested | Context fact `timeframe`; the report's own declared period is a separate fact (`report_timeframe`) | A dispatch may request a timeframe the report lists differently |
| Configured window | Context facts `configured_start`, `configured_end`, `configured_clock` | Stored as evidenced text; never reformatted |
| Report-declared period | `report_period`, `report_window_start`, `report_window_end` (read from the report's own `Period:` label) | Separate from the configured window |
| Measured window of a dispatch | The summary's own time context (`window_from`, `window_to`, with its reason) | Supplied by the dispatch; the observed deal endpoints fill neither |
| Observed endpoints | `observed_start`, `observed_end` (first/last trading deal row) | Not a window; explicitly a different fact |
| Clock | `observed_clock` and the summary's `clock` — normally `broker_server_naive_unknown_offset` | **A naive broker-server timestamp is never re-labelled as UTC.** No clock is converted |
| Account currency | Context fact `currency`, read from the report's `Currency:` label | Monetary metrics carry the currency only when it was evidenced |

A missing clock, window or currency is `unavailable` with a machine-readable
reason. It is never filled with a plausible default. Final-results charts use the
run's evidenced account currency and the balance samples' own clock, otherwise
explicitly name them undocumented. The legacy `deals.time_utc` column and its
projection fields preserve tester server-calendar values, not UTC instants; their
clock is `broker_server_naive_unknown_offset`. Naive
broker-server or historical timestamps retain their reported calendar components
without conversion. Catalogue entries carry no account-currency/observed-clock
fact in the current API, so their amounts and mini-charts cannot claim USD or UTC.
Evaluation-journey rows have no stage-currency fact or authoritative common-currency
binding in the current DTO. Their monetary amounts therefore remain unqualified
even when the final run itself has an evidenced account currency. Two curves share
one monetary and calendar axis only if both report the same evidenced currency
and an explicitly supported common clock (currently UTC); an unknown clock on
both sides is not proof of compatibility. Otherwise each run gets its own panel,
scale, clock label and dates without silently aligning broker-server wall time.
Portfolio return series retain their clock provenance; aligning multiple monthly
series requires a verified UTC basis. Unknown broker clocks are not evidence of
a shared calendar, even when both use the same unknown-clock label.

The primary completed-trade count is shown only when the retained run proves
`completed_trade_count` on `completed_round_trip`. Without that proof, native
`total_trades` is labelled as an MT5 count, while historical `trade_count` with
`closing_deal_rows` is labelled as reported closing deals. Two partial exits can
be two closing rows for one completed opening lifecycle. The displayed
`max_drawdown_percent` is the percentage **at the maximum monetary balance-DD
event**; a distinct peak can have the largest relative percentage.

---

### Bounded authoring verification runtime

The shared unattended runner accepts optional `tester_timeout_seconds` and
`diagnostic_capture_limit_bytes` only under full-config `mission` or compact-config
`prepare`. These execution-policy fields apply to `run_smoke`, `run_semantic`
and `freeze_and_mint`, not orchestrator full in-sample, optimization, Model4 revalidation,
final OOS or driver runs. Verification telemetry is not a performance measurement.

Defaults remain **300 seconds** and **8388608 bytes (8 MiB)**. Timeout must be a
finite number with `0 < timeout <= 3600` seconds; capture must be an integer in
`1..134217728` bytes (128 MiB). Null, booleans, strings and invalid values refuse
before transport or artifact creation. Explicit defaults add no MCP payload keys.

Partial snippet for either section, **not a runnable complete config**:

```json
{
  "tester_timeout_seconds": 900,
  "diagnostic_capture_limit_bytes": 134217728
}
```

The capture bound covers raw diagnostic appends **per file**, with 4096-byte
historical anchors and limit+1 overflow detection. Oversize evidence refuses;
it is not silently truncated. Derived metadata JSON may exceed the raw bound.
These fields do not enable diagnostics (`smoke_diagnostics` still defaults to
false); semantic verification retains its existing diagnostic behavior. Mint still
runs fresh static checks and a fresh diagnostic, never reusing cached semantic
evidence. Its diagnostic consumes its own Model1 reservation under the selected
limits; changing limits does not authorize replay of a spent reservation.

Limits do not alter EA inputs or logic, risk, capital, the minimum-30-trades rule,
mission bundle/authorization digests, budgets, expiry or owned-job deadlines.
Custom timeouts must fit applicable remaining authorization expiry and original
wall-clock budget at atomic reservation; they never extend either. A shorter job
deadline can still stop work sooner: a timeout is not a completion guarantee.
Native execution still requires a separate explicit grant; no prior grant is renewed.

Separately, profile-bound owned exploratory Model1 work with an authenticated job
progress recorder uses the remaining authorized job/mission time as its fixed total
deadline. After an exactly attributed native finish, 15 minutes without observable
report growth can indicate a possible finalization stall, not a proven deadlock.
Sparse or missing calculation progress, including no trades, is unknown and only
subject to the total deadline. A timeout never seals a partial report. This does not
cover every Model1 path: unsupervised legacy and authoring verification retain their
existing limits, and Model4 keeps its existing supervision.

## 3. Stage flow, eligibility and which data each stage reads

| Stage | Data | Decisive? | Persisted as a run role? |
| --- | --- | --- | --- |
| Smoke | M1 OHLC | No | No |
| Semantic verification | M1 OHLC | No | No |
| Initial in-sample | M1 OHLC | No | Yes — `initial_is` |
| Optimization grid exploration | M1 OHLC | No | No |
| Robustness (sensitivity, classic walk-forward) | M1 OHLC | No | No |
| Monte Carlo | None — resamples persisted deals | No | No |
| Decisive revalidation (ordered shortlist) | Model4 real ticks | **Yes** | Yes — `selected_is` |
| Causal evidence (funnel) | The accepted revalidation execution | Yes | Supplied by that run, not a separate role |
| Opt-in funnel true walk-forward (after revalidation, before OOS) | Model4 | Yes | No |
| Final out-of-sample | Model4 real ticks | **Yes** | Yes — `final_oos` |
| Legacy true walk-forward, legacy causality | Model4 | Yes | No |

New Model1 screening outcomes retain available profit factor, maximum drawdown
percent, expected payoff and balance stagnation days from the same parsed report.
Unavailable metrics are omitted; historical outcomes are not changed. These
additional descriptions do not alter the objective or shortlist.

For new pins, `GET /walk-forward-policy` recommends `classic-wf-policy-v1` from timeframe and in-sample geometry only, never candidate metrics. Targets are 6 folds for M1/M5/M15, 5 for M30/H1 and 3 for H2 and above, reduced to fit 230 days per fold (at least two); shorter ranges are refused. The recommendation uses 10 trades per fold, 0.60 profitable fraction and maximum profit share 50% (65%/60% for 2/3 folds, never stricter than the previous table), aligned to the TradeStation walk-forward defaults from four folds on (no run carrying 50% or more of profit; at least 50% of runs profitable). Recommendations are advisory: explicit valid configurations remain accepted and persisted campaign pins keep their thresholds.

The optional `true_walk_forward.funnel_stage` defaults to false and is omitted from canonical JSON when false, preserving historical pins. The recommendation, only for M15/M30/H1 with sufficient in-sample history, is ANCHORED with 545 training days and four 182-day validation windows stepped by 182 days, 0.75 profitable fraction and 0.50 maximum share. Creation refuses opt-in outside M15–H1 or geometry beyond in-sample. After winner revalidation the stage trains on the frozen shortlist and validates in Model4; FAIL rejects with `true_walk_forward:rejected:...`, while INCONCLUSIVE is a terminal technical stop without spending OOS. Approval binds the authenticated evidence. Unattended execution requires `true_walk_forward_model4_dispatches` covering `n_windows * (shortlist size + 1)`; unavailable budget pauses with `true-walk-forward-budget-unavailable`.

`funnel_search_cost` reports measured funnel trial count in the dossier and reports index/API alongside approximate undeflated and deflated significance. It is report-only, never a gate, and does not change the OOS promotion `search_cost` input.

`family_search_cost` adds the informational deflated Sharpe computed with the
whole strategy family's trial total next to the campaign-only figure. The family
is every campaign sharing the same strategy-library entry
(`library_strategy_id`, spanning authored revisions and published versions), the
same symbol, the same timeframe and the same in-sample train/validation window.
The family trial total sums the same funnel trial-count notion `funnel_search_cost`
uses across the read-only final-results/prior-sources registry
(`config/final-results-sources.json`), plus the current campaign, counting each
campaign once by public id even when two sources hold copies. Copies of the
same campaign id are merged by candidate id and evidence: a copy that names an
additional candidate without verified funnel evidence is never overridden by a
stale subset copy that lacks that candidate, verified candidate evidence is
preferred over missing evidence, and duplicate candidate counts are never
summed twice. An explicitly resolved live current-campaign identity that is
unresolved (for example an ambiguous library binding) is authoritative and is
never replaced by an older archive copy from the registry. A campaign's entry
in the library is resolved from its persisted evidence, including
authored-revision bindings, evaluation-link reuse, registration-pending records
and the authentic first-publication chain
`strategy_library_technical_evidence` -> `strategy_library_versions` ->
`library_strategy_id`; multiple differing library entries remain ambiguous and
the campaign is excluded. For the current campaign and every peer campaign the
campaign trial total is the verified native funnel total over ALL of that
campaign's candidates, never the per-candidate `funnel_search_cost` projection
of one candidate; if any candidate lacks verified funnel evidence the whole
campaign is unmeasured (`partial`) and its measured candidate count is never
substituted for the campaign total. The per-candidate `funnel_search_cost`
payload and OOS promotion `search_cost` input are unchanged. It reads other
isolated databases strictly read-only (`mode=ro`, `PRAGMA query_only=ON`) and
never migrates or writes them. An unreadable source, an unverified discovery
root, a declared operational `api` source whose database path is unresolved (for
example the report sink has no operational database path) or a family campaign
without a verified funnel trial count makes the figure `partial` and is never
counted as zero; without a measurable total it is `unavailable`. The unresolved
operational source is still not opened as a source, but it is reported unverified
rather than silently skipped, so incomplete coverage is never labelled complete.
Ordinary non-family source loading is unchanged and still requires the
operational path for an `api` entry. No deflated figure is invented when the
trial total is absent.

The deflated number uses the same `deflated_sharpe_ratio` function as the
existing campaign-only `search_cost` / `funnel_search_cost` block and carries
both trial counts, the undeflated baseline and the approximate-search-cost
caveat. It appears in the generated backtest report (payload paragraph and
metric sidecar key `family_search_cost`), the reports index/API response
(additive field, absent when there is no family evidence), the approval page
when its out-of-sample report carried the block, and the standalone final-results
page/API projection (optimization stage row, computed from the campaign's own
trade ledger). It is informational only: it never changes a verdict, candidate
state, OOS decision or promotion `search_cost` input, and it is not a gate. It
requires no schema change.

Eligibility is determined by persisted state, the pinned policy and gate outcomes —
not by this document. A candidate may legitimately never reach the later stages, and
a campaign whose historical profile predates the pinned execution-fidelity policy
stops before any tester dispatch rather than being repinned.

The order of the visible **states** is not the order of the **measurements**. For the
current profile the grid is explored first, robustness follows, and the decisive
revalidation is what can reject a candidate before the reserved out-of-sample look
is spent. The three post-out-of-sample states re-read already persisted evidence and
do not measure anything new.

---

## 4. How to read a metric: the vocabulary

Every displayed metric carries its own definition, unit, basis, population and
availability. Those five facts, not the identifier, are what make two numbers
comparable — or not.

### 4.1 Units and currency

| Unit | Meaning |
| --- | --- |
| `account_currency` | A money amount in the account currency named by the report. The page appends the evidenced currency when it exists |
| `percent` | A percentage. Some percentages are bounded to 0..100 (hit rates, history quality); a drawdown percentage is **not** capped, because an account can lose more than its initial deposit |
| `count` | A non-negative integer |
| `ratio` | A plain dimensionless ratio (profit factor, return/max-drawdown, payoff ratio) |
| `days` | A duration in days, measured as elapsed 24-hour spans |

A **monetary** metric only carries a currency when the evidence supplied one; a
non-monetary metric may never carry one.

### 4.2 Gross versus net, balance versus equity

These are the two distinctions that most often make two "identical" numbers differ.

| Basis | What it is | Where you see it |
| --- | --- | --- |
| **Gross**, closing-deal rows | The MT5 summary grid's own closing figures, before adding a leg's commission and swap into the trade result | The performance summary's `win_rate_percent`, `average_win`, `average_loss`, and the group labelled "Estadística por deal de cierre (bruto)" |
| **Net**, paired slices | Realised profit **plus both legs' commission and swap, exactly once** | The group labelled "Estadística por tramo emparejado (neto, ...)", the significance panel, and everything in the cost panel |
| **Native account convention** | A value read straight from a native label, kept under MT5's own semantics | All native drawdown, history-quality, bars, ticks and deposit metrics |

Both legs of a round trip are charged **once each**. The tester already applied the
broker's spread and the account's commission, and both are already inside every
number this program reports — so a declared spread or commission is *disclosure
only*, and only a **declared slippage scenario** is charged on top. Charging the
commission again would double it; a test pins that a tenfold declared commission
changes no number.

| Curve | What it is | What it is not |
| --- | --- | --- |
| **Realized balance** | The account's balance after each closed deal, seeded by the opening deposit row | Floating equity while a position is open |
| **Equity** | Not persisted as a series by this extension | The native equity drawdown labels are **scalars**, not a curve |

Importing a native equity-drawdown scalar does not create an equity series, and a
balance curve is not an equity curve. Any metric computed by walking the balance
series (stagnation, drawdown on the balance curve) therefore describes the balance
curve only. **Exposure is not one of them:** it is not read off the balance series at
all, but summed from paired slices and divided by the measured window (section 5.2).
A strategy holding a deeply losing open position through a flat
stretch will show **less** stagnation than its true equity curve would justify. That
is disclosed, not hidden.

### 4.3 Denominator vocabulary: trade, deal, slice, completed operation

Four different populations appear in this module, and they are deliberately not
interchangeable.

| Population token | What it counts | Where it is used |
| --- | --- | --- |
| `native_total_trades` (native) | MT5's own "Total Trades" label, under **MT5's own counting convention**, preserved exactly as printed. It is *not* a universal full round trip: only `completed_trade_count` is a proven full lifecycle | The `trades` group, unchanged |
| `native_total_deals` (native) | MT5's own "Total Deals": individual deal rows (a round trip is normally two) | The `trades` group, unchanged and independently preserved |
| `closing_deal_rows` | Rows that **closed** a position, i.e. realised a result. A reversal or a close-by also realises one | Gross closing statistics and the summary's trade statistics |
| `reported_deal_rows` | Every deal row the report publishes | `deal_count` and the ambiguous-deal count |
| `paired_net_slices` | Closing slices the pairer attributed to an opening, with prorated net | Every net statistic — **a partial exit adds another slice to the same operation** |
| `winning_/losing_paired_net_slices` | The winning / losing subsets of the above | The paired averages and tail statistics |
| `completed_operation` | A provable opening through **full** closure, counted once | `completed_trade_count` only |

The completed-operation count answers a different question from every other count in
the module, and it is the one to quote when a human asks "how many trades did this
strategy make, really".

**Completed-trade contract.** One operation runs from its provable opening through
full volume closure and is counted once.

| Lifecycle evidence | Completed operations | Native deal events in the same example |
| --- | --- | --- |
| One entry, one full exit | 1 | 2 |
| One entry, two partial exits that together fully close the position | 1 | 3 |
| One entry, position still open at the end of observation | 0 completed, and 1 **incomplete** when that is provable | 1 |
| The evidence cannot resolve the opening-to-closing association | Not 0 — `unavailable` or `inconclusive` with a reason | The evidenced native count is preserved separately |

These rows define the derived operation count. They are not a universal MT5
"Total Trades" convention, and the native count is never relabelled as a completed
round trip.

The completed count is produced only when its coverage is complete **and** its
attribution is unambiguous; otherwise every count in the family is null with a
reason and the quality flag names the cause. The refusal reasons are explicit and
distinguishable, including a missing or ambiguous native deal total, a native total
that disagrees with the parsed rows, and an encounter with concurrent, scale-in,
reversal or close-by evidence the v1 rule does not support.

### 4.4 Availability: four states, and why zero is not one of them

| Status | Meaning | Display |
| --- | --- | --- |
| `available` | The metric was measured. **A measured zero is `available` and renders as `0`** | The value |
| `unavailable` | The metric could not be measured from this run's evidence | A dash with its reason |
| `inconclusive` | The evidence was present but could not be trusted (ambiguous attribution, a value outside its declared domain, a non-finite derivation) | A dash with its reason |
| `not_applicable` | The question does not apply (for example the declared slippage scenario when no cost model was declared) | A dash with its reason |

Three consequences worth stating plainly:

- **A missing value is never replaced with a zero.** A dash and a zero are different
  statements, and the surfaces are built so that a refusal cannot read as a
  measurement.
- **A refusal propagates.** When the pairer cannot attribute a deal unambiguously,
  every metric measured over paired slices is reported `inconclusive` together; the
  closing-deal and reported-row populations are deliberately not affected, because
  they come from the report's own rows.
- **A skipped analysis is visible.** If the orphan classifier refuses to resolve a
  threshold, the metrics that depend on that classification are reported
  `unavailable` with the classifier's own reason, rather than publishing the zeros a
  skipped pass produces.

---

## 5. The metric catalog

Each retained run role publishes **64 persisted metrics**, in nine groups, plus the
19-field performance summary and its time context, plus nine structured panels.

| Registry | Count | What it holds |
| --- | ---: | --- |
| Native-extension metrics (`METRIC_DEFINITIONS`) | 18 | 15 native-label entries + 3 derived lifecycle counts |
| Reused rich derivations (`RICH_METRIC_DEFINITIONS`) | 46 | The economics, per-trade statistics, costs, significance and integrity readings |
| **Total per run role** | **64** | Every role carries the complete set exactly once |

The count is structural rather than a written-in breadth: a snapshot is refused
unless it carries **every** registered native metric exactly once, and a rich
payload is refused unless it carries **every** registered rich metric exactly once.
The nine display groups are likewise checked — a metric present in a registry but
absent from the grouping raises an error, so a metric cannot silently vanish from the
operator's view, and `validate_display_groups()` fails if any registered identifier
is not displayed exactly once.

Group sizes in the current contract: economy 7, risk 10, trades 9, closing 3, paired
11, costs 4, significance 5, integrity 11, evidence 4 — total 64 per role.

This catalog describes the metrics' **definitions**. Whether any individual value is
available depends on the run's evidence, and the reason is always displayed beside a
refusal.

### 5.1 Native-extension metrics (18)

These are read from labels in the retained native report, or derived from the
report's retained deals. Each keeps the raw label text and cell position it was read
from as its trace.

| # | Identifier | Native label | Unit | Basis | Notes |
| ---: | --- | --- | --- | --- | --- |
| 1 | `native_total_trades` | `Total Trades:` | count | `native_total_trades` | A required label in the legacy parser |
| 2 | `native_total_deals` | `Total Deals:` | count | `native_total_deals` | Optional label. When it repeats, every occurrence must parse **and agree numerically**, or the metric is inconclusive |
| 3 | `balance_drawdown_maximal_amount` | `Balance Drawdown Maximal:` | account currency | `balance_maximal_money_event` | Money is the **first** component of this label's pair |
| 4 | `balance_drawdown_maximal_percent` | `Balance Drawdown Maximal:` | percent | `balance_maximal_money_event` | The same native event's percentage component |
| 5 | `balance_drawdown_relative_percent` | `Balance Drawdown Relative:` | percent | `balance_maximal_relative_event` | Percentage is the **first** component of this pair |
| 6 | `balance_drawdown_relative_amount` | `Balance Drawdown Relative:` | account currency | `balance_maximal_relative_event` | The same relative event's money component |
| 7 | `equity_drawdown_absolute_amount` | `Equity Drawdown Absolute:` | account currency | `equity_below_initial_deposit` | Money only; no percentage companion exists |
| 8 | `equity_drawdown_maximal_amount` | `Equity Drawdown Maximal:` | account currency | `equity_maximal_money_event` | Money first |
| 9 | `equity_drawdown_maximal_percent` | `Equity Drawdown Maximal:` | percent | `equity_maximal_money_event` | Percentage component of the same event |
| 10 | `equity_drawdown_relative_percent` | `Equity Drawdown Relative:` | percent | `equity_maximal_relative_event` | Percentage first |
| 11 | `equity_drawdown_relative_amount` | `Equity Drawdown Relative:` | account currency | `equity_maximal_relative_event` | Money component of the same event |
| 12 | `history_quality_percent` | `History Quality:` | percent | `native_history_quality` | Bounded 0..100 — the only capped percentage in the native set |
| 13 | `bars` | `Bars:` | count | `native_report_bars` | Native report history figure |
| 14 | `ticks` | `Ticks:` | count | `native_report_ticks` | Native report history figure |
| 15 | `initial_deposit` | `Initial Deposit:` | account currency | `native_initial_account_deposit` | The native deposit label. The **opening balance row's** level and time are a separate retained fact |
| 16 | `completed_trade_count` | — | count | `completed_round_trip` | Derived: provable full lifecycles, counted once |
| 17 | `incomplete_trade_count` | — | count | `incomplete_opening_lifecycle` | Derived: provable openings still exposed at the end of observation |
| 18 | `paired_slice_count` | — | count | `paired_slice` | Derived: attributed closing slices. **Not** completed operations |

Two read-side details that are easy to misread from raw JSON:

- Each drawdown label is a **different native event**, not an interchangeable
  name for one pair. "Maximal" reports money first; "relative" reports percent
  first. The extractor parses each pair in its own documented order and refuses a
  negative component, so a swapped pair is a refusal rather than a plausible number.
- The three derived lifecycle counts are served through the native-extension
  registry, so a raw payload shows `registry: native_snapshot` beside
  `source: rtb_derived`. They are RTB derivations; the registry field is the group
  they are published in.

A native drawdown magnitude is a non-negative number and a negative one is refused.
A drawdown **percentage** is not capped at 100. Inside **this extension**, a native
percentage that fails to parse, a value outside its own domain, a repeated label other
than `Total Deals:`, or a non-finite value degrades **that metric** to inconclusive
with its raw trace — it does not fail the whole run. That tolerance belongs to the
extension and does not relax the **legacy parser's own acceptance rules**, which still
refuse the report outright: a missing required summary label, an unrecognised
`Balance Drawdown Maximal:` form, and a present `Total Deals:` that is not a
non-negative integer remain hard parse errors, re-run and re-pinned by the controlled
refusals test.

### 5.2 Reused rich derivations (46)

These are computed by the existing RTB modules and copied, not recalculated, by the
presentation layer. "Population" is the denominator the value was measured over, and
it is declared per metric on purpose: two statistics of the same name over different
populations are different numbers.

#### Economy (7)

| Identifier | Meaning | Unit | Population |
| --- | --- | --- | --- |
| `net_profit` | Net profit over the full report window | account currency | closing deal rows |
| `gross_profit` | Gross profit of closing deals | account currency | closing deal rows |
| `gross_loss` | Gross loss of closing deals (native sign preserved) | account currency | closing deal rows |
| `profit_factor` | Gross profit over the magnitude of gross loss | ratio | closing deal rows |
| `expected_payoff` | Average result per closing deal | account currency | closing deal rows |
| `return_to_max_drawdown` | Net profit over the balance-drawdown magnitude. **Not** annualised Calmar | ratio | — |
| `final_balance` | Last realized balance level of the report | account currency | — |

`return_to_max_drawdown` returns an explicit absence when the drawdown magnitude is
not strictly positive. It is never infinity: an infinite value would sort a
one-trade run above every real strategy.

#### Risk and drawdown (10)

The nine native drawdown metrics of section 5.1 are displayed here, together with:

| Identifier | Meaning | Unit | Notes |
| --- | --- | --- | --- |
| `max_stagnation_days` | Longest span, in days, without a new **realized balance** high | days | Measured on the balance curve; a new high is strictly greater, and a trailing stretch below the peak counts |

Stagnation is deliberately carried in the risk group rather than duplicated as a rich
drawdown metric, because the rich registry declares no drawdown metric of its own —
the risk group shows the **native** drawdown evidence.

#### Operations, deals and slices (9)

The two native counts, plus:

| Identifier | Meaning | Unit | Population |
| --- | --- | --- | --- |
| `trade_count` | Closing deals the summary counts as trades | count | closing deal rows |
| `deal_count` | Deal rows reported for the run | count | reported deal rows |
| `paired_sample_count` | Paired net slices the pairer attributed | count | paired net slices |
| `paired_win_count` | Paired net slices that finished strictly positive | count | paired net slices |

plus `completed_trade_count`, `incomplete_trade_count` and `paired_slice_count` from
section 5.1. The section's own group label names its counting unit precisely because
these are different denominators.

#### Closing-deal statistics — gross (3)

| Identifier | Meaning | Unit | Population |
| --- | --- | --- | --- |
| `win_rate_percent` | Share of closing deals with a positive gross profit | percent | closing deal rows |
| `average_win` | Mean gross profit of winning closing deals | account currency | winning closing deal rows |
| `average_loss` | Mean gross loss of losing closing deals | account currency | losing closing deal rows |

A zero-result closing deal counts as a trade, counts as neither a win nor a loss, and
stays in the hit-rate denominator. Folding it into the wins, or dropping it from the
denominator, would flatter the rate.

#### Paired-slice statistics — net (11)

| Identifier | Meaning | Unit | Population |
| --- | --- | --- | --- |
| `net_win_rate_percent` | Share of paired net slices that finished positive | percent | paired net slices |
| `average_net_win` | Mean net result of winning paired slices | account currency | winning paired net slices |
| `average_net_loss` | Mean net result of losing paired slices | account currency | losing paired net slices |
| `largest_win` | Best single paired net slice | account currency | paired net slices |
| `largest_loss` | Worst single paired net slice | account currency | paired net slices |
| `average_hold_days` | Mean paired slice duration | days | paired net slices |
| `median_hold_days` | Median paired slice duration | days | paired net slices |
| `max_win_streak` | Longest run of consecutive winning paired slices | count | paired net slices |
| `max_loss_streak` | Longest run of consecutive losing paired slices | count | paired net slices |
| `payoff_ratio` | Mean winning net slice over the magnitude of the mean losing net slice | ratio | paired net slices |
| `breakeven_win_rate_percent` | The hit rate that payoff ratio requires: `100 / (1 + payoff)` | percent | paired net slices |

A zero-net slice breaks both streaks and starts neither. `payoff_ratio` and
`breakeven_win_rate_percent` are absent, not infinite, when one side of the sample
does not exist.

#### Recorded costs (4)

| Identifier | Meaning | Unit | Population |
| --- | --- | --- | --- |
| `recorded_commission_total` | Commission recorded on both legs of every slice | account currency | paired net slices |
| `recorded_swap_total` | Swap recorded on both legs of every slice | account currency | paired net slices |
| `recorded_cost_total` | Commission plus swap, recorded exactly once per slice | account currency | paired net slices |
| `cost_bearing_slice_count` | Paired slices whose legs recorded a commission or a swap | count | paired net slices |

These are **measured** costs from the report, not assumptions. They are distinct from
the declared slippage scenario in section 5.5, which is an operator assumption and is
labelled as one.

#### Sampling error of the net edge (5)

Computed on **net** paired slices, with the Wald (normal-approximation) interval on
the net hit rate:

| Identifier | Meaning | Unit |
| --- | --- | --- |
| `significance_margin_percentage_points` | Observed net hit rate minus the breakeven rate | percentage points |
| `significance_standard_error_percentage_points` | Standard error of the paired net hit rate, `sqrt(p(1-p)/n)` expressed in percentage points | percentage points |
| `significance_margin_in_standard_errors` | Margin divided by that standard error | ratio |
| `significance_confidence_low_percent` | Lower 95% Wald bound: `max(0, p_percent − Z_95 × SE_pp)` | percent |
| `significance_confidence_high_percent` | Upper 95% Wald bound: `min(100, p_percent + Z_95 × SE_pp)` | percent |

The two bounds are exactly the expressions above, clamped to `[0, 100]` because the
quantity is a rate and cannot leave that range. `Z_95 = 1.959963984540054` is the
two-sided 95% normal quantile at full float precision — not the rounded `1.96`, which
moves the third decimal of a bound — `p_percent` is the observed net hit rate, and
`SE_pp` is the standard-error metric above, expressed in percentage points. The clamp
is not evidence about the approximation: that its adequacy is strained is reported by
its own flag, below.

Read them with four disclosures attached, all of which the panel carries:

- The interval uses the normal approximation. Its adequacy (`n*p >= 5` and
  `n*(1-p) >= 5`) is reported as its own flag rather than used as a gate — an
  inadequate approximation is a caveat on an interval, not a reason to withhold one,
  because withholding would leave a hit rate with no sampling error at all.
- Trades are treated as independent draws. Overlapping positions or entries clustered
  in one regime make the true interval **wider**, so this one is, if anything, too
  narrow.
- A zero standard error (every trade won, or every trade lost) is reported
  unmeasurable, not as a certain answer.
- This is a statement about the **sample**, not a prediction interval for future
  performance, and not a verdict.

#### Attribution, exposure and marked slices (11)

| Identifier | Meaning | Unit | Population |
| --- | --- | --- | --- |
| `ambiguous_deal_count` | Deals the pairing refused to attribute | count | reported deal rows |
| `concurrent_same_side_closes` | Closes that happened with more than one leg open on their own side | count | paired net slices |
| `orphan_count` | Paired closing slices the orphan pass marked in the run | count | paired net slices |
| `orphan_days` | Marked slices' hold times, each slice's duration summed (not a calendar union) | days | paired net slices |
| `orphan_threshold_days` | The orphan threshold this run was judged against | days | — |
| `orphan_threshold_median_days` | The median hold the robust threshold was derived from | days | — |
| `net_attributed_to_orphans` | Net result the marked slices explain | account currency | paired net slices |
| `net_excluding_orphans` | Net result of the slices outside the marked spans | account currency | paired net slices |
| `real_exposure_percent` | Trader time in market: `100 × Σ hold_days of the unmarked (non-orphan) paired slices ÷ measured window days` | percent | paired net slices |
| `nominal_exposure_percent` | Position-time in market: `100 × Σ hold_days of **every** paired slice ÷ measured window days`. Above 100% when positions overlap | percent | paired net slices |
| `measured_window_days` | Length of the window the exposure fractions divide by | days | — |

These points about the orphan family each have a way of being misread:

- **"Orphan" means held disproportionately long relative to what its own exit rule
  permits** — not "losing". The threshold is either *declared* by the design's own
  maximum hold, or derived as a robust multiple (five) of the sample's **median**
  hold. The median rather than the mean, because the marked slices themselves would
  drag a mean upward and hide behind it.
- **Native reports do not supply position identity.** Their Order column identifies an
  order, not a position. Pairing fails closed when unidentified same-side entries
  overlap; an explicitly requested FIFO fallback is flagged. Every emitted slice
  exposes its attribution basis, including FIFO matches with only one available entry.
  When a source supplies position IDs, closes match their own position instead.
- **The exposure denominator is the declared measured window** when a positive one was
  supplied. Falling back to the observed first-entry-to-last-exit span understates the
  window whenever the strategy waited before entering, and the fallback is reported as
  such.
- **Both numerators sum slice DURATIONS; neither is a calendar union.** Each paired
  slice contributes its own `hold_days`, so two positions open at once are counted
  twice: overlap can push the nominal percentage above 100%, and neither fraction is a
  share of wall-clock time that is marked. Partial exits stay separate slices and are
  not deduplicated back into one full lifecycle, so an operation closed in two pieces
  contributes two entries to the sum. These two percentages belong to the retained
  snapshot; the separate trade-metrics exposure in section 5.7 uses an interval union.

#### Native evidence and history (4)

`history_quality_percent`, `bars`, `ticks` and `initial_deposit` are displayed here,
grouped as native evidence and history rather than as performance metrics.

### 5.3 The 19-field performance summary section

Independently of the grouped catalog, every retained role publishes the program's
existing **19-field** performance summary, field by field, as computed. It is carried
separately because it is the table the program already names, and because its
population basis differs from similarly named grouped metrics.

Fifteen numeric fields, each with its own unit and population:

| Field | Unit | Population | Notes |
| --- | --- | --- | --- |
| `net_profit` | account currency | closing deal rows | |
| `gross_profit` | account currency | closing deal rows | |
| `gross_loss` | account currency | closing deal rows | |
| `profit_factor` | ratio | closing deal rows | Carries the finite native `Profit Factor:` scalar verbatim; it is never re-derived here, and a non-finite one is refused rather than converted. Absence is **not** inferred from a sample with no losses — an absent field means no scalar was supplied for this run (`undefined_for_this_sample`) |
| `expected_payoff` | account currency | closing deal rows | |
| `return_to_max_drawdown` | ratio | — | Net profit over the balance drawdown magnitude |
| `trade_count` | count | closing deal rows | Distinct from native MT5 Total Trades |
| `deal_count` | count | reported deal rows | Absent when the report carries no deal total |
| `max_drawdown` | account currency | — | Native Balance Drawdown Maximal, in account currency |
| `max_drawdown_percent` | percent | — | The balance drawdown pair's percentage. Not necessarily the maximum **relative** percentage drawdown — that is the separate native relative metric |
| `max_stagnation_days` | days | — | On the balance curve |
| `win_rate_percent` | percent | closing deal rows | Gross basis; this field spells its unit out in its name |
| `average_win` | account currency | winning closing deal rows | Gross |
| `average_loss` | account currency | losing closing deal rows | Gross |
| `final_balance` | account currency | — | Last realized balance level |

Four timestamp fields, each published **with the clock it was read on** — normally the
naive broker-server clock:

| Field | Meaning |
| --- | --- |
| `first_trade_at` | The first real trade row |
| `last_trade_at` | The last real trade row |
| `balance_series_starts_at` | The **opening deposit's** stamp — the seed of the running peak |
| `balance_series_ends_at` | The last balance point |

The traded range and the balance range are kept apart on purpose: an MT5 deal series
opens with a `type='balance'` deposit that is not a trade, so the two ranges differ by
however long the strategy waited before its first entry. Using the balance series'
endpoints for the traded range would report the deposit date as the first trade.

Two further facts the section states about itself:

- The times are the report's own naive broker-server timestamps, and their UTC offset
  is **unknown**. They are never converted to UTC and never given an offset they do
  not have.
- The measured window is the one the dispatch supplied, not the span the observed
  timestamps happen to cover. When no window was supplied, the status says so instead
  of falling back to the observed span — stagnation ends at the last observed balance
  point and the traded range starts at the first fill, so inferring a window from
  either would understate it.

There is also an explicit absence: an extension written before this section existed
reads back with the summary absent and its reason
(`this_extension_version_predates_the_summary_section`), rather than being
re-derived on read.

### 5.4 Legacy persisted scalars (8)

Beyond the extension, each backtest row carries eight scalar metrics that predate it
and are still read by the final-results catalogue and its cards. They are never
rewritten or repurposed:

`total_net_profit`, `gross_profit`, `gross_loss`, `profit_factor`, `max_drawdown`,
`max_drawdown_percent`, `total_trades`, `expected_payoff`.

These are the numbers on the catalogue's strategy cards and in the "resumen final
registrado" block. Where the extension is absent — a run persisted before it existed,
or one whose stage binding is missing — these remain readable and the extension
reports its absence with a reason.

### 5.5 Structured panels (9)

Panels are blocks of a run, not scalar metrics. A panel that cannot be built is
reported `unavailable`, `inconclusive` or `not_applicable` as a whole, so a page
never draws a chart of dashes where an analysis was impossible.

| Panel key | Label | Kind | Rows / flags |
| --- | --- | --- | --- |
| `by_year` | Per calendar year | buckets | Net, slice count and win count per year, **including years with no trades** |
| `by_weekday` | Per weekday | buckets | All seven weekdays including the weekend pair, so an empty Saturday is visible rather than assumed |
| `by_duration` | Per holding band | buckets | Fixed bands (`<=1d`, `1-2d`, `2-3d`, `3-5d`, `5-10d`, `10-30d`, `>30d`), fixed rather than derived so two runs stay comparable |
| `by_side` | Per direction | buckets | Net, count and wins per direction |
| `monthly` | Per month present in the sample | buckets | The monthly breakdown; no additional monthly series, rates, averages or normalisation |
| `net_result_distribution` | Paired net result distribution | distribution | Equal-width bins over the observed paired net results |
| `paired_net_significance` | Sampling error of the paired net edge | significance | Flags: `normal_approximation_adequate`, `interval_contains_breakeven` |
| `declared_cost_scenario` | Theoretical slippage scenario | costs | Reported vs net-of-declared-slippage net, mean cost per slice, total cost. Flags: `declared_cost_model`, `charges_survive_costs`, `unchargeable_volume_present` |
| `sample_quality` | Sample quality and attribution | quality | Flags: `pairing_ok`, `sample_fully_analysed`, `measured_window_declared`, `sample_has_findings`, `recorded_costs_present` |

Empty buckets are carried, not dropped. A year with no trades, a weekday the strategy
never opened on, a band nothing fell into: each appears and is marked empty. Omitting
an empty bucket redraws the axis around the data and suggests a continuous series that
does not exist.

The declared-cost panel is `not_applicable` when no cost model was declared for the
run, and its `declared_cost_model` flag is `false`. When one was declared, the
scenario charges **slippage only**, on both fills, scaled by each slice's own volume.
Its commission and spread fields are disclosure, never multipliers.

### 5.6 Global scope, not new temporal analytics

Every registered metric declares `window_basis = full_report_window`. Global metrics
therefore bind to the run's exact test window, and the supported temporal panels above
are preserved as they already were. This module adds **no** monthly or annual
averages, no time-normalised rate, no new monthly dashboard and no period
normalisation. This describes the retained snapshot; the separate trade-metrics record
in section 5.7 adds monthly realized changes and annualized monthly Sharpe.

### 5.7 Derived per-trade metrics

`GET /backtests/{backtest_id}/trade-metrics` exposes the current-formula metrics
for a backtest in the API database (404 if unknown). Final-results report details
include `trade_metrics` on `selected_is` and `final_oos`; typed final-results
responses expose both under `trade_metrics`. Each includes formula version,
input fingerprint, provenance, availability-tagged metrics and monthly returns.
`origin` is `stored` or `computed_on_read`; the latter never writes to the source.
A run without a resolvable backtest reports `status: unavailable` with a reason.

`backtest_trade_metrics` is a separate, insert-only backend record per backtest and
formula version. The current formula is `trade-metrics-v2`. Each row stores the input
fingerprint, formula version, computed UTC timestamp and a JSON payload with values,
availability reasons and input provenance. The fingerprint covers the formula version
and canonicalized inputs; it is not authentication of the underlying evidence. An
existing row is never overwritten. Missing or ambiguous inputs remain unavailable,
not zero. The final-results API and summary presentation expose these metrics.

The calculation pairs persisted deals using available position identity or flagged FIFO
when identity is unavailable, and uses profit plus commission and swap as
net. It stores trade count, monthly realized net changes and annualized monthly Sharpe
(risk-free rate zero; monthly change divided by initial capital), expectancy R (mean net
per trade divided by evidenced `InpRiskPerTrade`), SQN (`sqrt(min(N,100))` times mean
net divided by sample standard deviation), and the Wald–Wolfowitz runs Z-score and
its two-sided probability. Exposure is the **union** of open intervals divided by the
run window, unlike the snapshot's summed slice durations. Mean bars per trade counts
chart-period bars during evidenced sessions; it is approximate because holidays are
unknown. Ambiguous clock interpretations may exclude trades, and more than 5% excluded
makes it unavailable. Required capital, window, risk, sessions and broker-clock facts
come from persisted evidence, with their sources recorded in provenance.

New ingests schedule computation after the helper-owned transaction commits; an
externally owned transaction cannot notify that hook and is left for backfill. Computation
failure never undoes the original ingest. The dev launcher upgrades isolated sources on
verified backups and work copies, including current-schema sources missing rows. It
reports per-backtest backfill failures without making an otherwise safe upgrade fail;
the operational database is excluded from that launcher path. The operational database
is migrated at API startup; existing trade metrics are backfilled only by the explicit
flag below.

For an operational database, stop the API, missions and **every other writer** first,
then explicitly run (replace the placeholder with the intended database):

```bash
./.venv/Scripts/python.exe -m rtb.api --db <path> --backfill-trade-metrics
```

The command refuses a missing or non-regular file, WAL/SHM or rollback `-journal`
sidecars (including a hot journal), active queued or
running jobs, schema other than the latest, and failed integrity or migration
attestation. It does not migrate: use the sanctioned migration path separately when
needed. Before writes it creates an integrity-checked SQLite backup under
`backend/var/db-backups/trade-metrics-<UTC stamp>/` and a `.sha256` companion accepted
by `python -m rtb.storage.migration_cli restore --db <path> --backup <backup>`. It
prints its path and counts (`eligible`, `inserted`, `already_present`, `failed`,
`skipped_no_deals`), and exits. Individual failures leave other runs eligible for
insertion and give a nonzero exit; reruns are insert-only. Sidecar and job checks cannot
prove that another writer will not start concurrently, so stopping writers remains an
operator responsibility. Backfill never launches MT5 or changes a verdict.

---

## 6. From native bytes to the page

```
MT5 tester writes report.htm
        │
        ├─ driver / producer reads the exact bytes this dispatch produced
        │
        ▼
build_snapshot_write()  ── parses the bytes, refuses if they do not describe
        │                  the very report being ingested
        │
        ├─ build_snapshot()          → the typed native extension (18 metrics + context + facts)
        └─ build_rich_analysis()     → the reused RTB derivations (46 metrics + 9 panels + summary)
        │
        ▼
record_snapshot()  ── INSIDE the ingestion transaction that writes the run row
        │              validates digest + run identity + candidate identity,
        │              then inserts, or converges on the existing identical row
        ▼
backtest_snapshots (one row per run + stage + attempt + role + versions)
        │
        ▼
snapshot_projection()  ── SELECT-only; validates the persisted payload against
        │                 its own row before serving anything
        ▼
role_snapshots()  ── the three roles of one candidate, in the declared order
        │
        ├─ API dossier projection → React candidate dossier
        ├─ standalone report page → the retained-extension panel for that stage's role
        └─ final-results report   → three phase cards + the descriptive comparison
```

Nothing in the read half can build, ingest, migrate, backfill, launch or write. The
storage read module deliberately imports neither the builder, nor the reuse layer, nor
`rtb.reporting`, nor `rtb.tester`, so a GET that reads a snapshot has no code path to
any of those.

### 6.1 Identity, versions and traceability

A retained extension is identified by, and unique under:

**candidate + original run + stage + attempt + role + schema version + calculation
version.**

The candidate is part of the identity on purpose. The run identity covers the
strategy binding, the metrics and the ordered deal list — and **not** the candidate —
so two candidates can legitimately be bound to the same canonical run, each retaining
its own extension. The same candidate may simultaneously hold an initial-IS, a
selected-IS and a final-OOS extension; the three never overwrite or alias one another.

| Versioned fact | Current value | Where it is declared |
| --- | --- | --- |
| Snapshot schema version | `1` | `backtest_snapshot_contract.py` |
| Snapshot calculation version | `backtest-snapshot-v1` | `backtest_snapshot_contract.py` |
| Rich calculation version | `backtest-rich-v1` | `backtest_snapshot_contract.py` |
| Native extraction algorithm | `native-label-v1` | Per native metric definition |
| Lifecycle algorithm | `pairer-volume-lifecycle-v1` | The three lifecycle counts |
| Formula versions | `performance-summary-v1`, `reporting-analysis-v1`, `reporting-paired-costs-v1`, `reporting-significance-v1`, `reporting-integrity-v1` | Per rich metric definition |

Each metric's own entry also declares its source (`native_mt5` or `rtb_derived`), its
unit, its basis token, its population and — where the contract fixes one — the
measured sample size that population requires. **A consumer must read those fields
before comparing two values**; a value and a unit alone are not enough.

Identity traceability that the surfaces display:

| Displayed fact | What it is |
| --- | --- |
| `run_identity` | The run's own immutable persisted identity |
| `attempt_identity` | The attempt the retained payload carries, or absent for the initial role |
| `scoped_candidate_id` / `scoped_candidate_db_id` | The public slug **and** the numeric row the association was matched against — printed together, never one for the other |
| `scoped_attempt_identity` | The authenticated attempt the **reader** resolved for the role, which is a different fact from the attempt the payload carries |
| `report_sha256` | Digest of the native report |
| `raw_report_sha256`, `raw_report_byte_length` | Digest and size of the **retained raw bytes**, recomputed on read |
| `snapshot_content_sha256`, `rich_content_sha256` | Content digests of the two persisted payloads |
| `evidence_locator` | Where the evidence was read from, kept as provenance rather than re-derived |
| `snapshot_created_at_utc`, `recorded_at_utc` | Extension creation and registration stamps |
| `persisted_generations` | How many retained versions exist for the declared scope |

The evaluator refuses **by name** rather than showing a number, in each of these
cases: the retained bytes do not match their recorded digest; the persisted payload is
malformed; the payload's identity disagrees with the row that persists it; the rich
payload is bound to a different snapshot content; the versions are newer than this
build supports; or the retained run carries more than one extension and the caller did
not declare which one it wants.

Two of these matter enough to quote:

- **The payload's own claims are not authority.** The reader re-derives the identity
  tuple from the payload and compares it with the row, because a swapped payload that
  agrees about the candidate and the run while lying about its role, stage, attempt or
  versions would otherwise be served as this association's evidence.
- **A run holding several extensions is ambiguous, not first-come.** Absent a declared
  scope, the reader answers only when the run holds exactly one extension and reports
  ambiguity otherwise, rather than serving whichever row sorts first.

### 6.2 Replay, conflict and no read-time backfill

| Situation | Result |
| --- | --- |
| The same evidence is recorded again for the same identity | **No-op.** The existing row is returned untouched and its first creation timestamp survives. The creation timestamp is deliberately excluded from the content digest, so an identical replay with a fresh timestamp is still recognised as the same evidence |
| A **different** payload arrives for the same identity | **Refused.** The existing row is not overwritten |
| Two writers race | The loser re-reads; it either converges on the identical row or reports a real conflict. A failed statement writes nothing |
| Evidence does not match the run it would be retained for | **Refused before any row is written** — the raw bytes must hash to the recorded digest, must parse to the very report being ingested, and (for an authenticated attempt) must carry that attempt's own attestation marker |
| A GET reads a run with no extension | Reported absent with a reason. Never synthesised |

The extension commits **inside the same transaction** as the run it describes, or not
at all: the retained raw report bytes and both typed payloads are written together with
the `backtests` row. A close and reopen of the database therefore reads the same
payload back, and the read path re-validates it against the row rather than trusting it.

**No read path backfills.** A historical run without a retained extension stays
without one, reported as an explicit absence. Any future backfill is a separately
authorised operation with source verification — never a side effect of opening a page,
and never a reason to rerun a campaign or to re-spend an out-of-sample look.

---

## 7. Navigating the existing Reports surfaces

Nothing here is a second viewer. These are the surfaces that already exist.

### 7.1 The historical index

`GET /reports/index.html` — reachable from the running API at
`http://127.0.0.1:8010/reports/index.html` — lists every generated report grouped by
candidate, newest group first, with five nullable headline numbers per run taken
from the report's own metrics sidecar (profit factor, return / maximum drawdown,
maximum drawdown percent, stagnation days, trade count); unavailable values remain
dashes. The top of the page links to the final-results report.

Each group carries a **provenance badge** that separates a report emitted by the
pipeline from an exploratory, hand-driven one. This matters when you count: a
candidate can show many reports and only one of them a pipeline measurement, and the
badge states which is which. A dash in a metric column means that row has no such
number — a structure with no selected point, for example — not a zero.

Clicking a report opens the standalone page for that run.

### 7.2 A standalone report page and its retained-extension panel

Each stage's report page carries **exactly one** run role, decided by the report's own
stage:

| Report stage | Role the page may carry |
| --- | --- |
| `in-sample` | `initial_is` |
| `winner-revalidation` | `selected_is` |
| `out-of-sample` | `final_oos` |

Any other stage — smoke, diagnostic, optimization, a hand-driven `--stage` run — has
no role binding, so no extension is embedded and the panel says so. When an entry is
attached, the page verifies that its candidate, role, stage, attempt and nested
identity agree with its own scope **before** showing anything; a contradictory entry is
refused, not partially displayed.

The panel's heading and lead sentence are written by the shared renderer, and the
renderer copies every value, unit, basis, population, status, reason, version and
digest from the published entry. It looks nothing up, infers nothing, recalculates
nothing. It distinguishes four states, and collapsing any two is the defect it exists
to prevent: no entry attached; an entry attached whose own extension is unreadable; an
entry whose identity is not this report's own (a wiring defect, not an absence); and an
entry written under an unsupported version (not read, and not partially read).

The separate standalone base-vs-optimized comparison preserves all nineteen
`PerformanceSummary` fields. Its trade and deal counts show a numeric variant-minus-base
difference without claiming that more or fewer is better; both directions remain
neutral. The four timestamps show their original values but no numeric difference:
subtracting them would produce a duration, not another timestamp or monetary delta.
This comparison does not pool runs or decide which strategy wins.

### 7.3 The final-results report: catalogue, detail, and the IS/OOS views

`GET /reports/final-results.html` — `http://127.0.0.1:8010/reports/final-results.html`
— is the strategy-level surface. It works without Vite and reads the same configured
database (plus any explicitly declared, confined read-only sources).

**Step 1 — the catalogue.** Filters for free text, verdict (including approved, rejected and positive-inconclusive),
symbol and timeframe, with counters for total evaluations, approved and rejected, and
a per-source coverage line that states which declared sources were available and which
were not, with the cause. Cards are grouped by instrument. A card shows the final
out-of-sample net profit, the return/max-drawdown ratio, drawdown percent and money,
the evidenced position-opening count, the recorded verdict badge and the realized-balance mini curve, and
links to the candidate's report. Only evaluations with a recorded final economic
verdict appear — an incomplete campaign does not add a result.

**Reading «Operaciones abiertas».** Catalogue cards, principal IS/OOS summaries,
phase cards, and combined-view headlines count one operation per position opening
within that execution's window. Partial exits add no operations; an evidenced
opening still counts when it has not fully closed at the window's end. This is not
an inventory of positions currently open.

The read-only projection adds `opened_operations` from **completed_trade_count +
incomplete_trade_count in the same admitted snapshot**. Both counts must retain
available lifecycle status, supported versions, their original basis, and full-window
coverage. A historical report additionally needs its byte/identity sidecar and
matching candidate, role, stage, run/attempt and reported window. That binding remains
recorded-only evidence, not execution authentication.

Missing, ambiguous or mismatched opening evidence displays **«No documentado»**,
not zero, closing rows, MT5 `total_trades`, entry rows, or a sibling run's count.
Original closing/deal counts remain available as explicitly labelled technical
statistics. Stored data, historical artifacts, economic gates and statistical sample
populations do not change: a positive opening count does not establish approval or
explain a rejection by itself.

**Step 2 — the candidate report.** The detail view has a breadcrumb back to the
catalogue, a stage rail and a notice carrying the recorded verdict and reason
(and the contamination warning when the campaign declares one). The rail selects
one stage at a time; missing evidence is shown as unavailable or not reached, not
as a failed gate. Its Resumen stage offers IS, OOS, Comparativo, Sensibilidad and
Monte Carlo tabs with ARIA tab semantics and keyboard navigation. Per-run summaries
show recorded metrics, monthly results, methods and provenance; reference panels
identify their source and remain descriptive. The rail also provides a realized
balance terminal, results breakdowns and a trade list. The terminal includes
balance, drawdown and per-trade P/L panes when supported, sample/direction/axis
controls, ruler, PNG export, fullscreen, scale and keyboard controls, and ranked
stagnation periods. Its visible-range figures are derived for visualization, not
new pipeline evidence. See [report presentation assets](../frontend/report/README.md)
for controls, responsive layout and browser probes.

The selected phase and journey panels contain:

| View element | What it is |
| --- | --- |
| Phase selector | Three buttons in the `.selector` control **above** `#runview`, one per view: the final OOS run, the selected/main IS run, and a combined "IS + OOS" period view. Selecting one **replaces the contents of** the `#runview` container below it; the selected button is the one whose `aria-pressed` is true. The selected IS/OOS view places its retained summary and category headings beneath that run's curve; individual metric groups and technical context use keyboard-accessible collapsible disclosures. The `#ejecuciones` cards further down are a separate reference block, not part of this control |
| `#ejecuciones` — "Ejecuciones documentadas" | Three phase cards in a fixed order: initial exploratory M1 IS, selected/revalidated IS, and final OOS. The exploratory stage shows an absence message when that evidence is unavailable; otherwise its own card can expand retained metrics. Selected IS/OOS have links to their full views |
| `#como-opera` — "Cómo opera" | The strategy's entry, exit and risk rules from the persisted design, plus the selected configuration and its origin |
| `#recorrido` — "Del hallazgo a la prueba final" | Stage panels for the recorded evaluation journey, including optimization, sensitivity, classic walk-forward and Monte Carlo |
| `#evidencia` — "Evidencia y límites de lectura" | Identity and traceability, the recorded summary, the raw technical evidence, and the read limitations |

Note the deliberate asymmetry: the **phase selector** above `#runview` chooses between
the two decisive runs and their combined view, and it changes only what `#runview`
contains, while the **three cards** in `#ejecuciones` are a separate block that presents
all three roles in a fixed order. The initial exploratory run has its own card when available; it never occupies a
selected-IS column and it is not part of the combined IS + OOS view.

Optimization presents retained measured points as a plateau surface, per-axis
profiles and a decision dossier, distinguishing measured from unmeasured
combinations. Sensitivity presents a KPI header, stability matrix and grouped
Original/Median reference table. Classic walk-forward adds fold rows,
consistency and cumulative evidence; Monte Carlo reference views show retained
percentile bands. These displays do not introduce a gate or reconstruct missing
measurements. The separately generated Monte Carlo report remains aggregate-only.

**Step 3 — finding initial versus selected IS without substituting one for the other.**
Use the documented cards for the initial M1 headline and run reference, then use the
phase selector's **IS revalidado** button for selected-IS metrics. The selector's OOS
button likewise places final-OOS metrics beneath the OOS curve. Each selected view states
its units, source, basis and availability; technical hashes and context stay in its
collapsible evidence disclosures. If a selected or final snapshot is absent, unsupported,
or role-mismatched, that absence is shown in the selected view: the read path does not
fill it from the initial run, from the latest available measurement, or from a sibling execution.

**Documented historical reports are additive only.** A report-data artifact selected by
candidate, stage, identity and exact window may provide its own realized curve, the
nineteen summary fields, and explicitly recorded groups. Its units and populations come
from the existing metric-definition registries; ratios, counts, durations, account
currency, percentages, and typed boolean conclusions are never inferred from names.
The summary contract uses `field` and `population`, and timestamps retain the report's
recorded clock without relabelling it UTC. A historical IS artifact is rendered once
under its own curve; a historical OOS artifact without an execution key is a separate,
clearly labelled run inside the OOS view and never replaces, borrows from, or combines
with the authenticated/current OOS run. Artifact identity hashes identify bytes only;
they are not execution receipts. A legacy archive with no extension can still show
independently readable documented scalars; an invalid or wrong-role extension is not
rescued by that fallback. Missing optional values, including null costs, remain
unavailable rather than becoming zero or an invented equity/drawdown measurement.
A nonempty costs object with only unsupported keys or invalid known fields also
reports costs unavailable; measured zero in a supported field remains available.
The projection distinguishes a missing field from a present invalid value; when the
report documents a cost adjustment, it preserves the declared model's units and
keeps the original reported figures separate from hypothetical slippage-adjusted
figures. Commission and spread declarations are disclosure, not a second charge.

New backtest pages publish a separate versioned `<stem>.identity.json` after the
complete HTML. It records the producer's known identity, the relative archive path,
byte length and SHA-256 of the actual page. Optional role/run/attempt identifiers
remain absent unless explicitly supplied and scoped. This unkeyed local binding
establishes byte consistency, **not** execution authentication or tamper resistance
against an actor who can replace both files. The historical reader still accepts
valid legacy pages without a sidecar under the existing strict identity check.
Only a byte-verified binding to a different identity can exclude an unreadable
sibling; missing, stale or contradictory metadata cannot justify exclusion.
A matching binding never bypasses embedded identity, window, metric or curve
validation, and duplicate matches still refuse admission. Reading never backfills
metadata. Paths with detected links/reparse points are refused, but filesystem
resolution alone cannot prevent concurrent Windows reparse-point replacement.

### 7.4 The React dossier

The candidate detail page in the React shell carries the same three roles in the same
order as a "Contexto y extensión retenida por rol" block, with per-role headings, the
retained identity and authentication, the execution context, the performance summary,
the metric groups as tables, and the provenance notes. The block is additive: a backend
without the read model renders the dossier exactly as before rather than inventing a
role table, and a dossier where none of the three roles resolved says so instead of
showing one value.

Labels differ slightly between the two surfaces and both are correct: the React block
uses "IS inicial M1", "IS revalidado", "OOS final"; the standalone page's card headings
name the phase and its model, for example "IS exploratorio M1", "IS revalidado M4",
"OOS final M4". The heading is a phase name; the measured model is the context fact.

Its Monte Carlo stage describes the rule the campaign's own pin evidences. A declared risk
policy lists its limits (`Enforced: simulated dd_p<percentile> ≤ declared drawdown budget`,
`Enforced: simulated P10 net profit ≥ declared minimum`, and the ruin frequency limit when
enabled, in % of initial capital or of simulations). Only a genuine legacy pin keeps
"Enforced: observed maximum drawdown ≤ simulated dd_p90". No pin, an unreadable policy, or
the legacy-endpoint fallback shows no enforced Monte Carlo threshold; the stored dd_p90
stays visible as a metric.

---

## 8. The descriptive selected-IS versus final-OOS comparison

This view answers one question: **given two separate runs, is a signed difference
displayable for this metric, and if so in which unit?** It is descriptive. It ranks
nothing, scores no improvement, colours no positive difference as an improvement, and
introduces no threshold.

The convention is `OOS final − IS seleccionado`.

### 8.1 The per-metric comparability registry

Only a small, versioned set of metrics is authorised to produce a difference. Every
other identifier is refused with `metric_identifier_not_registered`, and both original
values stay visible.

| Metric | Kind | Difference unit | Cumulative? | Required context |
| --- | --- | --- | --- | --- |
| `profit_factor` | ratio | ratio units | No | model, parameters, timeframe, risk sizing |
| `win_rate_percent` | percent rate | percentage points | No | model, parameters, timeframe |
| `net_win_rate_percent` | percent rate | percentage points | No | model, parameters, timeframe |
| `net_profit` | money | — refused — | Yes | model, parameters, timeframe, currency |
| `completed_trade_count` | count | — refused — | Yes | none |
| `orphan_count` | count | — refused — | Yes | none |

A rate differences in **percentage points**; a ratio differences in **ratio units**.
A **relative** percentage change is deliberately not produced: it needs a meaningful
positive baseline, and a zero or negative baseline would turn the omission into a
misleading "improvement".

### 8.2 Why a cumulative difference is refused

`net_profit`, `completed_trade_count` and `orphan_count` accumulate over the
observation window, and the evidence does not prove a **matched observation basis** for
them. Their difference is therefore refused with
`observation_basis_not_proven`, and both original values remain on the page.

Equal persisted days, equal window bounds or equal clocks do **not** establish that
basis, and the view performs no horizon, exposure or duration arithmetic to
"establish" one. The honest replacement is what the page shows instead: each run's own
declared window, observed endpoints, clock and persisted exposure denominator, side by
side, neither subtracted nor normalised.

### 8.3 The refusal order

The first failing requirement in this order is reported: retained version, metric
absence, identity, value, sample population (its basis *and* the measured size that
basis requires), required context, declared provenance, and finally the cumulative
observation-basis refusal. Each side is validated **independently against the
registered definition** — an identifier, unit, source, basis, curve/count/window basis
and formula version that are not the registered ones are refused. A correct left side
never excuses a mutated right side, and two sides agreeing on an invented token are
still refused.

Required context must be **typed, available and traceable**: the value carries the type
the contract types for it (an evidenced MT5 integer 0..4 for the model, a non-blank
string otherwise) and names its own locator. Unknown is never matched against unknown,
and values are never compared as text. Parameters are compared **structurally** from
their parsed JSON, so key order and nesting are not differences, while malformed text,
a non-object root or a non-finite number anywhere in the tree are refusals.

Declared provenance identities (dataset, code, profile) have three per-side states and
only one is silent: genuinely absent, defective (declared available but malformed,
a sentinel, or naming no locator — refused **by name** rather than erased), and
declared and traceable. One side declaring an identity whose counterpart is genuinely
absent is refused, because a one-sided declaration cannot show that both runs share
that context. Two declared values that are equal are only equal; equality is never
presented as authentication.

Sample **sizes** and window **bounds** may legitimately differ: nothing requires an
equal N or an equal window, only that the compared quantity means the same thing.
Sizes are never pooled. Where the contract fixes a metric's population, that population
must also carry its measured size, and a null, absent, non-integer or negative size
means the population is not evidenced and no difference is produced.

### 8.4 Session window overlap

Overlap is reported only from validated chronological bounds read on one supported
clock basis, and the outcome **names the window each side used** — `configured` (the
declared campaign window) or `measured` (the summary's own declared window) — with that
side's own dates and clock. The two sides' origins are never required to match, and a
measured window is never silently presented as a configured one.

A window counts only when its own declared clock states a supported UTC contract. A
broker-naive clock does not qualify, so two runs whose only declared windows are
broker-naive report the overlap as **undetermined** with its reason. Bound strings are
never compared as text: the accepted grammar is deliberately smaller than ISO-8601, an
impossible calendar component is refused rather than normalised forward, and an offset
outside the view's own conservative support is refused as unsupported rather than read
as if it were ordinary. Overlap is reported as a fact and is never converted into an
economic metric.

### 8.5 Curves, capital and the result nobody computes

- Each run keeps **its own** capital evidence and its own window. When
  `backtest_openings` has no row, `capital.initial` is the **derived balance of the
  first retained deal**, not a verified opening deposit; a historical archive may
  likewise supply only `first_recorded_curve_sample`. The UI names either level
  “Primer balance conservado (derivado)” without changing its numeric value or
  inventing an earlier level. The dashed baseline's caption likewise says
  “primer balance conservado (derivado)” for such a run, including its compact
  preview; when two curves mix proven and derived references it names both.
  The comparison shows each reference, and when references differ the chart places the curves in **separate panels with their
  own monetary scale** rather than overlaying them on one axis.
- An IS endpoint is never connected to an OOS start: that would be fictitious
  continuous equity. When both curves are drawn on one calendar they are visually
  separate lines, and the marker at the OOS start identifies a date, not a capital
  transfer.
- **No pooled or aggregate result is computed.** Drawdowns are not summed, profit
  factors and hit rates are not averaged, samples are not pooled, and no global IS+OOS
  profitability, Sharpe or drawdown figure exists anywhere in this view. The read model
  states this explicitly (`global_metrics_available: false`, kind
  `independent_runs`) and the reason: independent executions retain separate capital
  and drawdown.
- **Missing curves are missing.** A run without linked balance samples shows its
  metrics and says no curve was retained; no curve is estimated.
- Two separate runs do **not** establish statistical independence, and the page says
  so.

### 8.6 The 19-field summary rows in the comparison

The summary's fifteen numeric fields appear as rows beside the enriched metrics, and
every one of them is **refused** with
`summary_field_declares_no_source_or_formula_version`. The reason is precise: a summary
row declares a value, a unit, a basis and a population, but no source and no formula
version, so the identifier alone does not prove the same population or derivation as
the same-named enriched metric. Joining them would invent a rich twin for a field the
registry does not register — including the summary drawdown pair. Both originals stay
visible. The four timestamp rows are refused as `summary_timestamp_is_not_a_delta`:
a timestamp is not subtracted.

### 8.7 What this comparison is not

| Not this | Why |
| --- | --- |
| A statistical test or significance claim | It reports descriptives. Significance of a single hit rate is the sampling-error panel's job, on net paired slices |
| A deterioration or edge-loss classifier | No such classifier exists. A positive difference in a risk metric is not an improvement, and the page paints no direction |
| A predicted range | Nothing here is a prediction interval or a forecast |
| A trading or approval decision | Approval authority is unchanged and lies with the existing gates and evidence chain |
| A fourth backtest or a combined account | It is a read-only view of two results already persisted |

A predicted range, a control band, a new edge-loss statistical engine and new
suspension or approval thresholds are not implemented and require the
prerequisites plus explicit future approval described in the deferred-work register.

---

## 9. Limits: legacy, missing, zero, partial and ambiguous

### 9.1 Zero, missing and undefined are three different things

| Case | Behaviour |
| --- | --- |
| A measured zero | `available`, displayed as `0` |
| No evidence at all | `unavailable` with the reason naming which evidence was missing |
| Evidence present but untrustworthy | `inconclusive` with the reason |
| A question that does not apply | `not_applicable` with the reason |
| A malformed or non-finite value | Refused: the metric degrades with its reason, or a typed refusal is raised. It is never converted into a plausible number |
| A ratio with a degenerate denominator | An explicit absence, never infinity and never a substituted zero |
| Gains only, or losses only | The measured side is preserved; the absent side's mean and any ratio that depends on it stay explicitly absent |

The reason strings are machine-readable and stable, so a reader can branch on them
without parsing prose.

### 9.2 Legacy evidence

| Situation | How it is reported |
| --- | --- |
| A run persisted before the extension existed | No extension; the 8 legacy scalars and the report page remain readable, and the extension states its absence |
| A run whose candidate stage binding is absent | No extension, with the binding named as the missing fact |
| An extension written before the summary section existed | The summary is absent with its own reason, and is **not** recomputed on read |
| A historical selected-IS result whose attempt binding cannot be verified | A documented historical fallback: the report is linked by identity, and the page states that it is not an M4 revalidation and not an authenticated receipt |
| A run retained by a newer schema or calculation version | Reported unsupported rather than read as the newest, and never partially read through the fields it happens to share |
| An `audit_readonly`/System-B audit context | Separate module, separate document. This manual does not describe it |

Historical immutable evidence rows are never rewritten or repinned; separate derived
trade-metrics rows may be backfilled as described in section 5.7. An incomplete or
corrupted historical context is never retrospectively authenticated.
Rerunning an old campaign to populate missing fields is explicitly not authorised.

### 9.3 No trades, partial exits, still-open positions and ambiguity

| Case | Completed count | How the rest behaves |
| --- | --- | --- |
| Complete evidence proves no completed operations | `0` (a measurement) | Incomplete positions are reported separately when present; conditional averages and ratios that need a sample stay absent; deposit and provenance are retained |
| Partial exits that together close the position | `1` per operation | The intermediate slices remain visible as paired slices with their own count and statistics; they are not separate operations |
| A position still open at the end of observation | Excluded from the completed count | Counted as `incomplete_trade_count` with the quality flag `open_at_observation_end`, and never silently dropped |
| Ambiguous or unsupported attribution (concurrent openings, scale-ins, reversals, close-by) | Refused — not `0` | The evidenced native counts are preserved separately, and the degraded trade-level statistics remain visible with the reason |
| A deal the pairer refused | Not forced into a lifecycle | `ambiguous_deal_count` reports it, pairing is not "ok", and the metrics measured over the pairer's attribution are reported inconclusive |

Statistical denominators are never silently rebased onto the completed-operation count.
Win rates, averages, durations and costs keep the population they were measured over
and say which it is.

### 9.4 Balance curves versus native equity scalars

The report's running level is **realized balance**, seeded by the opening deposit row.
That is the only running level a tester report's deal rows carry. Native equity
drawdown labels are **scalars** describing an event, and they do not constitute an
equity series. Therefore:

- No curve on these surfaces is floating equity, and none claims to be.
- The Monte Carlo fan chart is a separate persisted artifact for a separately
  identified stage, and its paths are balance by closed trade, not intratrade equity.
  The generated Monte Carlo **report page** remains aggregate-only: it shows percentile
  ladders, and it does not interpolate a cone from them.
- The final-results journey's Monte Carlo entry also shows the summaries already stored in
  its result: losing streaks in trades (P50, P90 and the worst observed simulation, not a
  guaranteed maximum), the expectancy interval as money per trade (P2.5, P50, P97.5), and the
  simulated ruin frequency as a share of simulations. The ruin note states what the
  campaign's frozen policy did with that frequency: an applied limit (with its critical loss
  and maximum frequency) when the declared policy enabled ruin, a descriptive figure when a
  declared policy has no ruin limit or the legacy criterion decided, and "unknown" when no
  valid policy record exists. Only a structurally complete version-1 declaration counts
  (numeric limits, a boolean ruin flag, and both ruin limits when enabled): a partial,
  mistyped or unknown-status record is shown as unreadable, never as a policy that decided. Its amounts use the account currency the result retained with
  its cost record (`instrument.account_currency`, read like the backend's evidenced
  currency), or a displayed run that is the Monte Carlo baseline backtest itself (same
  `backtest_id`); two disagreeing records, or none, leave "divisa no documentada". Older
  results without a field show "No disponible", and a recorded zero stays zero.
- Capital wording follows provenance, never the stored values: only a declared risk
  policy guarantees the evidenced opening deposit (`robustness/input.py` refuses anything
  else), so only then is it "capital inicial registrado". A legacy result (no declared
  policy) may have used the configured reference amount, so the Monte Carlo page, the index
  and final-results call it "capital de referencia" and head its percentage columns
  "% capital de referencia"; final-results also marks a missing or malformed policy record
  as unverifiable. The stored `distribution.capital` and every percentage are unchanged.
- The native drawdown pair is displayed as the pair the report published: for the
  "maximal" family the money amount is the headline and its percentage accompanies it;
  for the "relative" family the percentage is the headline and its money amount
  accompanies it. The associated percentage is not necessarily the maximum relative
  percentage drawdown, which is the separate relative event.

### 9.5 Reproducibility and verification limits

- Retained raw report bytes carry a digest and byte length; the extension's content
  digest excludes its creation timestamp, so identical replay is recognized.
- A rerun is a new measurement, not a reconstruction of market conditions or a
  repair of stored evidence.
- Visual and accessibility acceptance remains unestablished.

---

## 10. Safety, gates and what this evidence can never prove

The measurement surfaces this document describes did not change any decision
authority, and they do not add one.

- **No trade or order-mutation capability exists** for a `research` or
  `audit_readonly` terminal, in this phase or any later phase of the current roadmap.
  It is enforced structurally — the capability cannot even be represented — not by a
  runtime flag.
- **Reading changes nothing.** The snapshot read path is `SELECT`-only. It performs no
  migration, ingestion, backfill, recalculation, regeneration, artifact publication,
  checkpoint or journal-mode change, and launches no tester or process. Discovered
  declared sources are opened strictly read-only.
- **Gates and verdicts are unchanged.** Nothing in this module computes an approval, a
  rejection, a threshold or a verdict. It reports measurements; the existing gates
  decide, and the existing candidate states and transition rules are untouched.
- **The out-of-sample look is still spent once.** A snapshot failure never relaunches
  MT5, never consumes the out-of-sample look, changes no verdict and never reopens
  completed research to repair a snapshot.

What the evidence cannot establish, and should never be asked to:

- That a strategy will be profitable. Nothing here is a profitability or consistency
  guarantee, and a clean metric table is not a promise.
- That a result will persist out of sample or in demo. An approval authorises
  controlled incubation, nothing more.
- That a single-run statistic is significant. The sampling-error panel exists precisely
  to say when an edge is indistinguishable from zero at the measured sample size.
- That the sample is independent. Overlapping positions and clustered entries mean
  fewer effective observations than trades, and two separate runs do not establish
  independence.
- That a decision metric is available for every run. Legacy, missing, partial and
  ambiguous evidence are all reported as such, and none of them is a zero.

### Deferred multi-metric demo/live monitoring

Future multi-metric demo/live compatibility monitoring — predictive or control bands, a
new edge-loss statistical engine, new suspension or approval thresholds — is **not
implemented** and is not authorised by this document. It may be designed only after
the sensitivity and robustness result improvements are complete **and** the user
explicitly approves that future scope. Finishing the prerequisites would not
automatically authorise it, and there is deliberately no count-only classifier.
Regular mark-to-market equity telemetry, daily-return analytics and live slippage
instrumentation remain deferred. The realized monthly Sharpe and evidenced planned-risk
expectancy in section 5.7 are narrower, separate calculations.

---

## 11. Separate modules: sensitivity, robustness and Monte Carlo

These are distinct modules with their own documentation and their own implementation.
This manual links to them and describes their relationship to backtest evidence.

[Delivery-status history](archive/backtesting-section-11-history.md) is archived separately.

| Module | Relationship to this manual | Where it is documented today |
| --- | --- | --- |
| Sensitivity | A robustness screen over parameter perturbations, run on Model1. Its result is selection evidence, never approval evidence. The final-results page shows its section inside `#recorrido` | [GUIA_DE_USO.md § 11](GUIA_DE_USO.md#11-comprender-las-pruebas); [ROADMAP.md Phase 5](archive/roadmap-history.md#phase-5--robustness-engines---complete) |
| Walk-forward (classic and true) | Classic walk-forward splits the training window into folds on Model1; the true walk-forward re-optimises per window under the decisive profile. Distinct from the reserved out-of-sample look | [GUIA_DE_USO.md § 11](GUIA_DE_USO.md#11-comprender-las-pruebas) and [§ 12](GUIA_DE_USO.md#12-interpretar-el-resultado); [ROADMAP.md Phase 5](archive/roadmap-history.md#phase-5--robustness-engines---complete) |
| Monte Carlo | Resamples **already persisted deals**; it runs no backtest. Its percentile ladders are a separate result family, and its persisted visualization artifact is what the React dossier's fan chart reads | [GUIA_DE_USO.md § 11](GUIA_DE_USO.md#11-comprender-las-pruebas); [ARCHITECTURE.md](ARCHITECTURE.md#persisted-monte-carlo-visualization-evidence), "Persisted Monte Carlo visualization evidence"; [ROADMAP.md](archive/roadmap-history.md#migration-030--persisted-monte-carlo-fan-chart-evidence-), migration 030 |

The sensitivity methodology, its population accounting and its limits are documented in
[SENSITIVITY-ANALYSIS.md](SENSITIVITY-ANALYSIS.md). Open sensitivity and robustness
expansions are tracked in [DEFERRED_WORK.md](DEFERRED_WORK.md).

The boundaries between the modules and this one, worth keeping straight:

- Robustness stages have **their own report pages** and write no metric sidecar, so
  their rows show dashes in the index's metric columns. A dash there is the honest
  reading: the report exists and it is not the kind of report those columns describe.
- The optimization grid is the only producer of the aggregate grid page, and its
  sidecar carries the **selected point's** headline metrics — that point is a real
  measured backtest and it is what advances to the next stage.
- Uniform rich snapshots for every optimization grid point are **not** available.
  Only the selected/revalidated execution receives the professional run roles described here.

### 11.1 Declared Monte Carlo risk policy (partial slice)

A campaign's pinned `MonteCarloConfig` may carry an optional, versioned
`risk_policy`. When present, it is the Monte Carlo criterion; when absent, the
legacy `real_max_drawdown <= dd_p90` criterion and every serialized byte stay
unchanged.

| Policy value (all required, no defaults) | Meaning |
| --- | --- |
| `version` | Must be `1`; any other version is refused while loading |
| `max_drawdown_pct` | Budget in (0, 100] % of the evidenced starting capital; PASS needs the simulated drawdown at the declared level `<=` the budget |
| `drawdown_percentile` | One of the persisted levels 50, 80, 90 or 95 |
| `min_profit_p10_pct` | Minimum simulated P10 net profit, > -100 % of the same capital, over the whole evaluated period; PASS needs P10 `>=` it |
| `ruin_enabled` | `true` enforces ruin; `false` requires both ruin values to be null |
| `ruin_critical_loss_pct`, `ruin_max_frequency_pct` | Critical loss (40 means a 60 % remaining-balance floor, which `ruin_threshold_pct` must equal) and the maximum share of simulations reaching it (5 means 0.05) |

- The policy reads only simulated tails, so with the same draws more adverse cost
  cannot turn a failure into a pass. A legacy `risk_of_ruin_ceiling` together with a
  policy is refused rather than ignored.
- Capital is evidenced, never inferred. A leading deposit row in the deals is used when
  present; otherwise, under a policy, the same backtest's recorded opening balance
  (`backtest_openings`, where ingestion stores the native report's deposit row) is
  used by the measurement, the persisted-evidence reload and the gate. With neither,
  the stage stops (`UnevidencedCapitalError`) instead of using the `starting_balance`
  fallback. Without a policy the legacy extraction is unchanged.
- The persisted reason is `montecarlo:policy-v1:passed` or
  `montecarlo:policy-v1:rejected:<checks>`, and a caller-supplied criterion is refused.
  Stored results and historical verdicts are never recomputed.
- Configuration and presentation: the pipeline profile and `--config`
  loaders, the strict optional `monte_carlo.risk_policy` of the HTTP/MCP campaign
  request, the pinned canonical config, the gate and driver, and the generated Monte
  Carlo page. That page shows the policy rows with their own labels and replaces the
  P90 note with the policy note; a page without a policy is byte-identical. A mission
  bundle without a policy keeps its frozen digest, because only an absent
  `risk_policy` is omitted.
- The read-only `python -m rtb.reporting robustness --stage monte-carlo` recall rebuilds
  the pinned config through `MonteCarloConfig` and requires it to re-canonicalize to the
  stored pin, so a policy campaign's page shows the same policy rows and verdict the gate
  recorded. A malformed, explicitly null or unknown-version pinned policy is refused
  (exit 4) rather than read as legacy; a pin without a policy recalls exactly as before.
- New work requires a declared policy. Production campaign creation
  (HTTP, MCP, mission admission) refuses a missing policy before any write, the mission
  preview reports it as a conflict for never-authorized digests (an already-authorized
  bundle still replays), and professional capture refuses before profile preparation.
  Drive admission and the driver refuse a campaign whose pin declares no valid policy
  and that never started, before any job, pin or dispatch. "Started" is persisted
  evidence only: a candidate transition out of `GENERATED` or later, any drive or
  staged job (queued included), or a mission authorization binding. A saved pin,
  a candidate row or a date is never evidence. A malformed pinned policy is refused,
  never downgraded. Old records and their pins are left unchanged.
- The guided creation form offers the policy. Every risk value starts empty, the
  drawdown level is a choice among the persisted levels and the ruin limit is an
  unanswered/yes/no choice; "no" sends both ruin values as explicit nulls. The format
  version is fixed metadata from the backend, never typed. The advanced raw JSON editor
  still accepts a hand-written policy; any guided edit replaces it, as the page states.
- Native cost facts: profile capture records the symbol's `trade_calc_mode`,
  `currency_profit`, `currency_margin`, `swap_mode` and `swap_rollover3days`
  (a weekday, not an hour) as
  observed terminal evidence when the SDK exposes a supported value; absent ones stay
  missing and old profiles keep their identity. They are current observations, not
  historical conversions or cost ranges. Decisive receipts accept exactly these facts,
  validated by the same rule, and refuse any malformed one. Optional `currency_margin`
  comes only from native symbol information, never a declaration, correction or account/
  profit-currency fallback. Missing or empty native values stay omitted; malformed values
  refuse capture. This supplies current margin-currency context for monetary swap modes,
  not historical swap-currency evidence or an automatic currency conversion. Its absence
  does not add a new gate or change old profiles, receipts or results.
- Declared cost stress: an optional
  versioned `monte_carlo.cost_stress` declares the account currency, additional spread
  points per trade (min–max), an additional account-currency swap charge per lot and
  charge-night (min–max), `clock_basis` `broker_server`, an `HH:MM` rollover cutoff,
  seven Monday..Sunday multipliers for the weekday the cutoff falls on (0 = no charge),
  inclusive validity dates, source and observation time. No value has a default; zero
  is a declared value, never a missing one.
  - Deal times are naive broker-server time (the report's own Time column, stored
    as-is), so the cutoff is compared in that domain; every entry, exit and counted
    cutoff is checked against the bound profile's BrokerClock and a nonexistent or
    ambiguous local time is refused. A charge-night is a real crossing
    (`entry < cutoff <= exit`), not a date difference.
  - Spread cash is `points x point x contract size x volume`, only for calc modes
    0/2/3/4/5 with profit currency equal to the account currency. The recorded swap
    stays inside the original net result and is never stressed or credited.
  - Historical currency conversion: when the profit
    currency differs from the account currency, the extra spread cash can be converted
    by `rtb.robustness.conversion` with the quote in effect at each trade's close: the
    latest quote at or before the close, at most 60 seconds old (one limit for every
    asset and leg; a freshness limit, not proof that every tick was seen). Exception: a
    quote-pause close with no valid quote in that window may use the latest prior valid
    quote up to 96 hours old only if a valid tick exists in `(close, close + 60 s]`.
    That later tick proves the quote stream resumed and is never used as the price; the
    prior quote is the price in effect across a market closure (weekend, session break)
    or a quiet-market pause, which the rule does not tell apart. A tick-history hole that
    still covers `close + 60 s` is refused; a close inside the last 60 s of such a hole is
    indistinguishable from a pause and is filled with the hole-start price (listed, real
    age retained). Model1 closes carry synthetic intra-minute times, which is why a close
    can fall just before the first real tick of a session. Evidence version 2 explicitly
    lists such closes per leg (field `session_gap_closes`); version 1 retains the strict
    60-second rule.
    The real selected quote time remains in the per-trade conversion record. Never a later,
    nearest, daily-extreme or current quote, and nothing carried across time outside the
    evidence window. A cost owed in profit currency P is paid by buying P: `ask` for a
    P/A instrument, `1 / bid` for an A/P instrument, both legs multiplied for a one-pivot
    cross. Routes come from observed base/profit-currency metadata (one leg before two,
    the profile's own instrument and suffix first, then the alphabetically first pivot),
    never from symbol spelling or an asset table. The evidence is digest-identified and
    bound to the captured profile, its currencies, symbol and UTC window. Only the extra
    spread is converted: net P&L and the declared account-currency swap are not. A
    converted result retains model `additional_adverse_cost_v2` with the evidence digest,
    policy, route and per-trade selected quotes; the operator declaration stays version
    1 and same-currency bytes are unchanged. The evidence is stored and authenticated as described below.
  - Stored conversion evidence: closes exist only after
    each evaluated run, so evidence is one immutable batch per evaluated Monte Carlo
    input, never a campaign-wide quote set frozen in advance nor a raw tick window.
    `cost_conversion_evidence` keeps the conversion document (its sha256 checked by SQL),
    the bound profile and currencies, provenance and a program evidence-authority
    signature; `cost_conversion_evidence_bindings` attaches one batch to the candidate
    and the backtest whose deals Monte Carlo resamples. `rtb.storage.cost_conversion`
    records both together: it derives the closes from those native deals and the
    profile's broker clock, requires native ownership (`candidate_backtests`) and the
    campaign's bound profile, and accepts only a compact batch, one that answers every
    close and holds no quote that no close selects. Both rows are write-once and signed
    over durable identities, never local row numbers: the evidence attestation covers
    the evidence digest, profile sha256 and provenance; the input binding covers the
    profile sha256, public campaign and candidate ids, backtest run hash, closes digest
    and evidence digest, so a binding copied into another database does not
    authenticate a different input there. Re-recording returns the original, and a
    bound input is never rebound. Loading repeats every check. The digest proves
    integrity and the signatures that this program recorded the rows; neither proves
    genuine broker data, which only the later capture may sign. The two inserts are one
    savepoint unit: on the autocommit connection with no outer transaction it commits
    on success, while inside `db.transaction(conn)` or an explicit `BEGIN` the caller's
    rollback undoes both rows. Monte Carlo use is described below.
  - Monte Carlo use of the evidence: the driver measurement, the driver
    reload and the gate re-derive all obtain their cost inputs from
    `rtb.robustness.input.cost_inputs_for_evaluation`, with the candidate and its
    `sensitivity_stage(0)` baseline (the candidate must belong to the campaign and the
    backtest must be that baseline). No declared stress and a profit currency equal to
    the account currency keep the prior path and bytes and read no conversion evidence
    or authority. An unequal currency loads the authenticated evidence bound to that
    exact input; without it the stage stops INCONCLUSIVE at `SENSITIVITY_PASSED` with no
    Monte Carlo row or OOS work, a resumable preparation pause rather than a strategy
    verdict.
  - Route capability at preparation: when a captured profile's observed
    profit currency differs from its account currency, the existing owned profile child
    (same exclusivity, deadline and terminal identity checks) also reads the broker's
    symbol catalog and stores one optional observed fact, `currency_conversion_route`:
    the conversion route (one or two instruments with their base/profit currency and calc mode),
    resolved by the same metadata-only resolver that evidence uses. It is never declared
    or operator-corrected, is validated as exactly the resolver's route between the
    profile's own currencies, and is omitted when the currencies match or no route
    exists, so older and same-currency profiles keep their canonical JSON and hashes. An
    unavailable catalog or a mistyped entry blocks the capture; unsupported values are
    left out, never guessed. The fact is route metadata only, not proof of historical
    ticks or close-time coverage.
  - Automatic exact-close capture: immediately before Monte Carlo, a
    declared stress on an unequal-currency profile whose evaluated input has no bound
    evidence captures it, once per measurement, with no manual step and no per-asset
    setting. `rtb.storage.cost_conversion.conversion_capture_target` derives the exact
    UTC closes with the same rule recording uses and returns the profile's observed
    route and terminal identity. One isolated worker
    (`rtb.tester.conversion_quote_probe`, supervised by
    `rtb.tester.process.read_owned_conversion_quotes` under the operator-job deadline)
    runs one owned terminal session through the shared owned market-data choke point,
    which refuses a terminal another process already runs and never touches it. Inside
    it the worker freshly observes the account currency, company, server and terminal
    build (never the login) and rechecks each route instrument's native metadata;
    any difference is an invariant refusal. MetaTrader 5 reads `copy_ticks_range` bounds
    and stamps tick `time_msc` in broker-server wall time, so the request carries the bound
    profile's clock (`server_clock`, the `BrokerClock.reference()`), every requested bound
    is converted to server wall time and every returned tick back to true UTC before any
    selection. One shift serves a window only when both bounds share their offset and
    each bound's server wall time names exactly that instant; otherwise each tick is
    converted on its own. A window straddling or lying inside a DST fall-back's repeated
    hour, and any ambiguous or nonexistent server tick time, refuses (`quote_missing`),
    never guessed. For each leg and close it reads only the
    inclusive window `[close - 60 s, close]` (overlapping windows once) and keeps the
    latest valid bid/ask at or before the close. If missing, it checks for resumption
    in `(close, close + 60 s]` and selects the latest prior valid quote within 96 hours
    (the quote-pause rule above); the later tick is proof only, never the price, and a
    close that does not qualify keeps exactly the strict refusal code. Only those quotes, deduplicated,
    become one batch recorded by the storage path with the
    observed identity and capture time as provenance; an identical document already
    recorded for that profile (equal closes and quotes) is bound with the provenance it
    was first recorded with. A worker reporting another identity or route metadata than
    requested is an invariant refusal, not missing data. When the profile carries a route,
    stored evidence must resolve to exactly that route; profiles without the field keep
    the existing evidence rule. An unavailable terminal or provider, a timeout or a missing or stale
    quote stops the stage INCONCLUSIVE with nothing recorded, no Monte Carlo row and no
    OOS work; a later authorized drive captures again. Existing bound evidence is
    reused, never recaptured or replaced, and a forged binding fails closed. No stress
    or the same currency reads, launches and records nothing new. In the driver this
    measurement is the pre-OOS Monte Carlo inside the `OPTIMIZED` step (a
    `SENSITIVITY_PASSED` entry only replays a stored result).
  - Admission: campaign creation, mission preview, doctor capture and
    drive admission accept an unequal-currency profile only when it is a schema-v2
    capture whose `currency_conversion_route` field is observed by its own terminal and
    verified. A profile without the route keeps the prior refusal unchanged. The route
    is metadata; the captured exact-close quotes are the price evidence.
  - Reporting: the Monte Carlo page's cost panel, the report index and
    the final-results journey add one compact, labelled conversion summary to a converted
    (`additional_adverse_cost_v2`) record: profit and account currencies, each route leg
    with its base/profit currency and the price it pays (`ask` or `1/bid`), the recorded
    quote policy, the evidence sha256 and the converted-trade count, plus Spanish labels
    for the three conversion limitations. Everything is read from the retained record
    (no symbol table, no recomputed rate); the per-trade quotes stay in the embedded
    payload and the sidecar but are not listed, and any other stored field still appears
    as unlabelled. A record without conversion renders as before. A missing-evidence
    refusal writes no Monte Carlo row, so it appears only as the INCONCLUSIVE outcome's
    failure text, never on a report page.
  - A missing profile, fact, unsupported mode, currency mismatch or trade outside the
    validity dates is a coverage refusal (`CostCoverageError`), not a strategy FAIL.
  - Costs are drawn per trade in the `cost` step, which must precede reorder and
    bootstrap, from a separate seeded stream; dropped trades carry no cost. Exposure
    enters the input hash; the stored result keeps declaration, instrument facts,
    coverage and limitations, shown on the backend page and in recall without
    recomputation. It is a bounded approximation, not a historical reconstruction.
- Mandatory cost preparation: new
  campaign creation (HTTP and MCP), a never-authorized mission preview, doctor
  capture, drive admission and the driver's first pin refuse, before any write, a
  config without both `risk_policy` and `cost_stress`. With a selected or bound
  profile, a SELECT-only check then requires its supported facts, the declared
  account currency, and validity dates covering the Monte Carlo window: the UTC dates
  from train start to `min(train end, OOS start - 1 day)`, mapped to broker-server
  dates with the profile's BrokerClock offset (never relabelled). Doctor checks the
  declaration before capture and the prepared profile before any campaign write, so
  profile-only preparation stays usable. A refusal pauses preparation and never
  rejects a candidate. Started or authorized campaigns and authorized mission replay
  keep their behavior; a never-started pin lacking either declaration is refused with
  its rows unchanged. A declaration that is present is always validated first, so a
  malformed `risk_policy` is refused even when `cost_stress` is absent and the campaign
  already started; only an omitted key reads as legacy.
  Trade exits are still checked when exposure is bound.
- Monte Carlo metric distribution:
  every new result keeps `distribution` (version 1), computed once from the same
  simulation matrix, keep mask, equity, drawdown and streak arrays; no new random
  draw, MT5 run, gate or scalar change. Per simulation, before any quantile: net
  profit (money and 100 x net / initial capital), max balance drawdown (money and
  100 x DD / initial capital, not the peak-relative percentage), profit factor
  (positive / |negative| kept results), win % (kept wins / kept trades; a kept
  breakeven counts, a dropped trade does not), return / DD, kept-trade losing streak
  and expectancy, and stagnation as the longest run of trade slots without a strictly
  new balance high (dropped slots are flat steps; the unit is trade slots, never days).
  Levels 50, 60, 70, 80, 90, 92, 95, 97, 98 and 99 read the lower tail for favorable
  metrics and the upper tail for adverse ones, plus "worst observed" (the sampled
  extreme, not a guarantee). Columns are marginal, not one joint scenario. A zero
  denominator or a row with no kept trade is counted with its reason, never stored as
  NaN, infinity or zero, and quantiles are conditional on the defined samples. The
  "original" row applies the same definitions to the bound, unshuffled, pre-stress
  sequence. `rtb.reports_root.validate_monte_carlo_distribution` is the single
  contract; an absent key keeps old results byte-identical and reads "not recorded",
  a malformed one -- including an explicitly stored `null` -- is refused (recall) or
  shown as malformed (reports). It appears on
  the Monte Carlo page, in the report index under the Monte Carlo run (from a
  separate `.monte-carlo.json` sidecar that never feeds the backtest scalar columns,
  identical in the embedded snapshot and `GET /reports`), and in the final-results
  Monte Carlo section, with the frozen risk policy and the retained cost record.
  In the index and final-results the
  retained cost record uses the same Spanish labels as the Monte Carlo page, with units
  (extra spread points per trade, swap in the account currency per lot and charge-night),
  the cutoff multipliers named Monday to Sunday in order, and the known limitation codes
  explained. A field or code without a label is still shown, marked as unlabelled; the
  stored record and the `.monte-carlo.json` sidecar are unchanged.
  Currency is named only from the run's own evidence.
- Guided cost entry: the campaign
  creation form now offers the `cost_stress` declaration field by field, from the same
  domain dataclass the backend validates. Only the format version (1) and the clock basis
  (`broker_server`) are fixed; every range, the account currency, the cutoff, the validity
  dates, the source, the observation time and the seven weekday multipliers (Monday ..
  Sunday, an explicit 0 meaning no charge) start blank and are required. Nothing is sent
  until a value is entered, a calendar with any blank weekday is left out instead of being
  shifted or zero-filled, and an incomplete declaration is refused by the backend before
  any write. The raw robustness JSON stays an advanced override; a guided edit replaces it.
- A representative whole-pipeline timing budget is not established.

---

## 12. Implemented, legacy and future, kept apart

| Category | Contents |
| --- | --- |
| **Current** | The metric and summary contracts, structured panels, lifecycle refusals, persistence and identity rules, role attachments, comparison policy and report surfaces described above |
| **Legacy** | Persisted scalars and historical rows without the extension; documented historical fallbacks are not authenticated |
| **Not established** | Visual layout, mobile viewport, screenshots and accessibility acceptance |
| **Deferred** | Expanded joint-parameter robustness; uniform grid-point snapshots; predictive/control bands, edge-loss engine and new thresholds; System B retention and demo/live comparison enhancements; equity telemetry and broader risk-adjusted calculations; live slippage instrumentation; sensitivity-phase guide |

The deferred-work register is the authority for the last row. This document states each
item's boundary so a reader does not mistake a deferral for a missing feature or a
promise.

---

## Source map

Paths are relative to the repository root; from `docs/` the code links are `../<path>`.

| Concern | File |
| --- | --- |
| Native report parsing (metrics, deals, orders, drawdown pairs) | [backend/src/rtb/native_report.py](../backend/src/rtb/native_report.py) |
| Native addition extraction and lifecycle counting | [backend/src/rtb/backtest_snapshot.py](../backend/src/rtb/backtest_snapshot.py) |
| Read contract: registries, domains, availability, versions, comparison group order | [backend/src/rtb/backtest_snapshot_contract.py](../backend/src/rtb/backtest_snapshot_contract.py) |
| Reused RTB derivations and panels | [backend/src/rtb/backtest_snapshot_analysis.py](../backend/src/rtb/backtest_snapshot_analysis.py) |
| Build-side composition and report-byte resolution | [backend/src/rtb/storage/backtest_snapshot_service.py](../backend/src/rtb/storage/backtest_snapshot_service.py) |
| Persistence, identity, replay, conflict, display grouping, read projection | [backend/src/rtb/storage/backtest_snapshots.py](../backend/src/rtb/storage/backtest_snapshots.py) |
| The transaction that commits the run and its extension together | [backend/src/rtb/storage/ingest.py](../backend/src/rtb/storage/ingest.py) |
| Role resolution, role snapshots, final-results projection | [backend/src/rtb/storage/final_results_report.py](../backend/src/rtb/storage/final_results_report.py) |
| Execution model vs EA timeframe, staged funnel policy | [backend/src/rtb/fidelity.py](../backend/src/rtb/fidelity.py) |
| The 19-field summary and its extraction rules | [backend/src/rtb/analytics/performance.py](../backend/src/rtb/analytics/performance.py), [backend/src/rtb/tester/performance.py](../backend/src/rtb/tester/performance.py) |
| Breakdowns, tails, payoff and breakeven | [backend/src/rtb/reporting/analysis.py](../backend/src/rtb/reporting/analysis.py) |
| Paired net slices | [backend/src/rtb/reporting/trades.py](../backend/src/rtb/reporting/trades.py) |
| Declared cost scenario | [backend/src/rtb/reporting/costs.py](../backend/src/rtb/reporting/costs.py) |
| Sampling error | [backend/src/rtb/reporting/significance.py](../backend/src/rtb/reporting/significance.py) |
| Orphan classification, exposure, decision reconciliation | [backend/src/rtb/reporting/integrity.py](../backend/src/rtb/reporting/integrity.py) |
| Standalone page payload and the one-role scope rule | [backend/src/rtb/reporting/html.py](../backend/src/rtb/reporting/html.py) |
| Report tree, filenames and provenance classification | [backend/src/rtb/reports_root.py](../backend/src/rtb/reports_root.py) |
| Comparison policy and reason tokens | [frontend/report/final-results/comparability.mjs](../frontend/report/final-results/comparability.mjs) |
| Final-results page: catalogue, run view, three cards, comparison table | [frontend/report/final-results/page.js](../frontend/report/final-results/page.js) |
| Retained-extension panel renderer | [frontend/report/shared/snapshot-renderer.js](../frontend/report/shared/snapshot-renderer.js) |
| Historical index page | [frontend/report/index/page.js](../frontend/report/index/page.js) |
| React dossier role block | [frontend/src/components/RoleSnapshot.tsx](../frontend/src/components/RoleSnapshot.tsx) |

Related documents in this folder: [ROADMAP.md](ROADMAP.md),
[ARCHITECTURE.md](ARCHITECTURE.md), [DEFERRED_WORK.md](DEFERRED_WORK.md),
[NON-GOALS.md](NON-GOALS.md), the [approved plan](archive/plans/model1-is-results.md), and the
general operator guide [GUIA_DE_USO.md](GUIA_DE_USO.md).


### Final-results IS archive detail

When the selected IS has no persisted backtest association, the read-only results
page can analyze its own retained native report after the existing attempt,
receipt digest, report digest, symbol, window, parameter and outcome checks pass.
It reuses the reporting calculations for gross closing-deal averages, realized
balance stagnation, and net paired-slice averages, extremes, streaks and duration.
Native counts and closing-deal counts remain distinct in the technical detail;
the supporting tables choose the evidenced closing-deal population when available.

This is an archive reading, not a new retained snapshot: snapshot absence stays
visible, no database row is written, and historical OOS remains a separate panel
with its original provenance. The same rule applies to approved and rejected
candidates. Missing or mismatched archives do not supply rich values; ambiguous
pairing withholds net-slice statistics rather than substituting zero. Paired slices
retain the existing FIFO limitation when native position identity is absent.
