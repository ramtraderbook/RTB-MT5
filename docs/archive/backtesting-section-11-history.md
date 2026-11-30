# Backtesting section 11 delivery-status history

Frozen at 1.0.0 (2026-11-30). Relative links in the historical text resolve from `docs/`.

## 11. Separate modules: sensitivity, robustness and Monte Carlo

These are distinct modules with their own documentation and their own implementation.
This manual links to them and does not restate their methodology or expand their
implementation.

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
- Uniform rich snapshots for every optimization grid point are **not** part of this
  delivery. Only the selected/revalidated execution receives the professional run
  roles described here.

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
- Implemented today (local, verified by tests): the pipeline profile and `--config`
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
- New work requires a declared policy (T2b, backend). Production campaign creation
  (HTTP, MCP, mission admission) refuses a missing policy before any write, the mission
  preview reports it as a conflict for never-authorized digests (an already-authorized
  bundle still replays), and professional capture refuses before profile preparation.
  Drive admission and the driver refuse a campaign whose pin declares no valid policy
  and that never started, before any job, pin or dispatch. "Started" is persisted
  evidence only: a candidate transition out of `GENERATED` or later, any drive or
  staged job (queued included), or a mission authorization binding. A saved pin,
  a candidate row or a date is never evidence. A malformed pinned policy is refused,
  never downgraded. Old records and their pins are left unchanged.
- The guided creation form offers the policy (T2c). Every risk value starts empty, the
  drawdown level is a choice among the persisted levels and the ruin limit is an
  unanswered/yes/no choice; "no" sends both ruin values as explicit nulls. The format
  version is fixed metadata from the backend, never typed. The advanced raw JSON editor
  still accepts a hand-written policy; any guided edit replaces it, as the page states.
- Native cost facts (T3a, local): profile capture records the symbol's `trade_calc_mode`,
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
- Declared cost stress (T3b, verified offline; design Log L47): an optional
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
  - Historical currency conversion (T2 subunit FX1, offline core): when the profit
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
    1 and same-currency bytes are unchanged. Storage of this evidence is FX2 below;
    admission, capture and reporting remain later units, so production still refuses
    unequal currencies.
  - Stored conversion evidence (T2 subunit FX2, migration 096): closes exist only after
    each evaluated run, so evidence is one immutable batch per evaluated Monte Carlo
    input, never a campaign-wide quote set frozen in advance nor a raw tick window.
    `cost_conversion_evidence` keeps the FX1 document (its sha256 checked by SQL),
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
    rollback undoes both rows. Monte Carlo use is FX3 below; admission and capture remain
    later units.
  - Monte Carlo use of the evidence (T2 subunit FX3): the driver measurement, the driver
    reload and the gate re-derive all obtain their cost inputs from
    `rtb.robustness.input.cost_inputs_for_evaluation`, with the candidate and its
    `sensitivity_stage(0)` baseline (the candidate must belong to the campaign and the
    backtest must be that baseline). No declared stress and a profit currency equal to
    the account currency keep the prior path and bytes and read no conversion evidence
    or authority. An unequal currency loads the authenticated evidence bound to that
    exact input; without it the stage stops INCONCLUSIVE at `SENSITIVITY_PASSED` with no
    Monte Carlo row or OOS work, a resumable preparation pause rather than a strategy
    verdict. Until FX4c below, admission refused unequal currencies, so no production
    campaign reached this path.
  - Route capability at preparation (T2 subunit FX4a): when a captured profile's observed
    profit currency differs from its account currency, the existing owned profile child
    (same exclusivity, deadline and terminal identity checks) also reads the broker's
    symbol catalog and stores one optional observed fact, `currency_conversion_route`:
    the FX1 route (one or two instruments with their base/profit currency and calc mode),
    resolved by the same metadata-only resolver that evidence uses. It is never declared
    or operator-corrected, is validated as exactly the resolver's route between the
    profile's own currencies, and is omitted when the currencies match or no route
    exists, so older and same-currency profiles keep their canonical JSON and hashes. An
    unavailable catalog or a mistyped entry blocks the capture; unsupported values are
    left out, never guessed. The fact is route metadata only, not proof of historical
    ticks or close-time coverage.
  - Automatic exact-close capture (T2 subunit FX4b): immediately before Monte Carlo, a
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
    and stamps tick `time_msc` in broker-server wall time (measured on the owned terminal
    2026-11-05: live tick = system UTC + 2.000 h), so the request carries the bound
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
    become one batch recorded by FX2 with the
    observed identity and capture time as provenance; an identical document already
    recorded for that profile (equal closes and quotes) is bound with the provenance it
    was first recorded with. A worker reporting another identity or route metadata than
    requested is an invariant refusal, not missing data. When the profile carries a route,
    stored evidence must resolve to exactly that route; profiles without the field keep
    the FX2 rule. An unavailable terminal or provider, a timeout or a missing or stale
    quote stops the stage INCONCLUSIVE with nothing recorded, no Monte Carlo row and no
    OOS work; a later authorized drive captures again. Existing bound evidence is
    reused, never recaptured or replaced, and a forged binding fails closed. No stress
    or the same currency reads, launches and records nothing new. In the driver this
    measurement is the pre-OOS Monte Carlo inside the `OPTIMIZED` step (a
    `SENSITIVITY_PASSED` entry only replays a stored result).
  - Admission (T2 subunit FX4c): campaign creation, mission preview, doctor capture and
    drive admission accept an unequal-currency profile only when it is a schema-v2
    capture whose `currency_conversion_route` field is observed by its own terminal and
    verified. A profile without the route keeps the prior refusal unchanged. The route
    is metadata; the exact-close quotes captured by FX4b are the price evidence.
  - Reporting (T2 subunit FX5): the Monte Carlo page's cost panel, the report index and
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
- Mandatory cost preparation (T3c, locally committed `98fb5e85`, independently verified): new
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
  already started; only an omitted key reads as legacy. The targeted independent
  recheck passed; the final closure passed 1,531 tests with four live-only exclusions.
  Trade exits are still checked when exposure is bound.
- Monte Carlo metric distribution (T4.2, verified, merged; runtime refresh pending):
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
  T4.4 (verified, merged; runtime refresh pending): in the index and final-results the
  retained cost record uses the same Spanish labels as the Monte Carlo page, with units
  (extra spread points per trade, swap in the account currency per lot and charge-night),
  the cutoff multipliers named Monday to Sunday in order, and the known limitation codes
  explained. A field or code without a label is still shown, marked as unlabelled; the
  stored record and the `.monte-carlo.json` sidecar are unchanged.
  Currency is named only from the run's own evidence.
- Verification: independent metric arithmetic, persistence/recall and historical-byte
  compatibility checks passed. The explicit-null correction passed its bounded recheck
  and 69 parent-rerun tests. Isolated Chromium fixtures exercised both report pages at
  1280/390 widths with new and legacy results; no deployment to the active service.
  Synthetic 1,000-simulation runs at 500/2,000 trades measured about 18% more engine
  time, 19% more traced memory and 8% more gate-path time, without extra tester calls.
- Guided cost entry (T4.3, verified, merged; runtime refresh pending): the campaign
  creation form now offers the `cost_stress` declaration field by field, from the same
  domain dataclass the backend validates. Only the format version (1) and the clock basis
  (`broker_server`) are fixed; every range, the account currency, the cutoff, the validity
  dates, the source, the observation time and the seven weekday multipliers (Monday ..
  Sunday, an explicit 0 meaning no charge) start blank and are required. Nothing is sent
  until a value is entered, a calendar with any blank weekday is left out instead of being
  shifted or zero-filled, and an incomplete declaration is refused by the backend before
  any write. The raw robustness JSON stays an advanced override; a guided edit replaces it.
- Whole-drive proof (T5, independently verified; runtime refresh pending):
  `test_production_path_integration.py::test_the_whole_drive_retains_and_reports_the_monte_carlo_distribution`
  drives one minted candidate through the real `_drive` (only MT5, the compiler and the
  tester faked, real report writer confined to a temporary root). The real
  `_measure_monte_carlo` runs once, before any out-of-sample row exists and without a
  tester call; the stored result carries the validated distribution and the frozen cost
  record, reloads to the same bytes, and reaches the Monte Carlo page, its sidecar, the
  index and `GET /reports` unchanged. On that synthetic fixture (100 simulations) the
  stage took about 16 ms before the distribution and 25 ms after, and the whole drive
  about 1.07 s in both, with 12 tester calls in both. Independent measurement at
  1,000 simulations and 40 closed trades: stage medians 22.752 -> 32.198 ms; whole
  drive 1.064809 -> 1.058996 s (noise, not evidence of a speedup); whole traced peak
  4.18 -> 4.19 MiB and MC-phase peak 2.335 -> 2.513 MiB. Tester calls remain 12.
  The real gate consumed the policy frozen in the immutable pin. Candidate integration
  tests: 2 passed; baseline: 1 expected missing-distribution failure and 1 passed, with
  imported source roots asserted. Closure: 552 passed, 3 live exclusions. Read-only
  report/API probes preserved the WAL-aware logical database hash. This is not live-MT5
  timing; the external execution boundaries are fake.
- **Git delivery:** verified implementation f8c85071 was merged into main and both
  branches pushed on 2026-10-24; post-merge whole-drive smoke passed (2 tests).
- **Local activation:** separately authorized on 2026-10-24: restart only API 8010
  and refresh index.html from saved reports. Independent browser checks passed on
  both report pages at desktop/mobile widths with no console errors. The logical
  database and all 2,595 non-index report files remained identical; the frontend
  service was untouched. No new RUN, historical recalculation or broker access.
  Legacy results without retained distributions correctly show "Distribución no
  registrada", not invented values. See the task document L68 for evidence.
- **Audit follow-up (T8, independently verified, merged, pushed and active locally):**
  ruin wording, retained account currency, capital provenance and the dossier rule now
  describe what was actually applied, with no engine, stored-value, schema or verdict
  change. Differential probes against 66883dac on identical synthetic inputs changed only
  those labels; engine `result_json`, report payloads/sidecar source and logical database
  hashes stayed identical. T9 activated the API and refreshed only the saved index;
  independent live desktop/mobile checks preserved the database and all 2,595 other report
  files. Historical distributions remain explicitly unrecorded. See task log L75.
- **Pending:** a representative whole-pipeline timing budget is still unconfirmed. The synthetic
  engine/gate benchmark is not a whole-pipeline or live-trading measurement.

---


## Other delivery-status text from the manual

## Status of the evidence behind this document

Read this before quoting any number below as "verified".

| Kind of statement | How it is established | What it does not mean |
| --- | --- | --- |
| Metric definitions, units, populations, availability vocabulary, registry membership and counts | Read directly from the versioned contract modules listed in the source map | Definitions are not measurements |
| Persistence, identity, replay and conflict rules | Read from the storage modules, and exercised by the project's controlled test suites | A unit test is not a live MT5 run |
| A three-role end-to-end chain (initial in-sample, selected revalidation, final out-of-sample) | One captured chain produced by the standard driver in which **only the external MT5 boundaries were doubles**; its temporary database was closed and reopened, and both read endpoints were driven through the real HTTP surface | Not live-MT5 evidence, not a real campaign, not an out-of-sample spend |
| Visual layout, mobile viewport and accessibility behaviour | **Not established.** Those checks are deferred by the user | They are pending, never passed |


### 9.5 Reproducibility and verification limits

- The retained raw report bytes are stored with the extension, with their own digest
  and byte length, so what was parsed can be identified later without rerunning the
  test.
- The extension's content digest deliberately excludes its creation timestamp, so an
  identical replay is recognised as the same evidence while a changed identity, metric
  value or raw digest is not.
- **Reproducing a number does not reproduce the market.** A rerun is a new measurement
  with its own identity; ticking, spread and broker conditions can differ. Re-running
  is never a way to "fix" a stored result.
- No live-MT5 reproduction is claimed for the captured chain described in the status
  table: the external MT5 boundaries in that capture were doubles.
- Visual and accessibility acceptance (desktop and mobile viewports, screenshots,
  keyboard and focus behaviour) is **user-deferred and pending**. It was not executed
  for this delivery and must not be reported as passed.


## 12. Implemented, legacy and future, kept apart

| Category | Contents |
| --- | --- |
| **Implemented and exercised by controlled tests** | The 64-metric contract per role; the 19-field summary section and its time context; the nine structured panels; lifecycle counting and its refusals; availability and domain enforcement; the additive persistence, identity and replay rules; the read model and its scope refusals; the three role attachments; the per-metric comparison policy; the retained-extension panel and the three role cards; the React dossier role block |
| **Captured end to end once, with MT5 boundaries doubled** | One initial-IS + selected-IS + final-OOS chain, database closed and reopened, both endpoints read through the real HTTP surface. Not live-MT5 evidence |
| **Legacy, preserved unchanged** | The 8 persisted scalars, historical rows without the extension, a historical selected-IS fallback reported as documented rather than authenticated |
| **Explicitly not measured here** | Visual layout, mobile viewport, screenshots and accessibility acceptance: user-deferred and pending |
| **Deferred, with its own authority and reopening condition** | Expanded joint-parameter robustness; uniform rich snapshots for every grid point; predictive/control bands, an edge-loss engine and new thresholds; System B raw-deal retention redesign and demo/live comparison enhancements; mark-to-market equity telemetry and annualised risk-adjusted calculations; R-multiple and live slippage instrumentation; the separately approved sensitivity-phase guide |


### Additional delivery-worded lines

| `monthly` | Per month present in the sample | buckets | The **existing** monthly breakdown. This delivery adds no new monthly series, rates, averages or normalisation |
observation window, and this delivery cannot prove a **matched observation basis** for
suspension or approval thresholds are all outside this delivery and require the
