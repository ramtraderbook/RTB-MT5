# Release 1.2.0: documentation refresh and version bump

Bring all documentation (especially final-results report UI docs and CLAUDE.md) up to date with
every change merged since `v1.1.0`, then release `1.2.0` (SemVer minor: new backward-compatible features).

## Specs

- S1 (user, verbatim): "necesito que revises en tu memoria en la documentación. Todos los las últimas mejoras cambios adaptaciones implementaciones que hicimos en el en la interfaz gráfica en especial en estas páginas de informe de resultados. Eh a partir de todo esto actualiza toda la documentación que debas de actualizar de nuestro programa."
- S2 (user, verbatim): "Mira que la documentación que Claudia punto MD este al día." (CLAUDE.md)
- S3 (user, verbatim): "Y luego de esto organicemos el respectivo incremento en la versión del programa. Si no me equivoco, estamos en la uno punto uno, mira cual corresponde según todos estos cambios"
- S4: Version follows SemVer and docs/RELEASE.md "Checklist for the next release": 105 non-merge commits since `v1.1.0` add backward-compatible features (walk-forward policy, funnel true walk-forward, zone-median-v2 preparation, equity terminal, sensitivity stability matrix, optimization plateau surface/dossier) → `1.2.0`.

## Tasks

- [x] T1 · S1 · writer · report/user docs (frontend/report/README.md, README.md, docs/*) · commit: f307c5d0
- [x] T2 · S2 · writer · CLAUDE.md alignment · commit: f307c5d0
- [x] T3 · S3-S4 · writer · CHANGELOG 1.2.0, version bump, docs/RELEASE.md record · commit: af38e5ce
- [x] T4 · S3-S4 · parent · local gates, commits, merge to main, annotated tag v1.2.0, GitHub release · commit: 12193e81 (PR #294), tag v1.2.0

## Log

- L1 (user request, verbatim): "Y bueno verás necesito que revises en tu memoria en la documentación. Todos los las últimas mejoras cambios adaptaciones implementaciones que hicimos en el en la interfaz gráfica en especial en estas páginas de informe de resultados. Eh a partir de todo esto actualiza toda la documentación que debas de actualizar de nuestro programa. Mira que la documentación que Claudia punto MD este al día. Y luego de esto organicemos el respectivo incremento en la versión del programa. Si no me equivoco, estamos en la uno punto uno, mira cual corresponde según todos estos cambios en el que hicimos en estepotgráfica ya para aumentar la adopción de nuestro programa en el repositorio. Gracias."
- L2: Branch `docs/release-1.2.0` from main `63ad53d4`. Current version 1.1.0 (tag v1.1.0, 2026-12-06).
- L3: Read-only CLAUDE.md claim audit: no stale claims (examples intentionally non-exhaustive).
- L4: Local gates on the branch: `ruff check .` all checks passed; `pytest -q -x` 15017 passed, 9 skipped, 33 deselected (2:51:43); `npm test` 93 files / 2118 tests passed; `test_public_privacy.py` 14 passed; `uv lock --check` ok.
- L5: A concurrent session's `docs/DEFERRED_WORK.md` R10 edit is not part of this release and was left uncommitted.
- L6: PR #294 merged as 12193e81; annotated tag `v1.2.0` pushed; GitHub release "RTB-MT5 1.2.0" published as Latest with CHANGELOG notes.
- L7 (user, verbatim): "si, En main quedó sin commitear un cambio en docs/DEFERRED_WORK.md [...] resuelve: En odd/tasks/release-1-2-0.md, la tarea T4 [...] quedó sin tildar". R10 committed separately; T4 checked off.
