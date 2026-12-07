# Walk-forward rich presentation (scope A)

Presentation-only upgrade of the classic walk-forward section of the final-results report.
No new measurement, no schema change, no reoptimization: render only what `walk_forward_results` already persists.

## Specs

- S1. Scope chosen by the user: "A · Presentación rica de lo que ya hay" — "Tabla por ventana (trades, PF, expectativa, DD $/%, días), gráficos y métricas de consistencia. Sin medir nada nuevo. Worktree + juicio + auditoría visual con Playwright."
- S2. Per-window table for the classic walk-forward, one row per persisted fold, with: window number, date range (from → to), days in window, trade count, net profit, profit factor, expected payoff (expectativa), max drawdown absolute ($) and percent (%). Values come only from persisted `fold_metrics_json` / `fold_windows_json`; a missing value is shown as unavailable, never as zero. Days are derived from the persisted window dates, with the inclusive/exclusive convention stated in code and tested.
- S3. Consistency metrics computed from the persisted folds (deterministic, unit-tested): the already shown "Fracción rentable" and "Mayor aporte de una ventana" must keep matching their persisted values; add total net profit across windows, worst window net profit, best window net profit, and dispersion of window net profit (coefficient of variation, unavailable when the mean is ≤ 0 or fewer than 2 windows), plus total trades. No new pass/fail gate and no recomputed verdict: the persisted pass/verdict stays the only "Resultado".
- S4. Charts (server-rendered, no new JS dependency): per-window net profit bars with sign colouring (positive/negative) and a cumulative net profit line across windows. Must remain readable in the existing dark report theme and on mobile width.
- S5. Must be explicit that this walk-forward uses fixed parameters (no per-window reoptimization), so no IS/OOS pairing or parameter stability is shown; "Walk-forward con reoptimización" stays "Sin registro disponible" when absent. Never fabricate IS columns or parameters.
- S6. Process requirements from the user: "todo trabajo lo ahces en work tree para no interferir con trabajos en otra sesioon.... debes auditar los datos, calculos con skill dia del juicio y utilizar las herramientas necesarias para realizar una auditoria visual".

## Tasks

- T1 [S2-S5] writer: extend `backend/src/rtb/storage/final_results_report.py` classic walk-forward rendering + tests — commit: pending
- T2 [S6, S2-S4] judgment day: blind dual audit of data mapping and calculations — commit: n/a (fixes in T1 follow-up commit)
- T3 [S6, S4] visual audit: Playwright screenshots desktop + mobile against a read-only copy of real evidence — commit: n/a

## Log

- L1 (user, verbatim): "para el walkforward quisiera tener alguna presentacion de resultados parecida a: [WFM matrix grid] y/o [3D surface] Es posible? ademas: [StrategyQuant per-window IS/OOS table] mira: [current report screenshot] esto es lo unico que presentamos!! muy basico! datos limitados para un analisis correcto y toma de decisiones!! recuerad que todo trabajo lo ahces en work tree para no interferir con trabajos en otra sesioon.... debes auditar los datos, calculos con skill dia del juicio y utilizar las herramientas necesarias para realizar una auditoria visual"
- L2 (evidence): classic WF is fixed-parameter (`backend/src/rtb/orchestrator/driver.py:4344-4382`); per-fold persisted fields: index, from/to, net profit, PF, expected payoff, trades, max DD abs/% (`backend/src/rtb/walkforward/models.py:40-72`). No per-fold IS segment or parameters. No runs×OOS% matrix capability exists.
- L3 (user decision): chose option A only (presentation of existing data). B (reoptimizing WF) and C (WFM matrix) declined for now.
- L4 (note): branch `feat/results-rail-analytics` (other session) also edits `final_results_report.py` (+19/-1); expect a possible minor merge conflict.
