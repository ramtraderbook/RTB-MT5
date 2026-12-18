# Align robustness gates with reference

New-campaign classic walk-forward recommendations use 0.60 profitable fold fraction and max-share 0.50 from four folds on (0.65/0.60 for 2/3 folds, never stricter than the previous table). The sensitivity distribution-v1 default stays 0.80 and templates stop pinning the legacy 1.0 floor. Existing pins and verdicts are unchanged.

## Specs

- S1 (user, verbatim): "implementa: - alinear el walk-forward con la referencia (concentración ≤ 50%, ventanas rentables ≥ 50–60%) y la sensibilidad con un piso de ~75% de vecinos robustos;".
- S2 (user decision, 2026-12-18): for the profitable fold fraction, choice "0.60 (recomendado)".
- S3: maximum single-fold profit concentration ≤ 0.50 from four folds on; 2/3 folds keep 0.65/0.60 so the recommendation is never stricter than the previous table.
- S4: sensitivity floor ~75% → keep `distribution-v1` default 0.80 (equivalent verdicts on 7-point grids); templates stop pinning 1.0.
- S5: existing campaigns and pins are unchanged; recommendations are advisory and persisted campaign pins/thresholds drive their verdicts.
- S6 (references): TradeStation walk-forward optimization defaults (no run ≥50% of profit; ≥50% of runs profitable); neighbourhood-distribution tools warn below ~75% profitable neighbours.

## Tasks

- T1: implement classic walk-forward recommendation 0.60 fraction and max-share table `{2: 0.65, 3: 0.60, 4: 0.50, 5: 0.50, 6: 0.50}` while keeping true walk-forward 0.75/0.50; update tests (RED→GREEN), docs (BACKTESTING.md, SENSITIVITY-ANALYSIS.md, config/README.md) and frontend copy; verify no historical verdict path reads `policy.py`; report where persisted mission files get `min_robust_point_fraction = 1`.

## Log

- L1 (user, verbatim): "implementa: - alinear el walk-forward con la referencia (concentración ≤ 50%, ventanas rentables ≥ 50–60%) y la sensibilidad con un piso de ~75% de vecinos robustos;" User decision 2026-12-18 for the profitable fold fraction: choice "0.60 (recomendado)".
- L2 (mapping facts): program defaults are `walkforward/config.py` 0.60 min profitable fraction and 0.65 max share; `walkforward/policy.py` classic recommendation used 0.66 fraction and max-share table `{2: 0.65, 3: 0.60, 4: 0.50, 5: 0.45, 6: 0.40}` (true-WF recommendation 0.75/0.50); sensitivity `distribution-v1` default is 0.80 and legacy `min_robust_point_fraction` default is 0.70. The only `rtb.walkforward.policy` consumers are the read-only `GET /walk-forward-policy` route, frontend policy display and tests; no historical verdict, report or persisted-replay path re-reads it.
- L3 (scope decision): no edit-surface expansion and no new criterion version. Change only the classic recommendation to 0.60/0.50 for folds 2..6 (true walk-forward stays 0.75/0.50); keep `walkforward/config.py`, `sensitivity/config.py`, `sensitivity/profile_config.py` and `distribution-v1` unchanged; `config/templates` contains no sensitivity or walk-forward threshold pins; persisted campaign files under `config/` stay untouched; update tests, docs/BACKTESTING.md, docs/SENSITIVITY-ANALYSIS.md, config/README.md and frontend copy.
- L4 (review fix): the uniform 0.50 cap made 2 and 3 folds stricter than before (0.65→0.50, 0.60→0.50; with two equal profitable folds max share is already 0.50, so the cap passes only at exact equality), violating the user constraint "ni más exigente ni permisivo"; the TradeStation no-run-≥50% default assumes many runs. Final classic table is `{2: 0.65, 3: 0.60, 4: 0.50, 5: 0.50, 6: 0.50}`: never stricter than the previous `{2: 0.65, 3: 0.60, 4: 0.50, 5: 0.45, 6: 0.40}`, aligned to 0.50 from four folds on; fraction stays 0.60. Added even-split feasibility and non-regression tests; docs/README/frontend say "50% (65%/60% for 2/3 folds)".
