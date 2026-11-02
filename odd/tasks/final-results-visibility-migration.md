# Final-results visibility: migrate hidden isolated databases

Restore the isolated runs with a recorded final OOS that the multi-source final-results page hid as `incompatible_schema`.
Operational record; no source code changed.

## Specs
- S1 User: "si soluciona. luego comitea pushea y mergea" — make the hidden finished runs visible again on the web "Final results" page, then commit, push and merge.
- S2 Back up every database before changing it; never alter stored results; verify integrity and migration attestation afterwards.

## Tasks
- T1 [done] (S1,S2) Back up, migrate with the sanctioned `python -m rtb.api --db <path> --init-db`, verify, confirm on the page (route: inline; commit: this record).

## Log
- L1 User: "que paso con el trma de las 57 corridas ? ... como lo solucionamos? que recomiendas?" then "si soluciona. luego comitea pushea y mergea".
- L2 Cause: `rtb.storage.final_results_report` opens a source only when `PRAGMA user_version == latest_version()`; 81 discovered/registered sources, 79 not at 97. Only 7 of them had a recorded final OOS (the page lists only final-OOS candidates): 2 at schema 96 (hidden by migration 097) and 5 pilots at 67/69/85 (hidden by earlier migrations).
- L3 Backups (SQLite backup API, integrity ok, schema unchanged) in `backend/var/db-backups-20261102-final-results/` with `manifest.json` (sha256 per copy): missions 20261023-xauusd-h4-macd-rsi-003, 20261025-xauusd-h1-macd-rsi-002; pilots 20260913-gbpjpy-h1-r2-runtime-pilot-002, 20260916-gbpjpy-h1-ema-cross-2y-001, 20260920-xauusd-h1-turtle-donchian-006, 20260922-usdjpy-h1-turtle-donchian-001, 20260922-xtiusd-h1-turtle-donchian-001.
- L4 All 7 migrated to schema 97; `PRAGMA integrity_check` ok; `verify_migration_attestation` verdict verified (79 executed, 18 backfilled, 0 blessed, migration 063 canonical); campaigns, candidates, oos_results, backtests, deals, transition_log and approved_packages rows identical to the backups.
- L5 `/final-results-report`: 13 results (4 approved, 9 rejected, 0 positive inconclusive), no listed source unavailable for these 7; web `/final-results` HTTP 200. The other ~72 older databases have no final OOS and would not appear regardless; they were left unchanged.
- L6 Follow-up: every future migration hides older isolated databases again until migrated; a durable remedy (migrate on discovery or a compatible reader) needs its own decision.
