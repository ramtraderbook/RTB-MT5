# Backup retention, MT5 preset file and demo-package location on the web

Three small additions requested together: prune old automatic upgrade backups, add a one-click MT5 preset to the approved export, and show where the demo package lives on the final-results page.
Branch: feat/retention-demo-package. Origin: odd/tasks/isolated-db-upgrade.md.

## Specs
- S1 User: "si implementar... la dirección de la carpeta la deberíamos detallar en algún lado!!! en la página web donde se registra aprobada para demo o rechazado o no concluyente?" after: "sugiero borrar cada 15 días!!!! es decir no tendría de preocupaciones con ocupar espacio de disco innecesario?" and "código en el repositorio para que cualquier clon lo haga en cualquier PC".
- S2 Retention: every `python -m rtb.api --upgrade-isolated-databases` run (therefore every `scripts/dev.py` API start) deletes `backend/var/db-backups/isolated-upgrade-<UTC stamp>[-n]` directories whose NAME stamp is more than 15 days old; nothing else is ever deleted; an aliased (symlink/junction) backups tree or entry is never followed; the summary reports what was pruned and its size.
- S3 A backup directory that holds the only surviving copy of an original (a `<name>.original` whose live database path is missing) is never pruned and is reported as kept.
- S4 The approved export adds `Presets/<strategy_id>.set` holding exactly the approved parameters in MT5's preset format (the existing UTF-16LE tester writer), mentioned in README; reuse verification includes it.
- S5 The final-results detail of an approved result shows its demo package: whether it was exported, the folder (repository-relative and absolute), the preset file, and the exact export command for its own source when not yet exported; rejected or inconclusive results show none.
- S6 `rtb.api` never imports `rtb.approved` or `rtb.tester` (one shared stdlib-only location leaf).

## Tasks
- T1 [done] (S2,S3) prune_isolated_upgrade_backups (name-stamp age, 15 days, alias-safe, keeps only-copy originals) run by the CLI after each upgrade (route: inline; commit: see L3).
- T2 [done] (S4,S6) Presets/<strategy_id>.set written by export.py with its own byte-identical serializer (export.py must import nothing from rtb); README and reuse verification updated (route: inline; commit: see L4).
- T3 [done] (S5,S6) rtb/approved_location.py leaf; FinalResultDetailResponse.demo_package for approved verdicts (both detail routes); FinalResultDetailPage "Demo package" section (route: inline; commit: see L5).
- T4 [done] Docs done; verify round 1 FAIL (L6), fixes (L7) (route: gentle-ai-verify).

## Log
- L1 User: "si implementar... la dirección de la carpeta la deberíamos detallar en algún lado!!! en la página web donde se registra aprobada para demo o rechazado o no concluyente?"
- L2 Evidence: export writes backend/var/approved/<candidate_id>/ with Experts/*.mq5, *.ex5, Include/RTB/*.mqh (5), params.json, MANIFEST.json, README.md (README asks for approved inputs to be typed by hand because compiled defaults differ); rtb.tester.config_gen.write_ea_set_file writes UTF-16LE CRLF .set files; rtb.api only names rtb.approved as a subprocess string.
- L3 T1 RED: test_isolated_backup_retention.py failed on import (no prune function). GREEN: 11 retention tests + 56 upgrade tests pass; ruff clean.
- L4 T2 RED: 5 new export tests failed, 38 existing passed. GREEN: 43 export tests (byte-identical to rtb.tester.config_gen.write_ea_set_file for bool/int/float/str); ruff clean. An escape-processing heredoc wrote a literal NUL/BOM into export.py; detected by a control-byte scan and rewritten before commit. A bundle exported before presets is refused as divergent and needs --overwrite (pinned).
- L5 T3 RED: test_demo_package_location.py failed on import; 2 new detail-page tests failed before the UI change. GREEN: 187 backend (location, final-results API, permissions), 82 frontend (root checkout, restored), tsc clean. Exact detail key set updated with demo_package (additive). Incident: the earlier git worktree remove of isolated-db-upgrade followed a node_modules junction and deleted root frontend/node_modules/.bin, @axe-core/playwright and @playwright/test; repaired with npm ci after stopping our vite (pid 505896), lock unchanged, web restarted with dev.py --ensure-running --only web.
- L6 Verify round 1 (mw0awr71-1c-xeyw) on 679cd915: FAIL S1/S2/S4/S5, PASS S3/S6. Reproduced: nested Windows junction traversed by the rglob size/only-copy scans (12 outside bytes reported freed; rmtree preserved the target); preset serializer accepted TAB/DEL that the tester writer rejects; export command unquoted (mission path with spaces -> argparse exit 2); detail page rendered only the absolute folder. Verifier left npm logs earlier; scratch removed by parent.
- L7 Fixes: own scandir walker never descends symlinks/junctions (size + only-copy); preset rejects every control character 0-31 and 127 like _CONTROL_CHAR_PATTERN; export command double-quotes arguments a shell would split; page shows repository-relative and full paths. RED: 4 verifier regressions (backend/tests/test_retention_demo_regressions.py, imported verbatim) failed; GREEN: 294 backend tests, 82 frontend tests (root checkout, restored), tsc clean, ruff clean.
