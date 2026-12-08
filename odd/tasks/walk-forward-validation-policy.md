# Walk-forward validation policy

Implements the three approved steps: a per-timeframe classic walk-forward policy, the real
funnel trial count behind deflated significance (visible evidence, not a gate), and a true
walk-forward stage reachable under funnel-v1 for M15-H1. Historical pins are never repinned.

## Specs

S1 (step 1, verbatim from the approved proposal):
"Paso 1, ya, sin código (plantilla de misiones):
  - Ventanas: 6 en M15, 5 en M30 y H1, 3 en H4.
  - Duración mínima de ventana: 230 días en vez de 365.
  - Ventanas rentables exigidas: 0.66 (como mucho un tercio perdedoras).
  - Concentración máxima en una ventana: 0.60 con 3 ventanas, 0.45 con 5, 0.40 con 6.
  - Mínimo de trades por ventana: dejalo en 10 por ahora y subilo a 25 recién cuando decidas qué pasa con los que no llegan."
Analysis notes behind S1 (verbatim): "`n_folds` | 3 | `clamp(trades_IS_base // 50, 3, 6)`" was superseded by the per-timeframe rule above; "`max_fold_profit_share` | 0.65 | escalado: 0.60 / 0.50 / 0.45 / 0.40 para k=3/4/5/6".
Because mission configs are written per mission (bundle.json / config/pipeline.json), the "template" is implemented as a shared, deterministic policy resolver keyed only by timeframe and in-sample geometry (never by candidate metrics), exposed to the API/frontend creation form and the operator protocol. Explicit configs stay accepted.

S2 (step 2, verbatim): "Paso 2, código chico: que la optimización registre cuántas combinaciones probó, y mostrar la significancia deflactada con ese número real. Primero como dato visible; como gate solo si lo aprobás."
Constraint (CLAUDE.md, verbatim): "Deflated Sharpe and its trial count are approximate search-cost evidence, never a gate." No gate is added.

S3 (step 3, verbatim): "Paso 3, código grande: activar el true walk-forward en `funnel-v1` para M15–H1, con 4 ventanas (545 días de entrenamiento, 182 de validación). H4 y D1 quedan afuera hasta tener más historia."
Earlier detail (verbatim): "Si se activa (M15–H1): `ANCHORED`, `train_days=545`, `validation_days=182`, `step_days=182`, `n_windows=4`." and "Gate sugerido: al menos 3 de 4 ventanas rentables, share ≤ 0.50, neto encadenado > 0."
Activation is opt-in per new campaign through its write-once true walk-forward pin; existing campaigns (all pins `n_windows=1`) keep their current behavior.

S4 (frontend, verbatim from L1): "recuerda que tambien debemos modificar el frontend seegun lo que correponda y auditar visualmente"

S5 (docs, verbatim from L1): "y si tienes que actualizar documentacion pues lo haces"

S6 (review, verbatim from L1): "recuerda auditar con skil dia del jucio lo que correponda"

## Tasks

T1 [S1] Backend classic walk-forward policy resolver + API exposure + tests. Route: gentle-ai-worker. Commit: e6faea7e
T2 [S1,S4] Frontend creation form applies the per-timeframe policy defaults + tests. Route: gentle-ai-worker. Commit: 20c80210
T3 [S2] Record real funnel trial count and feed deflated significance (reports/API, visible only) + tests. Route: gentle-ai-worker. Commit: 4d3b6baa
T4 [S2,S4] Frontend shows trial count and deflated significance next to undeflated figures + tests. Route: gentle-ai-worker. Commit: 9a21e640
T5 [S3] True walk-forward stage under funnel-v1 (opt-in pin, M15-H1 policy, gate before final OOS) + tests. Risk: items 3, 6. Route: gentle-ai-worker. Commit: 9be982b1, 8ee9e3fc, 5739ef77 (JD fixes)
T6 [S3,S4] Frontend shows true walk-forward pin/result for funnel campaigns + tests. Route: gentle-ai-worker. Commit: 6e6b2fc5
T7 [S5] Docs: CLAUDE.md, docs/BACKTESTING.md, openspec specs. Route: gentle-ai-worker. Commit: 9be43b82
T8 [S6] Judgment day on T3 and T5. Route: jd-judge-a/b. Result: 10 severe rows (JD-A-001..008, JD-B-001, JD-B-002); round 1 fixed 8, round 2 fixed 2 fix-line regressions; all verified by both judges. Warnings left informational: JD-A-009..012, JD-B-003..008.
T9 [S4] Visual audit of changed frontend views (playwright). Route: parent/verify. Result: /create-campaign H1 and H4 recommendations applied correctly; candidate dossier shows funnel grid trial count and unavailable reason; no page errors. No candidate with TWF evidence exists yet to view.

## Log

L1 (user, verbatim): "si dale acepto!! implementa los 3 pasos!!! recuerda auditar con skil dia del jucio lo que correponda.... recuerda que tambien debemos modificar el frontend seegun lo que correponda y auditar visualmente... y si tienes que actualizar documentacion pues lo haces..."
L2 (evidence): 656 mission DBs: 638 pin classic WF 3/365/10/0.6/0.65, 18 pin n_folds=2; all funnel-v1; true_walk_forward_results 0 rows. True WFO is skipped because driver runs it only when `configs.execution_fidelity is None` (backend/src/rtb/orchestrator/driver.py:3982-4001). Mission WF values are written per mission in bundle.json/config/pipeline.json; no code template exists. Classic class defaults are n_folds=5, min_fold_days=30.
L3 (decision): T5 follows the existing true-WFO spec (openspec/specs/walk-forward-robustness/spec.md:252-275): frozen shortlist is the training search space, Model4 selection and validation; runs after winner-revalidation and before final OOS so a FAIL never spends the OOS look.
L4 (decision): T3 funnel count is report-only; professional OOS promotion keeps its existing search_cost input (backend/src/rtb/campaign/professional_gates.py:125). Reference candidate 20261102-xauusd-h1-macd-rsi-candidate-004: funnel trial_count 26 (25 M1 grid + 1 Model4 revalidation), status complete.
L5 (decision): Judgment day JD-A-008 made the TWF recommendation follow S3 literally: M15/M30/H1 only, ANCHORED 545/182/182 x 4, 0.75/0.50; otherwise disabled with a reason. Unattended missions need budget true_walk_forward_model4_dispatches covering n_windows*(shortlist+1); migrations 102-103 add that budget kind.
L6 (slice boundary): feature spans ~4k authored lines in 9 commits on feat/walk-forward-policy; delivery shape (one PR vs chained) is the user's decision.
L7 (user, verbatim): "si pues. es algo que te pedi que hagas desde el inicio y es algo que quedo registrado en la memoria o en claude.md"
L8 (evidence): visual audit per memory preference/ui-visual-audit-protocol with gentle-ui-design, impeccable-design-polish, web-design-guidelines, minimalist-ui, design-review, design-taste-frontend at 1440/1280/900/390 (dark-only app). Findings V-1..V-6 fixed (button overflow at 390, raw key:value recommendations -> labelled tables with percentages, enum funnel labels, raw rejection reason -> readable text with technical disclosure, "Verdict" -> "Evidence integrity", compact trial-count card, 1-based window table). Left pre-existing: Spanish strings in shared OosEvidence.tsx ("Operaciones OOS esperadas", "Estado: likely_inconclusive") and backend label "Contexto y extensión retenida por rol" (backend/src/rtb/storage/final_results_report.py:1216). Frontend 1911 tests pass, tsc OK.
L9 (evidence): full backend suite at be4539c1: 14895 passed, 9 skipped, 33 deselected, 0 failed (2h28m). Frontend 1911 passed, tsc OK.
