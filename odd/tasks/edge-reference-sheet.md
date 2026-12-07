# Edge reference sheet

Per-strategy reference numbers (sensitivity Original/Median/% and an SQX-style Monte Carlo
confidence table) derived read-only from already-persisted evidence, shown in the
final-results report, so a future demo/real comparison has fixed reference values.
Branch `feat/edge-reference-sheet`, worktree `.worktrees/edge-reference-sheet`.

## Specs

- S1. The pipeline stays exactly as it is: no new stage, gate, verdict change, MT5 run or backtest. The user said: "nuestra pioridad es el pipeline que tenemos... y tener todo listo, la data lista para en el futuro poder comparar con los rsultados de oeprativa real/demo".
- S2. Sensitivity in SQX "System Parameter Permutation" style: a table with columns Original (the baseline point `sensitivity:0`), Median (of the neighbour points) and % (Original vs Median), with rows Net profit, Max DD %, Ret/DD, Avg. trade (expectancy), Payout ratio (avg win / avg loss), Stagnation, SQN, Stability (R² of the balance curve), trade count. Derived only from persisted sensitivity points and their persisted deals.
- S3. Monte Carlo in SQX "Monte Carlo trades manipulation" style: one row "Original" plus rows per confidence level 50, 60, 70, 80, 90, 92, 95, 97, 98, 99, 100 %, with columns Net profit, Max DD %, Profit factor, Stagnation, Winning percent, Ret/DD ratio, SQN score, Avg. trade, Max consecutive losses, Payout ratio, Expectancy, Max loss. Each column at level c is the value that c% of simulations meet or beat (adverse side: higher DD/stagnation/streak, lower profit/PF/etc.). Values come from a read-only, deterministic recomputation of the persisted Monte Carlo run (same seed, frozen config and the `sensitivity:0` deals) and must match the persisted aggregates (e.g. dd p50/p80/p90/p95, profit p10/p50/p90, losing-streak p50/p90/max) where those overlap. The table states the simulation methods used and the simulation count, like SQX "Simulation methods used".
- S4. Stagnation of shuffled simulations is measured in trades (deal timestamps are not available in the P&L series); only the Original row may also show days. Units are always labelled. Unavailable values are shown as unavailable, never zero.
- S5. Equity band chart: the Original balance curve over percentile bands of the simulated curves (not 1,000 overlaid lines).
- S6. Presentation lives in `/api/reports/final-results.html` (frontend/report/final-results/), inside the existing sensitivity and Monte Carlo stages of the left stage rail; no new page. The user said: "debes presentar obviamente no en la página de informe de resultados... la página donde agregamos el Riel nuevo a la izquierda hacia abajo".
- S7. The reference values are a pure deterministic function of write-once evidence, so they are fixed and reproducible for the future demo/real comparison. No schema migration (it would trigger upgrades of every isolated database on the next launcher restart and interfere with other sessions).
- S8. Descriptive only: these values never act as a gate, never change approval/rejection and never authorize OOS spend or export.

## Tasks

- [x] T1 S3-S5,S7-S8 backend: shared trade-metric helpers (SQN, balance-curve R², payout ratio, stagnation in trades, max consecutive losses) + read-only Monte Carlo confidence table and band computation, with tests. Commit: bb9c8493 (`analytics/series_metrics.py` `trade_metrics`; `robustness/reference.py` `build_monte_carlo_reference`, `load_monte_carlo_reference(conn, *, campaign_row_id, candidate_row_id)`; exact aggregate match else unavailable; 349 tests + ruff green). Slice boundary: T1 alone, 575 lines.
- [x] T2 S2,S4,S7-S8 backend: sensitivity Original/Median/% table from persisted points and deals, with tests. Commit: see T2 commit on branch (`sensitivity/reference.py` `load_sensitivity_reference(conn, *, campaign_row_id, candidate_row_id)`; percent = 100 × median / original, unavailable when original not strictly positive/finite; DD% fallback only with evidenced capital; 10 + 329 tests + ruff green).
- [x] T3 S2-S8 API: `GET /final-results-report/sources/{source_id}/{candidate_id}/edge-reference` in new `api/routes/edge_reference.py` (app.py +2 lines); 3 API tests + 173 final-results/permissions tests + ruff green. Commit: see T3 commit.
- [x] T4 S2-S6 UI: `final-results/edge-reference.mjs|.css` mounted in the sensitivity and Monte Carlo stage panels (page.js +2, index.html +1, assets allowlisted in `api/final_results_report.py`); full final-results vitest gate 670 passed / 8 skipped (Playwright Chromium absent), backend 170 passed, ruff, lint and build green. Commit: see T4 commit.

Deferred by the user: joint multi-parameter SPP for approved strategies and Monte Carlo "retest methods" (both need many MT5 backtests); automatic demo/real comparison in the System B audit (later, once there is enough live/demo operation).

## Log

- L1 (user, 2026-12-06): "Me parece que acepto todo lo que está en el paso 1 y paso 2. El paso 3 ... pendiente or diferente ... todos estos resultados ... debes presentar ... la página donde agregamos el Riel nuevo a la izquierda hacia abajo. Es la página donde agregamos el resumen del backtesting nuevo" — plus 8 SQX Monte Carlo screenshots (trades manipulation table 50-100% with Original row, columns Max DD %, Profit factor, Stagnation, Winning percent, Ret/DD, SQN, Avg. trade, Max consecutive losses, Payout ratio, Expectancy, Max loss; equity paths chart; retest methods).
- L2 (user): "nuestra pioridad es el pipeline que tenemos... y tener todo listo, la data lista para en el futuro poder comparar con los rsultados de oeprativa real/demo".
- L3 (user): "aprobado a trabajar!!!! no interfiereas con las otras sesiones!! trabaja en worktree" — approved: unchanged pipeline, reference sheet (sensitivity + Monte Carlo SQX-style) stored/visible in final-results page; demo/real automatic comparison later.
- L5 (coordinator decision): S2 percent column is `median_as_percent_of_original` = 100 × Median / Original, same direction as distribution-v1 `min_median_retention`.
- L4 (coordinator): another session is editing final-results page in `.worktrees/resumen-polish` (branch fix/resumen-presentation, Resumen stage). T4 keeps new code in separate modules and a minimal hook into page.js to limit merge conflicts.
- L6 (user, 2026-12-06): "mira tu que todo tenga una presentcion adecuada, bonita, profesional, ordenada... con los colores adecuados.... y calro, que los datos esten entendibles y correctos... las tablas con el ocrrecto formato.... luego de corregir lanzaras el dia del juicio!!" — T4 reopened after a real-data review (pilot 006): panels moved inside stage cards, page tokens/colours, number formats, integer adverse quantiles at the source (discrete method), 95 % accent, sensitivity column fit, half-integer medians, chart axes/legend, scroll cue. Verified by screenshots in Claro/Oscuro; vitest 674 passed / 8 skipped, backend 135 passed, ruff, lint, build green.
