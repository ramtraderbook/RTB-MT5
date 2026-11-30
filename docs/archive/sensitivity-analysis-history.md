# Sensitivity Analysis

> Relative links in this copy resolve from `docs/`, where the text originally lived.

Use this guide to interpret the existing optimization-grid and sensitivity Reports.
It describes shipped, tested parameter-profile behavior, not permission to run a
campaign, spend OOS, change a gate or trade. See [Backtesting](BACKTESTING.md) for
metric semantics and [architecture](ARCHITECTURE.md) for the System A/B boundary.

## Quick reading path

1. Identify the stage, observed model, window, currency and evidence availability.
2. Separate planned coverage from authenticated execution and metric availability.
3. Read distributions and neighbour support before treating a maximum as representative.
4. Keep the native gate verdict separate from every descriptive statistic below.

## Automatic-profile resume correction (bounded compatibility checked)

Automatic-profile preflight and driver resume now reconstruct their baseline from
fresh effective parameters and, for linked reuse, the persisted design subject and
authenticated native input contracts. Both share the native conflict-checking
dispatch overlay; neither copies a frozen baseline or relaxes frozen-plan identity.
Ordinary/unlinked candidates retain bare effective parameters. Source, compiled
artifact, receipt and native execution gates remain unchanged. Baseline identity
acceptance is not operational resume authority: an intentionally halted, claimed
attempt with no committed outcome is refused as `INCOMPLETE_CLAIMED`, requiring
audited recovery rather than another external dispatch. Recovery is not authorized
by this correction. Earlier failed runs remain historical evidence. Eight focused
DIRECT R1 cases passed; the new full two-module compatibility run passed 97 cases
with zero failures, errors or skips and was independently accepted by the root.
This is bounded software compatibility, not operational resume qualification.

## Purpose and production order

| Term | Question | What it does not establish |
| --- | --- | --- |
| OAT: one-at-a-time sensitivity | How do local perturbations of one parameter affect the native sensitivity result? | Joint interactions or full-space coverage |
| OP: joint optimization profile | Which declared configurations were planned/measured under the existing objective? | That a selected maximum is a stable plateau |
| SPP descriptions | What distribution and immediate-neighbour evidence do retained configuration outcomes show? | A new execution stage, significance test or approval criterion |

For the current `funnel-v1` production route, full in-sample precedes Model1 joint
optimization/selection; selected native parameters then anchor Model1 sensitivity,
classic walk-forward and Monte Carlo. The screening checkpoint, when opted in,
precedes decisive Model4 shortlist revalidation and the possible final Model4 OOS.
Monte Carlo resamples deals; SPP describes retained outcomes and dispatches no backtests.
Not every candidate reaches every stage. State names are not the measurement order.

The sequence is in `_step_backtested`, `_step_optimized` and `_measure_sensitivity`
in [driver.py](../backend/src/rtb/orchestrator/driver.py). Percentage OAT resolves the
native current candidate, selected parameters, pinned sensitivity configuration and
campaign window before building its plan; it does not accept a report's winner as authority.
[profile_evidence_binding.py](../backend/src/rtb/orchestrator/profile_evidence_binding.py)
binds descriptions during report emission, rather than introducing another pipeline.

The Model1 profile binder derives its expected window from the validated calendar
prefixes of `train_start_utc` and `oos_start_utc`, normalized to UTC midnight `Z`
with an exclusive end, matching the producer. Campaign declarations using `Z`,
bare dates or `+00:00` therefore bind equivalently; the binder leaves persisted
bytes unchanged. The existing Model4 inclusive previous-day-end branch remains
distinct. Seven focused DIRECT R2 cases passed; the new full binding-module run
passed 87 cases with zero failures, errors or skips, including those seven inputs.
Final independent root receipt/source acceptance is COMPLETE, scoped ACCEPTED
(R1 97/97; R2-03 87/87); recorded final seven-path diff exit 0, four CRLF warnings.
This selected evidence is not whole-feature or current full-backend assurance. The unrelated observational OAT
case at test line 513 uses genuine `unittest.TestCase().assertLogs` for
`rtb.orchestrator.driver` at ERROR around the same production call; diagnostic,
result-immutability and no-page assertions remain unchanged. No logging plugin,
validator replacement or guard relaxation was needed. Earlier missing-fixture and
pre-pytest phase-metadata failures remain preserved, not product failures.

## Prerequisites and frozen controls

Human declarations supply strategy/revision, eligible parameter names, numeric type,
baseline, legal bounds and units. `EligibleParameter.unit` defaults to `unspecified`;
a name or value cannot establish pips, price or percent. Undeclared parameters stay fixed.
Boolean, categorical, string, unknown-version and contradictory declarations are refused.
Eligibility is explicit, not inferred from profit, a name or an AI recommendation.

| Opt-in | Controls and limits | Compatibility |
| --- | --- | --- |
| `automatic-profile-v1` | Explicit integer `max_grid_points` in 1-1000; `seed_label="0"`; frozen eligible parameters and strategy/revision | Omitted mode retains legacy default 100, ceiling 2000, absolute-step semantics and declared order |
| `percent-v1` axis | `percent=20`, `requested_levels=5`; levels must be odd and at least 3; optional `zero_anchor_span` and declared bounds | Separate new-mode range construction, not a rewrite of legacy axes |
| `percentage-oat-v1` | Integer `max_grid_points` in 2-50, default 50; baseline once; no joint sampling | Existing sensitivity criterion and robustness controls remain native authority |

`min_trades_per_point` defaults to 10 in the opt-in configs; promotion and sensitivity
controls reuse existing rules. A planning cap neither increases runtime/launch budgets
nor certifies statistical sufficiency. An OAT request beyond its cap is refused, not
silently truncated to fewer axes, clamped to 50 or labelled complete. Unlike the joint
profile, OAT refuses a declared budget of 1; budget insufficiency dispatches nothing.

Sources: [optimization/profile_config.py](../backend/src/rtb/optimization/profile_config.py),
[sensitivity/profile_config.py](../backend/src/rtb/sensitivity/profile_config.py) and
[legacy optimization config](../backend/src/rtb/optimization/config.py).

## Distribution criterion (mandatory for new campaigns)

Every NEW campaign declares `"criterion": {"version": "distribution-v1"}` in its
percentage-OAT sensitivity declaration (step-based shapes also declare
`"mode": "distribution-oat-v1"`); creation, professional capture and mission
authorization refuse an undeclared one before any write. A result passes when the
baseline is profitable, at least `min_profitable_neighbor_fraction` (default 0.8) of
the neighbours are profitable, the median neighbour keeps at least
`min_median_retention` (default 0.5) of the baseline profit, and the 25th-percentile
neighbour (empirical type 7) is profitable. The worst neighbour is disclosed but is
never a veto on its own. Axis `percent` 10 is recommended for new campaigns.

A rejection records only the failed distribution terms, in the order
`baseline_net_profit`, `profitable_neighbor_fraction`, `median_neighbor_net_profit`
(threshold = `min_median_retention` x baseline) and `p25_neighbor_net_profit`, as
`sensitivity:rejected:<term>:value=<v>:threshold=<t>` joined by `;`; non-finite
neighbour statistics record `neighbor_distribution:unavailable`. The legacy
`robust_point_fraction` term is cited only for campaigns without a criterion.
Rejection reasons recorded before 2026-11-05 under a distribution criterion cite
that legacy term even though the verdict came from the distribution criterion;
those write-once rows are not rewritten.

These thresholds follow the neighbourhood-distribution practice of StrategyQuant's
optimization profile and Build Alpha's parameter permutation test. They are
conventions, not calibrated statistics. With the default fraction, a non-positive
P25 is already implied by a failing fraction, so P25 decides alone only when a lower
fraction is declared. Existing pinned campaigns keep their exact canonical bytes,
including the legacy all-neighbour rule, and drive unchanged. A second ±20%
informative sweep was deferred because it would double the Model1 cost.

## Ranges, nominal steps and effective levels

For anchor `a`, percentage `p>0` and requested level count `L`, half-width is
`w=abs(a)*p/100`; proposed interval is `[a-w,a+w]`. Nominal step is `2*w/(L-1)`.
The anchor keeps its sign: synthetic `a=-10`,20%,five levels proposes `[-12,-11,-10,-9,-8]`.
A zero anchor without an explicit positive native-unit `zero_anchor_span` is baseline-only,
with reason `zero_anchor_no_scale`; the program does not invent a scale.

Construction uses exact rational arithmetic from finite decimal spellings. Integer
levels round nearest/ties-to-even; real levels convert to finite engine representation.
Bounds discard out-of-range proposed values instead of moving them onto a boundary.
Sorted typed deduplication retains baseline once; rounding/conversion collisions are
reported, never jittered or refilled. Requested levels can differ from effective levels.
Singleton axes remain visible with their reason, not a fabricated five-level sweep.

[profile_domains.py](../backend/src/rtb/optimization/profile_domains.py) owns this logic.
Its cost includes constructing individual domains; capped joint sampling does not make
arbitrarily large declared domains free or guarantee an elapsed execution time.

## Bounded deterministic joint planning and resume

`baseline-antipode-floyd-sha256-v1` sorts new-mode axes by exact name and effective
values numerically, then ranks the Cartesian domain with mixed-radix integers.
`N` is the arbitrary-precision product of effective levels; zero axes give `N=1`.
Within budget `B`, all ranks are planned. Above it, baseline and, when possible,
a farthest-endpoint antipode are reserved; Floyd selection chooses distinct complement
ranks from a versioned SHA256 stream. Baseline is first, remaining ranks ascend.

The seed binds typed baseline/fixed parameters, domains, method, budget and seed label;
point IDs and plan identity bind actual parameters/ranks/provenance. No outcome-guided
refill, reroll, axis dropping or runtime LLM selection occurs in this feature path.
It avoids Cartesian-sized scans/allocations; work depends on domains, budget, axes
and big-integer/hash sizes. Forced anchors bias the sample: it is not an unbiased
full-space estimate or a guarantee of balanced marginals/all visited levels.

Synthetic arithmetic only: seven axes with five effective levels have `N=78125`.
With `B=500`, `P=500`; with `B=1`, only baseline is planned, retaining all axes.
Neither example states how many runs completed, launches occurred or gates passed.

[build_profile_plan](../backend/src/rtb/optimization/profile_plan.py) freezes ordered
point maps/IDs before dispatch. Resume uses that frozen plan; regeneration verifies
identity, never replaces the sample. Changed seed, domain or budget is not the same
plan. Existing authenticated reuse/recovery and legacy schema identities stay intact.
[build_percentage_oat_plan](../backend/src/rtb/sensitivity/profile_plan.py) is a separate
baseline-once OAT plan, not the joint sampler.

## Counts, cost and unavailable evidence

| Count | Exact scope |
| --- | --- |
| N | Theoretical configurations of the stated population |
| P | Distinct frozen planned point IDs |
| A | Distinct planned IDs admitted by authenticated attempt lineage, including reuse |
| C | Distinct IDs with usable authenticated completed outcomes for the stated stage/model/window |

Where those counts are available, `0<=C<=A<=P<=N`. Selection `full|sampled` describes
P/N; execution `not_started|partial|complete` describes C/P. Metric availability is
separate. Counts and coverage fractions use exact decimal strings, not JavaScript
Number rounding, infinity or an incomplete fraction rounded to100%.

A variant is not necessarily one new launch: reuse can require none, retries more.
Smoke, initial IS, OAT, WFO, Model4 and OOS have separate stages/budgets. Attempts,
raw launches, retries, reuse and failures are distinct counters or unavailable.
Do not infer them from a table's row count.

Keep Model1 exploration, Model4 shortlist, OAT and WFO populations separate. In the
current OAT report binding, source planned-hit geometry is separately labelled;
unknown scalar N/P/A/C, completion and observed-model authority remain unavailable.
Source-domain size/hits are not a substitute OAT scalar denominator or execution receipt.
Missing historical planning context likewise stays unavailable, not an inferred full grid.

## Independent metric accounting and formulas

For each known planned population, every metric has its own denominator and exclusive
`valid`, `missing`, `nonfinite` or `excluded` disposition; these reconcile to P.
Retained exclusion takes precedence, then missing outcome/field, then nonfinite value,
then valid finite observation. An objective-excluded score does not discard valid net
profit or drawdown. Reasons distinguish not-attempted, incomplete/failed, not-retained,
not-applicable and unknown; unavailable never means measured zero.

Net/DD/payoff/gross values retain their source currency/basis; ratios, native percent
fields and days keep their units. Compact evidence cannot supply missing profit factor,
rich curves, equity drawdown, Sharpe or annualization by inference.

Return/DD applicability distinguishes absent DD (`not_retained`) from explicit null
(`unknown`, unavailable). A retained nonpositive, nonfinite or nonnumeric DD makes
the ratio `not_applicable`; positive finite DD preserves the ratio only with finite
native net profit. This classification is descriptive observation metadata only.
The historical sealed-v1 generator and exact cause validation remain unchanged:
only zero DD records a ratio `not_applicable` cause; native objective exclusion
records the existing score cause. A genuine finite-negative-DD nonselectable record
therefore retains its score-only sealed metadata while its descriptive ratio is
`not_applicable`. No historical seal is rewritten, no new cause shape is accepted,
and descriptive reasons supply no native authority. Native scalars are neither
coerced nor replaced: malformed scalar types still fail observation construction.
These descriptions do not change native scores, gates or missing-reason vocabulary.

Method `empirical-type7-population-v1`, with sorted finite values `x[0..n-1]`:
- Empirical CDF: `F(x)=count(value<=x)/n`, with exact count fractions.
- Mean: `sum(x)/n`; range: `max-min`.
- Type7 quantile: `h=(n-1)*p`, `j=floor(h)`, `Q(p)=x[j]+(h-j)*(x[min(j+1,n-1)]-x[j])`.
- Median `Q(.50)`; IQR `Q(.75)-Q(.25)`; unscaled MAD `median(abs(x-median))`.
- Population SD `sqrt(sum((x-mean)^2)/n)`, not the sample `n-1` denominator.

Empty observations yield unavailable summaries. A singleton retains its observed
value/min/max/median/mean; quartiles/dispersion remain unavailable, not stable zero spread.
Numerical overflow nulls the affected summary with a reason, preserving observations.
Synthetic `[1,2,3,4]` gives median2.5,Q1=1.75,Q3=3.25,IQR=1.5,MAD=1 and population
variance1.25. These arithmetic controls are not a strategy performance measurement.
[profile_evidence.py](../backend/src/rtb/reporting/profile_evidence.py) defines the contract.

## Immediate neighbours and supported descriptions

`immediate-lattice-neighbours-v1` means one adjacent effective-level index on exactly
one frozen axis, with other coordinates unchanged. Boundaries stay in-domain; constant
axes add no neighbours. Irregular native-unit spacing is disclosed. Nearest observed
sparse points are not substituted for missing immediate lattice neighbours.

Supported net/score diagnostics require a finite center, all expected neighbours valid
and at least two neighbours. Otherwise `insufficient_neighbour_evidence` reports support,
missing IDs/reasons, not failure or plateau evidence. Supported centers can be described
as `isolated_local_peak`, `tied_top` or `not_local_peak`, with neighbour summaries and
center-minus-neighbour gaps. These are local descriptions, not significance/overfitting
proof or new promotion thresholds. See [profile_neighbours.py](../backend/src/rtb/reporting/profile_neighbours.py).

## Final-results phase detail

The final-results report copies retained sensitivity point metrics into an accessible,
locally scrollable table beside the net-profit bars: index, parameters, declared offset,
net, profit factor, expected payoff, monetary drawdown, its associated percentage and
MT5 trade count. Missing/nonfinite values stay unavailable; zero remains zero. Point
and metric identities must be unique numeric indices (or explicit ordinals), never
matched by array position. Unmatched metric identities retain their own scalars without
borrowing parameters; duplicate identities cannot establish a link. Id-less legacy
records remain in the original-evidence disclosure rather than acquiring an invented index.
Offsets are not inferred percentages, and stage amounts have no borrowed OOS currency.

An optimization record containing only objectives and parameters is displayed as such,
not as a full measured grid or a reconstructed net/DD/trade breakdown. These descriptive
views do not change any native gate or terminal verdict. They do not introduce retained
rich snapshots per grid point, regenerate OAT/OP/SPP descriptions, or establish the
source-bound profile integration described for the standalone pages below.

## Existing Reports, provenance and limits

The existing grid/sensitivity pages embed [profile-evidence.js](../frontend/report/shared/profile-evidence.js)
only where applicable. Read coverage/execution notice, per-metric counts/reasons/units,
distributions, neighbour support, then expandable method/seed/domain/source context.
Keep existing medians/surface/accessible point table/navigation; inspect every axis,
unvisited levels and singleton reasons. Text/patterns distinguish loss/zero, baseline/
selected, objective-excluded, unmeasured and unavailable; color alone is not evidence.

A partial report with P500/C3 describes three completed identities, not complete coverage
or three native launches. A legacy report with no profile evidence is unavailable, not
zero. Separate Model4 labels do not make Model1 outcomes decisive. The panel reads
persisted descriptions; it does not fetch measurements, recompute statistics or make decisions.
Native receipts/seals/context authenticate the source before projection. A payload hash,
HTML label, Boolean or coordinate shape alone supplies no authority or new approval.

Population-window endpoint pairs display as `from → to`, preserving the exact source
strings, timezone offsets, non-midnight times and fractional precision. This is display
only: stage, raw payload, source-plan hash and evaluation endpoints remain unchanged.
JSDOM full/narrow-state tests are simulated DOM checks, not browser/visual proof.

The shared [OAT JSON contract candidate](../backend/tests/fixtures/profile-evidence/sensitivity-oat.json)
is source-derived; its unchanged UNVERIFIED marker records preparation-time status.
The [real-binder comparison](../backend/tests/test_profile_evidence_contract_fixture.py)
now passed under separate admission without rewriting the fixture. It describes synthetic input/window provenance as
`partial_provenance`, not attested MT5 completion. Public-field/schema drift checks
never rewrite the fixture; plan integrity is not a receipt and JS performs no
cryptographic authentication. F1 PI-002 new-only OAT reservation storage is authorized
and implemented: focused GREEN36 and selected synthetic compatibility52 passed.
The first compatibility collection failure is retained; the clean-database launcher gate
and Root delivery acceptance remain separate pending checks.
The bounded F2/F4 REDs and authenticated legacy compatibility RED were observed;
Corrective backend compatibility, focused window checks, real-binder equality and
shared renderer/drift checks passed under separate admission. Root's scoped
independent raw-evidence verification passed; final acceptance and commits remain
Root-owned. The earlier legacy run used a folder
named `backend-green`, but established RED, not GREEN.

## New-only OAT reservation storage

Migration093 factors newly reserved, recognized native MODEL1 sensitivity OAT subjects
into one immutable exact-byte envelope and an owning mission/reservation fragment.
An explicit layout discriminator keeps all historical subjects inline, including opaque
marker lookalikes: there is no backfill or reinterpretation of stored text. Non-OAT,
MODEL4 and recovery subjects retain their inline meaning and raw SQL recovery identity.

The storage read path reconstructs the exact submitted subject before replay comparison;
it verifies ownership, layout, content hashes and native inner/plan digests rather than
regenerating a plan from current configuration or depending on a report sink. Reservation
IDs, caller intent digests and budget counts do not change. Missing, foreign or corrupt
references refuse replay. Factoring and the reservation commit in the same mission
transaction. UTF-8 payload reduction is a logical-byte measurement, not SQLite file-size
compression or a runtime benchmark. The synthetic fixture measured 25,076 logical UTF-8
payload bytes versus 81,403 bytes of repeated subjects.

The [migration regressions](../backend/tests/test_storage_schema_migration_093.py) and
[budget regressions](../backend/tests/test_unattended_mission_budgets.py) observed RED and
passed focused GREEN and selected compatibility after an explicit installed-PyWin32 path
repair. These tests preserve supplied IDs/intents; they are not native execution identity
E2E, physical SQLite containment, or an actual SHA-collision proof. This storage change grants
no campaign, job, database-operation, MT5 or OOS authority. Recovery uses a trusted,
verified offline backup, never an in-place down-migration or rewriting immutable rows.

## Tested software scope and pending work

Focused contracts are exercised by [plan tests](../backend/tests/test_optimization_profile_plan.py),
[domain tests](../backend/tests/test_optimization_profile_domains.py), [OAT tests](../backend/tests/test_sensitivity_profile_plan.py),
[statistics tests](../backend/tests/test_reporting_profile_evidence.py), [neighbour tests](../backend/tests/test_reporting_profile_neighbours.py),
[binding tests](../backend/tests/test_orchestrator_profile_evidence_binding.py) and
[gate agreement tests](../backend/tests/test_reporting_gate_agreement.py). Report integration
also has [backend tests](../backend/tests/test_reporting.py), [renderer tests](../frontend/report/shared/profile-evidence.test.js)
and [fixture E2E tests](../frontend/e2e/results-interpretation.spec.ts).

The controlled T5 software checks passed; seven documented CORE-only heavy-capture
cases remain skipped because pages/narrative/lifecycle capture evidence is absent.
The earlier independent notifier-network incident remains partial/failed evidence;
a clean rerun is not a new independent source review or a global network audit.
The historical controlled full-backend matrix passed: 10,156 tests, one skipped backend
publisher, 14 native live-test exclusions and 1,635 warnings. CORE-only scope does not
admit the full publisher capture. [The task record](../odd/tasks/optimization-profile-spp.md)
owns the exact current local commit/acceptance evidence and preserved incident history.
No fresh full backend, frontend or browser suite was run for these corrections;
compatibility deselection counts are unknown. Current native telemetry is bounded
to three casts and three closed resources in docs-owned temporary/synthetic fixtures,
not MT5 operations. It grants no demo/OOS or operational-database authority.
Synthetic no-provider controls prove the scoped deterministic path, not global no-AI
compliance, real MT5/Model4/OOS operation, calibration, profitability or future robustness.
The mission, intent confirmation, human OOS/trading authority and safety rules in
[CLAUDE.md](../CLAUDE.md) remain unchanged. This guide grants no operational authority.
