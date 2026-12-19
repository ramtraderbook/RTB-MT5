# Configuration ownership

- [terminals.yaml](terminals.yaml) is the terminal registry. The API, doctor, MCP and orchestrator accept it as a registry path; `rtb.registry.loader` validates its schema. Entries contain only `id`, `path` and `mode`; the loader fails closed on any credential-shaped field (`login`, `password`, `server`, ...) and on any unknown `mode`. The file currently declares four terminals; consult it for their identities and modes.
- [final-results-sources.json](final-results-sources.json) declares final-results sources. The API, development launcher and read-only family search-cost aggregation use `rtb.final_results_sources` to load and validate it. The family aggregation reports a declared `api` source as unverified when no operational database path is supplied, while ordinary non-family loading keeps requiring that path.
- `active-research.json` is a per-machine, next-start binding, created by explicit binding rather than shipped as a required file. The research MCP reads it; the development launcher and API binding workflow can update it.
- Top-level `strategy-*.json` files are research strategy declarations; `scripts/research_boundary.mjs` recognizes those paths. The `research-*` directories contain source, design, pipeline or preparation material for individual research work; their files are supplied explicitly to the relevant workflows rather than being a global policy.
- [archive/](archive/) holds finished campaign declarations as historical inputs, not current templates.

For pipeline policy and operator authority, see [CLAUDE.md](../CLAUDE.md) and [Backtesting](../docs/BACKTESTING.md). The executable schemas and validators remain authoritative for configuration shape.

## Terminal preparation: promotion policy

For every new terminal mission, use both `zone-median-v2` snippets by default
unless the operator explicitly chooses legacy v1. Resume existing campaigns
with their persisted pins unchanged. For the default, merge the fields from
[the campaign/bundle snippet](templates/campaign-zone-median-v2.json) into
`campaign.robustness_config.optimization`, and those from
[the drive snippet](templates/pipeline-zone-median-v2.json) into the pipeline's
`optimization`. These are partial JSON fragments, not runnable configurations:
retain and supply all other operator-authorized values in both documents. The
rule uses radius `"0.5"`; remove any nonzero v1-only `promotion_plateau_epsilon`
and `promotion_minimum_neighbours`. Match all other pinned robustness sections,
not just these fields. The unattended runner's `--config` takes the prepared
mission manifest; the orchestrator drive's `--config` takes the completed
pipeline file. These are different files.

If preflight refuses a mismatch, inspect the campaign's persisted robustness pin
and compare it with the completed pipeline, then prepare a pipeline that
canonicalizes identically to that pin and retry only under existing authority.
The pin is write-once: do not edit historical evidence or change it to v2.
If v2 is desired but the existing pin is v1, a new campaign with the required
operator decisions is needed; do not silently repin. Omitted rules on both sides
retain legacy v1 behavior.

## Walk-forward fold geometry

Doctor professional capture and profile preparation, and compact unattended
mission preparation, validate the campaign and pipeline together before opening
storage. The in-sample window divided by `walk_forward.n_folds`, rounded down,
must meet `walk_forward.min_fold_days`. A refusal reports the window, fold
count, computed length and minimum; adjust the declared configuration explicitly.
The driver reads the persisted campaign through a read-only connection and
checks it before journal pruning or a migration-capable connection. If the
campaign window cannot be read from the existing schema, the driver falls back
to checking after connection; that connection can apply pending migrations.

## Robustness recommendations and sensitivity criterion

`GET /walk-forward-policy` recommends the classic walk-forward thresholds from
timeframe and in-sample geometry only: 0.60 minimum profitable fold fraction and
maximum fold profit share 50% (65%/60% for 2/3 folds, never stricter than the
previous table), aligned to the TradeStation walk-forward defaults from four folds
on (no run carrying 50% or more of profit, at least 50% of runs profitable). The
optional true walk-forward recommendation stays at 0.75 profitable windows and 0.50
maximum share. Recommendations are advisory; each campaign's persisted pin is
authoritative and historical pins are unchanged.

Every new campaign declares the `distribution-v1` sensitivity criterion, whose
default `min_profitable_neighbor_fraction` is 0.80 (neighbourhood tools warn below
about 75%); new mission templates should omit the legacy `min_robust_point_fraction`
pin rather than declaring 1.0. Existing campaign pins keep their stored thresholds.

## Execution fidelity funnel

The current professional pipeline declares the closed `funnel-v1`
`execution_fidelity` policy:

```json
{
  "schema_version": 1,
  "name": "funnel-v1",
  "exploration": {"model": 1, "evidence": "selection-only"},
  "robustness": {"model": 1, "evidence": "selection-only"},
  "decisive": {
    "model": 4,
    "evidence": "decisive-attested",
    "shortlist_size": 2
  },
  "final_oos": {"model": 4, "evidence": "decisive-attested"},
  "calibration": {
    "minimum_observations": 10,
    "minimum_first_choice_pass_rate": 0.7
  }
}
```

Set `optimization.promotion_shortlist_k` to `2`. Model 1 evidence can
select parameters and run robustness but cannot satisfy a decisive approval
gate. The ordered two-member shortlist is frozen before Model 4 results exist.
Model 4 tries the first member and, only after a failure, the predeclared second;
every attempt remains charged to search cost. The accepted execution also
supplies causal evidence. If both fail, the candidate is rejected without OOS.
Final OOS remains attested Model 4.

`rtb.fidelity.parse_execution_fidelity()` accepts only the exact canonical
policy represented by `ExecutionFidelityPolicy`; any changed Model, shortlist,
or calibration value fails closed. The constructor pins the tuple
`(1, "funnel-v1", 1, 1, 4, 2, 10, 0.70)`; this mirrors executable policy
authority rather than a separately maintained count. Calibration is
observational. Its observation
minimum and first-choice pass-rate threshold live inside that closed policy, not
in an adjustable tuning section. A failing calibration reports
`REVIEW_REQUIRED`; it never changes the shortlist or approval rules
automatically.
