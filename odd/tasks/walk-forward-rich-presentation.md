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

- T1 [S2-S5] writer: client-rendered classic walk-forward section in `frontend/report/final-results/presentation.mjs` (rendering lives there, not in the backend projection) + tests — commit: acbfeaed, e34cd525 (review-warning follow-up)
- T2 [S6, S2-S4] judgment day: blind dual audit of data mapping and calculations — APPROVED after 2 rounds; fix commit: 87b0aa84
- T3 [S6, S4] visual audit: Playwright, real evidence (read-only copies), desktop 1600px light/dark + mobile 390px — fixes in the final slice commit

## Log

- L1 (user, verbatim): "para el walkforward quisiera tener alguna presentacion de resultados parecida a: [WFM matrix grid] y/o [3D surface] Es posible? ademas: [StrategyQuant per-window IS/OOS table] mira: [current report screenshot] esto es lo unico que presentamos!! muy basico! datos limitados para un analisis correcto y toma de decisiones!! recuerad que todo trabajo lo ahces en work tree para no interferir con trabajos en otra sesioon.... debes auditar los datos, calculos con skill dia del juicio y utilizar las herramientas necesarias para realizar una auditoria visual"
- L2 (evidence): classic WF is fixed-parameter (`backend/src/rtb/orchestrator/driver.py:4344-4382`); per-fold persisted fields: index, from/to, net profit, PF, expected payoff, trades, max DD abs/% (`backend/src/rtb/walkforward/models.py:40-72`). No per-fold IS segment or parameters. No runs×OOS% matrix capability exists.
- L3 (user decision): chose option A only (presentation of existing data). B (reoptimizing WF) and C (WFM matrix) declined for now.
- L5 (evidence): Judgment Day severe rows JD-A-001/JD-B-002 (unlinked fold silently dropped, subset stats shown as complete) and JD-B-001 (DD % label implied worst percent drawdown; value is the percent at the maximal monetary balance drawdown). Round 1 fixed JD-B-001, regressed the unlinked case (a 3-window run rendered 4 rows); round 2 verified by both judges. Warnings (chart labels by position, missing currency, date conflicts, invalid dates, max-share denominator, weak fixtures) fixed as ordinary follow-up.
- L6 (evidence): real candidate 20261102-xauusd-h1-macd-rsi-candidate-004 rendered values match `walk_forward_results` exactly (3 folds 831.73/892.28/1219.15; total 2943.16; max share 41.42 %; CV 17.35 %; 466 inclusive days). Visual defects fixed: unreadable cumulative chart (no axes/labels), desktop table overflow, mid-word header breaks, mobile chart overflow, clipped caption.
- L4 (note): branch `feat/results-rail-analytics` (other session) also edits `final_results_report.py` (+19/-1); expect a possible minor merge conflict.
- L7 (user decision): B (per-window reoptimization), C (walk-forward matrix) and the M1 currency/deposit gap were deferred: "mm que quede como diferido/pendiente...".
