# Family search cost: deflated Sharpe with the strategy-family trial total

Status: implemented in commit c1778bd3; pending independent verification (auth unavailable) (branch `feat/align-robustness-gates`). Delivery shape deferred; unpublished.

## Specs

### S1

acepto: Qué propongo.
 1. Identificar la familia: misma entrada de biblioteca (strategy-20261215-...-sd-zone-fvg-bos-002) y mismo activo, timeframe e IS.
 2. Sumar las pruebas de todas las versiones de esa familia, más las de la campaña actual.
 3. Con ese total calcular el Sharpe deflactado y mostrarlo en el reporte, junto al de la campaña sola.
no corrompas elprograma, no hagas cosas irreales o poco funcionales. no quiero ser demasiado estricto o permisivos con los filtros.. todo cuestion normal, igual o semejante de otros repositorios de referencia!!!

### S2 — Informational only

The family deflated-Sharpe figure is informational. It is never a gate. It
never changes any verdict, candidate state, OOS decision, promotion
`search_cost` input or persisted decision evidence.

### S3 — Family definition

The family is every campaign in the read-only source registry whose
`library_strategy_id` (strategy-library entry, e.g.
`strategy-20261215-eurusd-m15-sd-zone-fvg-bos-002`, spanning authored
revisions/versions) is equal, AND whose symbol is equal, AND whose timeframe is
equal, AND whose in-sample (train/evaluation) window is equal to the current
campaign's.

### S4 — Sum of trials

Sum the trial counts (the same trial-count notion `funnel_search_cost` exposes
as `trial_count`) of every campaign in the family across the read-only sources,
plus the current campaign. Each mission has an isolated DB; other DBs are read
through the existing read-only source registry (`config/final-results-sources.json`,
`rtb/final_results_sources.py`, the cross-source machinery used by
`check_prior_attempts`). Do not invent a new discovery mechanism. Count each
campaign once, even when two sources hold copies with the same public campaign
id: dedupe by campaign public id. An unreadable or unverified source means the
family figure is "unavailable" or "partial (N sources unverified)". It is NEVER
counted as zero.

### S5 — Deflated Sharpe with the family total

Use the SAME deflated Sharpe function the existing `search_cost` /
`funnel_search_cost` uses. Do not write a new formula. Show the family figure
in the report next to the campaign-only figure, with both trial counts and the
approximate-evidence caveat.

### S6 — No breakage

- No schema change unless strictly unavoidable. Compute at report/projection
  time, read-only. If a migration seems needed, STOP and report.
- Existing outputs keep their fields; add new fields only.
- Respect the API import boundary (`backend/tests/test_permissions.py`).

## Tasks

- [x] T1 — Implement S1-S6: map the existing search-cost machinery, test-first
  family trial summation and deflated Sharpe, render it beside the campaign-only
  figure in report + API projection + final-results page, document it, and run
  the focused checks plus the read-only real-family check. Implemented in commit
  c1778bd3; pending independent verification (auth unavailable); slice boundary
  tracked in L6 (delivery shape deferred, unpublished).

## Log

- L1 — S1 verbatim:

  acepto: Qué propongo.
   1. Identificar la familia: misma entrada de biblioteca (strategy-20261215-...-sd-zone-fvg-bos-002) y mismo activo, timeframe e IS.
   2. Sumar las pruebas de todas las versiones de esa familia, más las de la campaña actual.
   3. Con ese total calcular el Sharpe deflactado y mostrarlo en el reporte, junto al de la campaña sola.
  no corrompas elprograma, no hagas cosas irreales o poco funcionales. no quiero ser demasiado estricto o permisivos con los filtros.. todo cuestion normal, igual o semejante de otros repositorios de referencia!!!

- L2 — Exploration map (existing machinery reused, no new storage/migration):
  - Campaign-only deflated Sharpe: `rtb.analytics.sharpe.deflated_sharpe_ratio`
    (`analytics/sharpe.py`) is the single formula. `rtb.reporting.search_cost`
    (`search_cost_of`, `search_cost_of_net_results`) wraps it over per-trade NET
    results (`search_cost_of(analysis, trial_count=...)`). `reporting/sink.py`
    builds the campaign payload and metric sidecar (`search_cost`,
    `funnel_search_cost`); `reporting/html.py` renders the backtest page payload
    and the funnel paragraph; `reporting/index_page.py` + `reports_root.py`
    expose the sidecar readers; `api/routes/reports.py` + `api/models.py`
    (`ReportResponse`) expose `search_cost` / `funnel_search_cost`;
    `api/routes/final_results.py` + `storage/final_results_report.py` project the
    standalone final-results detail and its optimization journey row;
    `frontend/report/final-results/presentation.mjs` renders the search-cost
    section; `reporting/html_approval.py` + `frontend/report/approval/page.js`
    show the approval page search cost; `reporting/cli.py` prints the terminal
    search-cost block.
  - Trial-count notion: `StagedOptimizationRepository.funnel_search_cost(candidate_id)`
    (`storage/evidence.py`) sums authenticated selection dispatches
    (`screening_model1_m1_ohlc` + `winner_revalidation_model4`, optional
    `wfo_selection_model4`); its `trial_count` is what
    `docs/BACKTESTING.md` documents as `funnel_search_cost`. Unavailable evidence
    returns `trial_count: None` with a reason (never zero). The report's older
    campaign-only `trial_count` comes from attempt-memory structural family
    memory via the driver.
  - Campaign -> library entry: persisted evidence in isolated DBs uses one of
    `authored_revision_bindings.library_strategy_id` (campaign row id),
    `strategy_library_evaluation_links` -> `strategy_library_versions.library_strategy_id`
    (reused library versions, campaign row id), or
    `strategy_library_registration_pending.library_strategy_id` (campaign public
    id). Symbol/timeframe live in `campaigns.spec_json`; IS window in
    `campaigns.train_start_utc/train_end_utc` and
    `validation_start_utc/validation_end_utc`.
  - Cross-source discovery: `rtb.final_results_sources.load_final_results_sources`
    reads `config/final-results-sources.json` (manual `sources` plus bounded
    `discovery_roots`; `rtb.flow.prior_sources` uses the same registry helpers
    for `check_prior_attempts`). `rtb.api.routes.final_results._report_sources`
    already enumerates it for the API; per-source reads use `mode=ro` +
    `PRAGMA query_only=ON`. `rtb.final_results_sources` now also exposes
    `load_family_registry_sources` (skips opening an `api` source when no
    operational DB path is supplied to the report sink),
    `unresolved_operational_sources` (reports that skipped declared source as
    unverified, never as complete coverage) and `unverified_discovery_roots`
    (missing roots are reported, not silently treated as zero).
  - Read-only real family (S1): the eight `backend/var/missions/*eurusd-m15-sd-zone-fvg-bos*`
    DBs all bind `strategy-20261215-eurusd-m15-sd-zone-fvg-bos-002` except the
    `-001` library entry; v3/v31/v32 report complete funnel trials (14 each), while
    002/v2/v4/v5 report unavailable funnel evidence. No schema change was needed.

- L3 — Test-first evidence: `backend/tests/test_family_search_cost.py` created
  first and observed RED (10 failing tests, NotImplementedError) against the
  planned public API; GREEN after implementing the read-only aggregation,
  deflated payload, reporting sidecar/HTML/index rendering, report-listing API
  field, and final-results API attachment. Frontend family rendering test added
  to `frontend/report/final-results/optimization-grid.test.mjs` and observed
  failing before `presentation.mjs` rendering was added, then passing. Preserve:
  campaign-only `search_cost`, `significance`, funnel payload and existing API
  response fields stay byte-identical (captured-archive contract test updated only
  to admit the additive `family_search_cost` key).

- L4 — Read-only real check on the sd-zone EURUSD M15 family through a temporary
  system-temp registry over the eight `backend/var/missions/*eurusd-m15-sd-zone-fvg-bos*`
  DBs (none migrated or written): library `strategy-20261215-eurusd-m15-sd-zone-fvg-bos-002`,
  EURUSD/M15, IS 2022-01-01..2025-10-31 (validation 2024-11-01..2025-10-31).
  Family status `partial`: 7 family campaigns, 3 measured (v3/v31/v32 = 14 trials
  each, total 42), 4 without a verified funnel trial count (002/v2/v4/v5); 0
  unverified sources. v5 campaign trial count unavailable (funnel revalidation
  evidence is unavailable); the `-001` library campaign is excluded as a
  different family entry. Over v5's best persisted backtest (id 6, net 592.08,
  88 trades): undeflated confidence 0.8094, family-total (42) selection bar
  0.2368, family deflated confidence 0.0844, Sharpe/trade 0.0921, approximate
  true; the same value as `search_cost_of_net_results(nets, trial_count=42)`.
  Campaign-only funnel count is unavailable, so no campaign-only deflated figure
  is fabricated (the existing campaign-only default block reports `uncharged`,
  undeflated 0.8094, deflated null).


- L5 — Review finding resolved: an unresolved declared `api` source was skipped
  silently by the family loader, which could label incomplete coverage
  `complete`. `rtb.final_results_sources.unresolved_operational_sources` now
  reports every declared `api` source when no operational database path is
  supplied, and `load_family_sources` returns those entries in its unverified
  set (the source is still not opened at a fabricated path). Ordinary
  `load_final_results_sources` loading is unchanged and still requires the
  operational path for an `api` entry. No schema change, no migration, no commits.
  - RED: added public-surface test
    `test_declared_operational_source_without_path_is_unverified_not_complete`
    (registry with `api` + isolated source, unresolved path => partial with 1
    unverified; supplied path => resolved and complete) and preserve test
    `test_ordinary_loader_keeps_requiring_an_operational_path_for_api_source`.
    Command: `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_family_search_cost.py::test_declared_operational_source_without_path_is_unverified_not_complete backend/tests/test_final_results_sources.py::test_ordinary_loader_keeps_requiring_an_operational_path_for_api_source`
    -> 1 failed, 1 passed (family test failed `assert len(unverified) == 1`
    with `0 == 1`; preserve test passed). A first implementation attempt then
    failed the resolved-path branch (`resolved_unverified` still had the api
    entry); fixed `unresolved_operational_sources` to accept/check
    `api_db_path`.
  - GREEN: `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_family_search_cost.py backend/tests/test_final_results_sources.py`
    -> 19 passed.
  - PRESERVE: `test_ordinary_loader_keeps_requiring_an_operational_path_for_api_source`
    passed both before and after (ordinary loading resolves `api` when given a
    path and still raises `operational database path is unknown` when None).
  - Ruff: `./.venv/Scripts/python.exe -m ruff check backend/src/rtb/final_results_sources.py backend/src/rtb/analytics/family_search_cost.py backend/tests/test_family_search_cost.py backend/tests/test_final_results_sources.py`
    -> All checks passed!
  - Docs consistent: `docs/BACKTESTING.md` and `config/README.md` state that an
    unresolved declared `api` source is unverified (partial, never complete) and
    that ordinary non-family loading is unchanged. Fixed the earlier
    misspelling of `irreales` in S1 and L1 of this task document.
  - Independent verifier unavailable (expired auth), as reported by the parent;
    this round records writer-run focused checks only.

- L6 — Slice boundary and tracking (docs-only update; no code or git edits):
  implementation commit `c1778bd3`, 19 files, +2064/-16: one oversized integrated
  behavior slice including tests; delivery shape deferred, unpublished. No
  independent verification yet (auth unavailable). Parent confirmed focused
  backend run `19 passed` with 1 Starlette deprecation warning, `npx vitest run
  report` 1330 passed, and `git diff --cached --check` passed. This turn updates
  only `odd/tasks/family-search-cost.md`; no code or git edits and no commit.
  Docs-only RED/GREEN exception applies: no executable behavior changed, so
  RED/GREEN test evidence is not applicable; the tracking document itself is the
  only check (header, tasks and L6 updated consistently).
