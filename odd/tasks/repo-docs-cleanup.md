# Repository and documentation cleanup after the public 1.0 release
Branch: `chore/repo-docs-cleanup` (worktree `.worktrees/docs-cleanup`).
Goal: current-reference docs only, history in archive folders, no unused files, push guard.

## Specs

- S1 "quiero que esté seguro que los documentos que tenemos son documentos útiles para el estado actual del programa, son documentos actualizados con referencia al día, no con cosas antiguas, no con cosas que ya implementamos, todo esto debe, todas las implementaciones deberán ir a las respectivas carpetas. Documentos que no confundan a los modelos LLM ni a la agenda que va a leer."
- S2 "en las carpetas del repositorio, todas las carpetas tienen archivos útiles, archivos que utiliza el programa, o son cosas que algún día implementamos, quitamos, cosas que no se utilizan, son ruidos. De este tema de los archivos generales, no solo de docs, de documentos, sino de archivos y carpetas generales, deberemos hacer una auditoría para que todo esté clarito."
- S3 "Y si se carga algún dato personal, algo que no se deba cargar en el repositorio sin ser exagerados, claro no" — accepted proposal: a `pre-push` hook that runs the privacy test and blocks the push on a finding; plus GitHub repository metadata (description, topics).
- S4 "Si es que tienes que lanzar es que el día del juicio lo haces." — Judgment Day at the end over CLAUDE.md, docs/ and READMEs.
- S5 "si te apruebo y no olvides tambien solucionar los documentos que pueden confundir aun LLM"
- Constraints: history is moved verbatim to `docs/archive/` (never deleted); links and anchors referenced elsewhere keep working; doc-reading tests keep passing; commit and push per topic.

## Tasks

- T1 [S3] Versioned pre-push privacy hook + install docs + repository metadata — inline
- T2 [S2] Remove or archive unused tracked files (unreferenced old strategy configs, orphan diagram workflow JSON, stray settings) — inline
- T3 [S1,S5] docs/ROADMAP.md → short current index; history verbatim to docs/archive — worker
- T4 [S1,S5] docs/DEFERRED_WORK.md → active deferrals only; closures verbatim to docs/archive — worker
- T5 [S1,S5] frontend/report/README.md → current contracts; history verbatim to docs/archive — worker
- T6 [S1,S5] SENSITIVITY-ANALYSIS, PROFESSIONAL_PROOF, config/README, backend/mql5/strategies/README → current reference; history to archive — worker
- T7 [S1,S5] CLAUDE.md and docs index final consistency pass — inline
- T8 [S4] Judgment Day over the changed docs; fix confirmed findings
- T9 Commit per topic, merge to main, push

## Log

- L1 User request (verbatim): "Ok, gracias. Ya entendí de que realizaste una auditoría y verificación para hacer que nuestro proyecto sea público. [...] quiero que esté seguro que los documentos que tenemos son documentos útiles para el estado actual del programa [...] deberemos hacer una auditoría para que todo esté clarito. [...] Y no olvides, ¿no? Si es que tienes que lanzar es que el día del juicio lo haces."
- L2 Read-only audit: 2657 tracked files. No large binaries (largest a 1.2 MB test fixture). Candidates: 11 `config/strategy-*.json` with no references, 5 `docs/diagrams/*.workflow.json` with no references, `.claude/operations.settings.json`. Confusing docs: ROADMAP (2757 lines of delivery history), DEFERRED_WORK (mixes closures with deferrals), frontend/report/README, SENSITIVITY-ANALYSIS, PROFESSIONAL_PROOF, config/README, backend/mql5/strategies/README. CLAUDE.md, README.md and operator procedures judged current.
- L3 User: "si te apruebo y no olvides tambien solucionar los documentos que pueden confundir aun LLM".
