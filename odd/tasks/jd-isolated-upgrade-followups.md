# Judgment Day follow-ups for the automatic isolated upgrade and retention

Close the escalated retention path and the informational findings from the Judgment Day on b528cac7.
Branch: fix/jd-retention-only-copy. Origin: odd/tasks/isolated-db-upgrade.md, odd/tasks/retention-demo-package.md.

## Specs
- S1 User: "si aprobado" to: merge the two-round fix now; close the remaining WAL-sidecar alias path as ordinary work with tests first and independent verification; resolve the three informational findings in the same batch.
- S2 Retention keeps a run unless every `.original` is preserved by an independent live database: the live main file and each existing `-wal`/`-shm` sidecar must be regular files, not symlinks/junctions/hard links of anything in the run, with no aliased parent, and must not resolve inside the run.
- S3 A run interrupted between moving the original aside and installing the upgrade (live path missing, `.original` present) is reported on every later run as `attention` naming the `.original` location, with a non-zero exit, never silently `unavailable` or omitted.
- S4 `scripts/dev.py` never claims databases were restored: its non-zero message reflects the command output (failed/attention/registry error) without a restoration promise.
- S5 A deletion error during pruning keeps the report of folders already deleted and names the folder that failed.
- S6 No historical data, pins or migrations change.

## Tasks
- T0 [done] (JD) Two-round fix for JD-A-001 committed and merged (L2).
- T1 [done] (S2) _proof_file_problem: live file and every existing -wal/-shm/-journal must be regular, single-link, alias-free, not the original and outside the run (route: inline; commit: see L3).
- T2 [done] (S3) _interrupted_swaps scans confined, non-aliased runs for an `.original` whose live path is missing and reports `attention` naming it (exit 1), never moving or deleting it (route: inline; commit: see L4).
- T3 [done] (S4,S5) dev.py nonzero message makes no restoration claim; a folder rmtree cannot delete is kept with its reason while earlier deletions stay reported (route: inline; commit: see L5).
- T4 [pending] Independent verification, merge, push.

## Log
- L1 Judgment Day (judges A mw0odg0o-1f-rquy, B mw0odg2p-1g-fakw) on b528cac7: JD-A-001 CRITICAL = JD-B-001 HIGH (retention trusted live.exists()); informational JD-A-002/JD-B-004 (interrupted swap leaves the database missing with a silent next run), JD-A-003/JD-B-002 (dev.py falsely says restored), JD-B-003 (rmtree error loses the pruned report), JD-B-005 (missing sequence test). Round 1 (row-preservation proof): A corroborated (live symlinked to the .original), B verified. Round 2 (alias/non-regular/samefile/inside-run refusals): A corroborated (live -wal symlinked into the run supplies the rows), B verified. JUDGMENT: ESCALATED. User: "si aprobado".
- L2 Two-round JD fix merged to main as 4c8b652a.
- L3 T1 RED: 7 new sidecar/hard-link tests failed (regular sidecars passed). GREEN: 164 upgrade/retention tests; the round-2 hard-link test now reports "hard link" (still kept; assertion widened).
- L4 T2 RED: 2 detection tests failed (2 negative tests passed). GREEN: 168 tests incl. a simulated kill right after the original moved aside, detected on the next run.
- L5 T3 RED: the dev.py restoration-claim test and the partial-prune test failed. GREEN: 302 tests (dev, permissions, upgrade, retention, interrupted swap, probes); ruff clean. Docs: CLAUDE.md and GUIA_DE_USO.md.
