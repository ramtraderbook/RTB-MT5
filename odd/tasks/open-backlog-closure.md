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
| T1 | S1 | worker, Risk item 3 | done | 72688cd9 |
| T2 | S2 | worker, Risk item 3 | done | c0bf61e7 |
| T3 | S3 | worker | done | f18e8ff6 |
| T4 | S4 | worker | done | 95102b7f |
| T5 | S5 | worker | done | 110da182 |
| T6 | S6 | worker, Risk items 1, 4 (migration 104) | done | 952c1495, 9d515f0d |
| T7 | S7 | worker, Risk item 1 | done | 96c05b59 |
| T8 | S8 | worker, Risk item 1 | done | 6247bc2a |
| T9 | S9 | worker, Risk item 1 | done | a768ca1f, d3d9d9cf |
| T10 | S10 | worker | done | 9f532567, 775dbf24 |
| T11 | S11 | worker | deferred (user) | 6b6a86f2, cb904838, 4fec3dc8, 1697065b (groundwork) |
| T12 | S12 | worker | done | ebee71a8 |
| T13 | S13 | worker | deferred (user) | bb8f8b64 |
| T14 | S14 | explorer + parent check | done | PRs #276-#282 merged, a7d8cdfe in main |
| T15 | S15 | worker | done | 609bdd5e |

## Log

- L1 (user, verbatim): "otro agente esta cerrando  realase 1.2.0.... tus trabajos los haces en worktree para no interferir... vas a solucionar el listado de lo que sigue abierto: 1, 2 4, y 5... ademas soluciona: Issues de GitHub: 15 abiertos que DEFERRED_WORK.md no registra [...] - Recuperación y bugs: #84 (unificar políticas de datos y recuperación), #182, #199, #209 (bucle de claims incompletos), #214 (validar la geometría de folds antes de abrir la DB). [...] - Diagnóstico de divergencia de ticks: #181, #184, #185, #201. [...] - Huecos de tests: #187 (recorrer el pipeline profesional completo en segundos) y #191 (supervisar la ejecución por etapas). - Cierre administrativo: #275 (entrega de H1 BB-ATR). - Parecen implementados pero siguen abiertos: #99 (staged_execution.py) y #166 (research_workflow.py:467). Conviene confirmarlos con un test y cerrarlos. .. cuando amerite auditas con dia del juicio...."
- L2: Release 1.2.0 is being closed by another agent on `docs/release-1.2.0`; this feature must not touch that branch or the main checkout. `docs/DEFERRED_WORK.md` is also edited there: T15 rebases on whatever lands.
- L3: Push, PR, merge and GitHub issue closure remain user decisions.
- L4: Decision (S10/#166): 'OOS read' means OOS market data or measurement content, ownership creation or dispatch; existence/lock guard reads that only refuse stay. Judgment Day judge A flagged driver.py:5913 as a violation under the stricter reading (JD-A-001); escalated to the user.
- L5: Decision (S8/#199): category `owner_lost_untrusted_report` asserts only owner loss plus an observed untrusted report, never cause or ordering.
- L6: Decision (S9/#84): bound claims require canonical owned-tree proof; legacy unbound claims keep the audited path.
- L8 (user, verbatim): "elijo A, 1" — JD-A-001 resolved as interpretation A: existence/lock guard reads are not OOS reads; code unchanged; Judgment Day APPROVED. For #184, start by searching existing native Model4 reports read-only before any MT5 run.
- L9 (user, verbatim): "si, si no es algo que mejorar nuestro programa, pipeline, si no es algo que necesitemos para el desarrollo trabajo diario de nuestro programa pipeline, si no es algo que nos ayudara a mejorar nuestor programa pues pausemos.. pero no danes nada, el programa funciona bien asi como lo tenemos" — T11 and T13 deferred with reopen conditions in docs/DEFERRED_WORK.md.
- L10: Full suite at 63ad53d4..1ac001e6 found 15 branch regressions (legacy schema without migration-104 table, preflight order/no walk_forward, portfolio clock refusal, journal runner kwarg); fixed in 8ff55d61, de00a99d, fc8fb5c0 restoring main behavior. Rerun: 15185 passed, 5 failed, 13 skipped. All 5 also fail on main 63ad53d4 in this environment: 3 ea31337 tests need ignored backend/var/missions files absent from worktrees; 2 Doctor capture tests see a live foreign C:\MT5\Research-01\terminal64.exe (not started by this work). Ruff clean; frontend 2122/2122.
- L7: T11 blocked: the captured native report fixture has no Model setting, so authenticating effective Model4 needs live-terminal evidence (human decision). T13 blocked after two writer cycles: tester/guard.py:321 refuses temp terminals and the supervised staged path needs a pre-existing unclaimed dispatch.
