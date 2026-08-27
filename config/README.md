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

Professional pipeline profiles may opt into the closed `funnel-v1`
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
select parameters but cannot satisfy a decisive approval gate. The first
surviving shortlist member is revalidated under attested Model 4; that same
execution supplies causal evidence. Final OOS remains attested Model 4.

Calibration is observational. After ten completed ideas, a first-choice pass
rate below 70% reports `REVIEW_REQUIRED`; it never changes the shortlist or
approval rules automatically.
