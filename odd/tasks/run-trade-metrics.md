# Run trade metrics and the "Resumen" stage

Compute, persist and expose per-run trade metrics (IS and OOS) in the backend, and show them in a new first "Resumen" stage of the final-results report (approved artboard `design/final-results-summary/04-dense-is-oos-compare.html`, main checkout, untracked).
Branch `feat/run-trade-metrics`, worktree `.worktrees/run-trade-metrics`.

## Specs

- S1 (user, summary stage): "quiero agregar una nueva etapa en el riel de etapas, al inicio!!! quiero un resumen semejante al resumen que veras en la siguiente imagen!!!" and "me gusta la opcion uno, pero quiero resumen para los resultados IS y resumen para los resultados OOS, Y LUEGO UN RESUMEN comparativo (o cual es tu sugerencia)?" → accepted design: one first rail row "Resumen" with a selector "IS revalidado · OOS final · Comparativo" (default OOS final), dense layout of artboard 04.
- S2 (user, comments on artboard 04): removed metrics — Beneficio diario medio, Beneficio mensual medio, Anual % / DD máx., Puntuación expectativa R, Calidad STR, AHPR, Canceladas / expiradas ("quitemos!!"). "Barras medias por operación": "no quitemos!!!".
- S3 (user): "podemos implementar el calculo de esta variable? si la respuesta es si, pues implementa!!" for Sharpe, Expectativa R, SQN, Z-score / probabilidad, Exposición, Barras medias por operación.
- S4 (user): "para todo lo no disponible en oos deberiamos crear el codigo para que el programa calcule y guarde esas variables!!"
- S5 (user, storage decision): "me parece que quiero lasd dos opciones... quiero igual que iss, guardar los resultados pra lo antiguo y nuevo y mostrar los resultados en la web.... lo resultados deben estar disponibles en el backend no solo en la web..."
- S6 (user, comparativo): "a que te refires con el delta? la diferencia o variacion?" → column "Diferencia (OOS − IS)", absolute difference, pp for percentages. "quitemos esta tabla y solo dejemos la tabla  donde mostramos todo!! is+oos" → one monthly table 2022→2026 with per-cell run tag, boundary marked, per-run YTD in the mixed year; runs are independent executions with their own capital, never summed silently.
- S7 (parent method decisions, from the approved artboard): Sharpe = monthly realized balance changes as % of initial capital, rf = 0, annualized ×√12; Expectativa R = mean net result per trade ÷ planned risk (strategy input InpRiskPerTrade, account currency) — unavailable when the run has no such declared risk; SQN = √min(N,100) × mean / sample stdev of per-trade net results; Z-score = Wald–Wolfowitz runs test on the ordered win/loss sequence with two-sided probability; Exposición = union of open-position intervals ÷ run window duration; Barras medias por operación = mean count of chart-period bars between entry and exit, counting only time inside the captured execution-profile trading sessions (approximate: holidays not known) — unavailable when sessions are not evidenced. Per-trade = FIFO-paired round trips from persisted deals (existing pairing helpers), net = profit + commission + swap. Missing or ambiguous inputs → unavailable with a reason, never zero. Every stored value carries a formula version and input fingerprint.

## Tasks

- T1 — S3, S7: pure API-safe analytics module computing the metric set from primitives (deals, balance points, window, capital, planned risk, sessions), with unit tests. Route: gentle-ai-worker. Commit: pending.
- T2 — S4, S5: storage — append-only migration for a derived per-backtest metrics table, repository, write when a backtest's deals are ingested, idempotent insert-only backfill for existing databases (operational and isolated sources) through the sanctioned upgrade path with verified backups. Risk: item 1. Route: gentle-ai-worker + independent verifier. Commit: pending.
- T3 — S5: API — final-results detail exposes per-run metrics (IS selected and OOS final) read from storage, compute-on-read fallback when a row is absent, with provenance; typed backend access for other consumers. Route: gentle-ai-worker. Commit: pending.
- T4 — S1, S2, S6: frontend "Resumen" stage per artboard 04 using the API metrics; monthly table IS+OOS. Route: gentle-ai-worker. Commit: pending.

## Log

- L1 (user): "quiero agregar una nueva etapa en el riel de etapas, al inicio!!! quiero un resumen semejante al resumen que veras en la siguiente imagen!!! ... maquetalo!!" → design/final-results-summary/ artboards 01–04; 04 chosen after iterations.
- L2: OOS evidence check (read-only): mission DB backend/var/missions/20261102-xauusd-h1-macd-rsi-004/research.db, oos_results.backtest_id = 20 with 164 deals (82 closing) 2025-11-03 → 2026-10-30; IS revalidated backtests have ~770 deals. Per-trade OOS metrics are derivable from persisted deals.
- L3 (user): S5 storage decision (persist for old and new, expose in backend and web).
