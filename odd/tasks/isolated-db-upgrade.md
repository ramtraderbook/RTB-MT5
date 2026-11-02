# Automatic upgrade of isolated databases

Keep every isolated mission/pilot database readable by the final-results page after each program update, with backups and verification, and replace silent omissions with a clear notice.
Branch: feat/isolated-db-upgrade. Origin: odd/tasks/final-results-visibility-migration.md L6.

## Specs
- S1 User: "cual es la solución efectiva que me recomiendas. solucion que no nos dara problema en el futuro ni confusión ni ruido ni problemas. que todo fluya sin problema para el usuario" — answer accepted: "si".
- S2 New maintenance command `python -m rtb.api --db <operational db> --upgrade-isolated-databases` enumerates exactly the sources the final-results page reads (`config/final-results-sources.json`, registered and discovered), excluding the operational database, and upgrades every isolated database below the latest schema through the sanctioned migration path.
- S3 Before changing any database it writes a verified backup (SQLite backup API, integrity check) under `backend/var/db-backups/isolated-upgrade-<UTC>/<repo-relative path>`; a database already at the latest schema is untouched and gets no backup.
- S4 It migrates a separate work copy of the backup, verifies integrity, migration attestation (`verified`) and that every pre-existing table keeps its rows unchanged over its pre-existing columns (a missing column fails), and swaps it in only when the original is closed and byte-identical to its pre-upgrade fingerprint; any failure leaves the original unchanged (`failed`), an unrecoverable swap reports `attention` with the intact original location.
- S5 It never touches a database with an active operator job (`queued`/`running`), a newer schema than this build, a missing/non-SQLite/non-RTB file; each is reported, never migrated.
- S6 It prints one summary line plus one line per non-current database, never aborts the batch on one bad source, and exits 0 unless a database `failed` or needs `attention`, then 1.
- S7 `scripts/dev.py` runs the command automatically before (re)starting the API, prints its summary, and never blocks the start.
- S8 The final-results page explains an older-format source (schema below the API's new `latest_schema`) in one plain-language notice, tells a newer-format source to update the program, and never promises an upgrade when the schema relation is unknown.
- S9 Historical results are never changed; docs describe the behavior.

## Tasks
- T1 [done] (S2-S6, S9) Backend module rtb/storage/isolated_upgrade.py + `--upgrade-isolated-databases` CLI; 11 tests (route: inline; commit: see L3).
- T2 [done] (S7) dev.py runs the command before starting the API (restart and ensure-running), never blocks; 6 tests (route: inline; commit: see L3).
- T3 [done] (S8) Final-results page groups older-format sources into one plain-language status notice; other causes still listed (route: inline; commit: see L4).
- T4 [done] Verify round 1 FAIL (L6); fixes (L7) (route: gentle-ai-verify).

## Log
- L1 User accepted the recommendation: upgrade automatically at program update time, with backups and a clear page notice ("si").
- L2 Evidence: 84 isolated databases (~191 MB); /final-results-report opens only sources with user_version == latest_version() (rtb/storage/final_results_report.py:1568); the page already lists unavailable sources with raw causes (frontend/src/pages/FinalResultsPage.tsx:61), about 72 warnings today.
- L3 RED: test_isolated_db_upgrade.py failed on collection (no module); 6 new dev.py tests failed before integration. GREEN: 11 + 18 dev tests pass; ruff clean. Data-drift simulation that altered the schema was caught by migration attestation and restored (fail-safe); the committed drift test deletes rows only.
- L4 Frontend RED: 2 new FinalResultsPage tests failed before the change (run in the root checkout because vitest skips dot-directory worktrees; files restored with git checkout afterwards). GREEN: 11/11; tsc clean. Docs: CLAUDE.md dev.py section and docs/GUIA_DE_USO.md.
- L5 Docs commit initially stored an empty docs/GUIA_DE_USO.md because the edit and git add ran in parallel; detected from the diff stat (-1215 lines) before merge and amended (now +9 lines). Commits: 2d858496, then the amended final-results/docs commit.
- L6 Verify round 1 (mvzsvj1f-18-nibg) FAIL, reproduced: operational hardlink alias migrated (S2); commit after backup lost by drift restore and a job admitted after inspection still migrated (S4/S5/S9); backup exists-check race and db-backups symlink escape (S3); restore failure reported as restored (S4/S6); damaged header aborted the batch (S5/S6); newer schema promised an automatic upgrade on the page (S8). Advisory: a removed column could hide behind double-quoted string fallback. Real copies: schema-67 pilot upgraded/verified, schema-96 mission skipped in use. Verifier npm debug logs left in %LOCALAPPDATA%/npm-cache/_logs (2026-11-02T22_03..22_05).
- L7 Round-1 fix: redesigned to migrate a work copy and swap only when the original is closed and fingerprint-identical (original kept as <name>.original); file-identity exclusion; per-source isolation; in-memory snapshot written by exclusive create into a non-aliased confined run directory; missing-column check; outcomes failed/attention replace restored; API adds latest_schema; page groups only schema < latest_schema. Verifier regression files imported verbatim (sha256 23c20f0a..., 63d8e7aa...) with two parent adaptations to the new design (collision simulated as a pre-existing file; failure asserts byte-identical original). GREEN: 19 upgrade tests, 52 final-results API tests, 73 frontend tests (root checkout, restored), tsc clean.
