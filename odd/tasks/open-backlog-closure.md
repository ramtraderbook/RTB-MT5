# Open backlog closure

Close the verified-open code items 1, 2, 4 and 5 from the 2026-12-09 audit and the
15 open GitHub issues missing from `docs/DEFERRED_WORK.md`. Worktree
`.worktrees/backlog-closure`, branch `fix/open-backlog-closure` from `origin/main` 63ad53d4.

## Specs

Every issue spec's acceptance criteria are the GitHub issue body verbatim: read it with
`gh issue view <n>` (offline copy: `%LOCALAPPDATA%/Temp/rtb-issues/<n>.md`). An issue
whose behavior already exists is closed by adding the missing tests that prove each
acceptance criterion, not by reimplementing it. Never weaken a gate, never touch
`research.db`, live MT5, OOS data or secrets (CLAUDE.md safety invariant applies).

- S1: "**No se usa `position_id` al emparejar deals.** Con hedging, el emparejamiento FIFO puede asignar mal un cierre aunque `pairing_ok` dé verdadero." Evidence: "`backend/src/rtb/analytics/pairing.py`; el modelo `Trade` no tiene `position_id`"
- S2: "**La hora del tester se guarda sin zona horaria en una columna que se llama `time_utc`.** No está auditado si cada lector la trata bien." Evidence: "`storage/ingest.py:70-72,426`; `reporting/final_results_report.py:82-106`"
- S3: "**U7:** los reportes de walk-forward y sensibilidad usan una sola marca `has_detail`, no una por columna." Evidence: "`reporting/html_grid.py:100-102`"
- S4: "**Generador sin `OnDeinit` (#165):** no encontré que la generación rechace un ciclo de vida incompleto. Solo lo instrumenta al congelar el EA." Acceptance: issue #165.
- S5: "#214 (validar la geometría de folds antes de abrir la DB)". Acceptance: issue #214.
- S6: "#209 (bucle de claims incompletos)". Acceptance: issue #209.
- S7: "Recuperación y bugs: ... #182". Acceptance: issue #182.
- S8: "Recuperación y bugs: ... #199". Acceptance: issue #199.
- S9: "#84 (unificar políticas de datos y recuperación)". Acceptance: issue #84.
- S10: "Parecen implementados pero siguen abiertos: #99 (staged_execution.py) y #166 (research_workflow.py:467). Conviene confirmarlos con un test y cerrarlos." Acceptance: issues #99, #166.
- S11: "Diagnóstico de divergencia de ticks: #181, #184, #185 ... Existen tick_divergence.py y la atestación, pero no verifiqué la CLI". Acceptance: issues #181, #184, #185.
- S12: "#201 ... el corte en el primer segmento que diverge." Acceptance: issue #201.
- S13: "Huecos de tests: #187 (recorrer el pipeline profesional completo en segundos) y #191 (supervisar la ejecución por etapas)." Acceptance: issues #187, #191.
- S14: "Cierre administrativo: #275 (entrega de H1 BB-ATR)." Acceptance: issue #275 (no native EA execution).
- S15: "el registro que dice ser \"canónico\" no incluye ninguno de estos issues." Register every issue above in `docs/DEFERRED_WORK.md` with its final status.

## Tasks

| ID | Specs | Route | Status | Commit |
|---|---|---|---|---|
| T1 | S1 | worker, Risk item 1/3 (report parse + storage format) | pending | |
| T2 | S2 | worker after T1 (storage), Risk item 1 | pending | |
| T3 | S3 | worker | pending | |
| T4 | S4 | worker | pending | |
| T5 | S5 | worker | pending | |
| T6 | S6 | worker, recovery line, Risk item 1 | pending | |
| T7 | S7 | worker after T6, Risk item 1 | pending | |
| T8 | S8 | worker after T7, Risk item 1 | pending | |
| T9 | S9 | worker after T8, Risk item 1 | pending | |
| T10 | S10 | worker after T9 (staged_execution) | pending | |
| T11 | S11 | worker, tick-divergence line | pending | |
| T12 | S12 | worker after T11 | pending | |
| T13 | S13 | worker after T6-T12 (defect ratchet) | pending | |
| T14 | S14 | worker (verification only) | pending | |
| T15 | S15 | worker last (docs) | pending | |

## Log

- L1 (user, verbatim): "otro agente esta cerrando  realase 1.2.0.... tus trabajos los haces en worktree para no interferir... vas a solucionar el listado de lo que sigue abierto: 1, 2 4, y 5... ademas soluciona: Issues de GitHub: 15 abiertos que DEFERRED_WORK.md no registra [...] - Recuperación y bugs: #84 (unificar políticas de datos y recuperación), #182, #199, #209 (bucle de claims incompletos), #214 (validar la geometría de folds antes de abrir la DB). [...] - Diagnóstico de divergencia de ticks: #181, #184, #185, #201. [...] - Huecos de tests: #187 (recorrer el pipeline profesional completo en segundos) y #191 (supervisar la ejecución por etapas). - Cierre administrativo: #275 (entrega de H1 BB-ATR). - Parecen implementados pero siguen abiertos: #99 (staged_execution.py) y #166 (research_workflow.py:467). Conviene confirmarlos con un test y cerrarlos. .. cuando amerite auditas con dia del juicio...."
- L2: Release 1.2.0 is being closed by another agent on `docs/release-1.2.0`; this feature must not touch that branch or the main checkout. `docs/DEFERRED_WORK.md` is also edited there: T15 rebases on whatever lands.
- L3: Push, PR, merge and GitHub issue closure remain user decisions.
