# RUN defaults

Standing defaults for an operator RUN, recorded from the operator's
2026-12-23 instruction. They are applied only when the operator launches a RUN
invoking them in a message such as:

```text
Lanzá un RUN con mis defaults. Activo: ... Timeframes: ... Estrategia: ...
```

These defaults grant no authority by themselves: only the operator message
that launches a RUN invoking them does. Native gates, validation, limits, stop
policies and missing-decision stops are unchanged.

## Standing values

| Item | Standing value | Runtime field / rule |
| --- | --- | --- |
| Asset | No default; the launch instruction names it | `StrategyRequest.symbol` / campaign `symbol` |
| Timeframes | No default; the launch instruction names one or more; one mission per timeframe | `StrategyRequest.timeframe` per mission |
| In-sample window | `2022-01-01` to `2025-10-31` | The train/validation split is **not** set here; see [Not covered by these defaults](#not-covered-by-these-defaults) |
| Out-of-sample window | `2025-11-01` to `2026-08-30` | `oos_start_utc`, `oos_end_utc`; the single OOS look is authorized by a launch message invoking these defaults |
| Initial capital | `10,000 USD` | `StrategyRequest.reference_capital = 10000`; must equal the selected stored profile's captured `deposit` (a conflict is refused) |
| Risk per operation | Maximum accepted loss `50 USD` per operation | `PositionSizing.mode = fixed_cash_risk`, `risk_per_trade = 50` (`StrategyRequest.position_sizing` / `StrategyDesign.risk`). `50 USD` is the risk to the stop; commission, fees and swap are additional |
| Objective | Seek an edge (`"buscar EDGE"`) | Strategy interpretation |
| Mode on launch | `desatendido` (unattended) | Selected by the launch message invoking these defaults; operating-mode pins and rules remain as in [CLAUDE.md](../CLAUDE.md) |

### Precedence

Neither the asset nor the timeframes have a default: both come from the launch
instruction. If the asset, the timeframe list or both are missing, ask for what
is missing in one question before preparing anything. An asset or timeframe
found only in the strategy text is offered in that question, not silently
adopted.

Values inside the strategy text do not override the launch instruction or these
defaults: a timeframe, asset or risk written only in the strategy text is not
adopted. An explicit value in the launch instruction itself, outside the
strategy text, supplies the asset and one or more timeframes (one mission per
timeframe) and may override a standing default such as risk for that RUN.

## Monte Carlo risk policy

The campaign's pinned `MonteCarloConfig.risk_policy` uses these exact
`MonteCarloRiskPolicy` fields:

| Field | Standing value | Meaning |
| --- | ---: | --- |
| `version` | `1` | The only supported policy version |
| `max_drawdown_pct` | `25` | Maximum allowed drawdown is `25%` |
| `drawdown_percentile` | `95` | Read the simulated drawdown at P95 (P95 is fixed) |
| `min_profit_p10_pct` | `1` | Simulated P10 net profit must be at least `1%` |
| `ruin_enabled` | `true` | Ruin limit applies |
| `ruin_critical_loss_pct` | `75` | Critical loss is `75%` of initial capital (`25%` remains) |
| `ruin_max_frequency_pct` | `5` | At most `5%` of simulations may reach that critical loss |

Both drawdown and P10 profit percentages use the same evidenced starting
capital over the whole evaluated period. The derived
`MonteCarloConfig.ruin_threshold_pct` must equal
`100 - ruin_critical_loss_pct = 25.0`; declaring `risk_policy` requires
`MonteCarloConfig.risk_of_ruin_ceiling` to be null. See
[BACKTESTING §11.1](BACKTESTING.md#111-declared-monte-carlo-risk-policy-partial-slice)
for the policy contract and evidenced-capital rule.

## Optimization grid

Operator decision of 2026-12-27, a standing default for new campaigns launched
under these defaults:

- Exactly 2 optimization axes with 3 levels each (baseline and one step either
  side): `n_steps = 1` on absolute axes, `requested_levels = 3` on `percent-v1`
  axes (one level at the baseline, the others `percent` below and above it).
- `max_grid_points = 9`: the full 9-point Cartesian product, no sampling. The
  automatic profile plan reports `selection = "full"`, `N = 9`, `P = 9`.
- Before launch, check that each axis yields 3 distinct in-bounds levels. An
  out-of-bounds absolute level is refused; a `percent-v1` axis instead drops
  out-of-bounds levels and merges rounding collisions, leaving fewer levels.
- Reason: `zone-median-v2` scores the median of neighbouring points, so a partly
  sampled grid (such as 12 of 27) leaves incomplete neighbourhoods.
- The session chooses the two axes from the strategy logic before any result is
  seen, discloses them, and keeps the other parameters at baseline. This adds no
  extra pause to `desatendido`.

An explicit value in the launch instruction overrides this default. Existing
campaigns keep their persisted pins, and closed campaigns are not re-run to
apply it.

## Windows and data coverage

- `2022-01-01` is the operator's explicit choice of in-sample start.
- Coverage is still measured for the named asset, broker, terminal and build
  before creating a campaign, as required by [DATA-COVERAGE.md](DATA-COVERAGE.md).
- A measured viable start later than `2022-01-01` is a conflict to report; it
  must not be silently substituted even in `desatendido`. An earlier viable
  start does not widen the window.
- Stop and report if the declared geometry cannot be supported by available
  history.
- An OOS date range already used by a different EA is not a blocker.

## Costs

Before evaluating strategies, research the named asset's costs for the RUN's
broker and account. The cost research applies to the asset named in the launch
instruction. Propose justified variations, recording sources, date and units.
Apply only previously authorized criteria; flag any missing data. Do not adjust
costs after seeing the results.

No cost figures are part of these defaults. The sourced cost proposal is
presented for operator approval in the same single confirmation described
below; no cost figure is assumed. The declared `monte_carlo.cost_stress` fields
and rules are in [BACKTESTING §11.1](BACKTESTING.md#111-declared-monte-carlo-risk-policy-partial-slice).

## Authoring and intent confirmation

Missing strategy logic is proposed and shown complete in one confirmation
before authoring the EA, following
[AUTHOR_INTENT_CONFIRMATION.md](AUTHOR_INTENT_CONFIRMATION.md). The sourced cost
proposal and any unresolved value that genuinely needs an operator decision are
presented together in that same single confirmation message, clearly separated
so each can be approved or rejected. For an unchanged library version there is
no strategy logic to confirm, so that message presents only the costs and any
such decision. Values that existing repository rules or recommendations already
settle are chosen by the session and disclosed, not asked. After that single
message, pause again only for large risk, a native gate or a missing decision.
That confirmation grants no execution authority.

Every EA must be authorable generally: never bound to an asset, timeframe or
evaluation date range. These defaults choose evaluation scope, not hardcoded EA
limits.

## Not covered by these defaults

The session must resolve and disclose each of these at preparation; do not
invent values and do not treat an omitted value as approved. Existing
repository rules or recommendations settle values where they apply, and the
session chooses and discloses them rather than asking; only a value that
genuinely needs an operator decision goes into the single confirmation message
described above.

- **In-sample split:** `train_start_utc`, `train_end_utc`,
  `validation_start_utc` and `validation_end_utc`. The operator gave no split
  inside `2022-01-01` to `2025-10-31`; the existing campaign window validation
  still applies.
- **Campaign limits (all six required, positive, no unlimited sentinel):**
  `max_candidates`, `max_generations`, `max_optimization_passes`,
  `max_campaign_runtime_seconds`, `max_parameter_count`,
  `max_strategy_complexity_score`.
- **Mission execution budgets:** `execution_budget` fields
  `model1_dispatches`, `model4_revalidation_dispatches`,
  `true_walk_forward_model4_dispatches`, `final_oos_dispatches`,
  `drive_admissions`, `global_transient_retries` and `wall_clock_seconds`
  (finite and positive). Also resolve mission authorization values not supplied
  here: `retry_budget`, `screening_policy` (`pause`/`continue`) and
  `divergence_policy` (`needs_decision`/`reject`).
- **Prior-family policies:** `prior_family_policy` (`stop` by default;
  `allow` permits measured matches) and `prior_family_unverified_policy`
  (`stop` when absent or null; explicit `allow` is required to permit
  unverified evidence). These defaults authorize neither re-running a
  structurally matching family nor accepting unverified prior evidence; the
  `check_prior_attempts` decision remains.
- **OOS promotion policy:** `oos_promotion_policy` must be `professional` or
  `none`; never assume v4 or another value.
- **Execution profile:** `execution_profile_id` selection, including its
  captured `deposit`, currency and leverage compatibility. A conflicting
  deposit or request capital is refused.
- **Cost declarations:** all `monte_carlo.cost_stress` values remain
  per-RUN sourced proposals needing operator approval.
- **Other required pins/declarations:** the sensitivity criterion
  (`criterion: {"version": "distribution-v1"}` is required for a new campaign;
  axis percent `10` is only recommended), and the remaining
  `robustness_config` pins not listed above (axis selection and the other
  optimization settings outside [Optimization grid](#optimization-grid),
  walk-forward, Monte Carlo simulation settings). Existing repository rules
  still apply where documented.
- **Binding inputs:** `min_trades` and `staging_root`, plus the RUN's terminal
  identity and paths, have no standing value here and are supplied per RUN.
- **Large risk:** no numeric threshold is defined in these defaults; do not
  invent one. Stop and ask when risk is large.

## Closure table

At closure of every RUN, show the table printed by:

```text
./.venv/Scripts/python.exe scripts/ea_runs_summary.py --campaign-id <campaign-id>
```

Add 2–3 lines of reading; do not choose parameters from the table. The script
does not write the reading lines.
