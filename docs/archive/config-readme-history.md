# Config README at 1.0.0 (2026-11-30)

Historical copy. Relative links resolve from `config/`, not from this folder.

# config

Terminal registry configuration. `terminals.yaml` declares 4 terminal
entries: `research_01`, `research_02` (mode `research`) and
`darwinex_demo`, `darwinex_real` (mode `audit_readonly`). Loaded and
validated by `rtb.registry.loader.load_registry()` — see
`backend/src/rtb/registry/`.

Configs in this directory hold only `id`, `path`, `mode`. Credentials
are never stored here — see spec `terminal-registry`, requirement
"Config Schema Excludes Credentials". The registry loader fails closed
on any credential-shaped field (`login`, `password`, `server`, ...) and
on any unrecognized `mode` value.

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
