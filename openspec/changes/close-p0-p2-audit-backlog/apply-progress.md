# Apply Progress: Close P0-P2 Audit Backlog

## Status

Implementation tasks 1.1-3.5 and pre-freeze normalization task 4.1 are complete. Delivery/operational tasks 4.2-4.7 remain parent-orchestrated.

## Work Unit Evidence

| Work unit | Focused test command and exact result | Runtime harness | Rollback boundary |
|---|---|---|---|
| WU1 Usage/exit | `pytest ... test_campaign_usage.py test_mcp_verification.py test_flow_verification.py test_flow_generation.py`: included in 481-test focused run; green after corrections | Independent formula `2+3+2+3+2+1+1=14.0` asserted | campaign usage, flow semantics/verification, MCP verification |
| WU2 Deal fidelity | BLAS-limited focused run containing storage/analytics/reporting/audit: 351 passed; supplemental robustness/portfolio run: 304 passed | Tester timestamp round-trip exposes only `time_value` plus `broker_server_naive_unknown_offset`; analytics frames contain no `time_utc`; overlap degrades | clock, storage deal model, analytics/report/audit adapters |
| WU3 Terminal preflight | BLAS-limited focused run containing production integration and launcher: 351 passed; supplemental tester/MCP run: 304 passed | Fake MT5 initialize/disconnect preflight occurs exactly once; production path uses exact approved executable and owned PID cleanup | tester process context and MCP bootstrap |
| WU4 Migration/frontend | BLAS-limited focused run containing six migration CLI tests: 351 passed; default `npm test -- --run`: 29 files / 330 tests passed; lint completed with 4 pre-existing warnings; build passed | schema 26 -> 29 verified then byte-exact restore; restore refuses symlink/live destination and WAL/SHM sidecars before replacement | migration CLI/tests and Vitest worker config |

## Validation Notes

- Verification remediation completed: removed generic `getattr` dispatch, required startup initialize preflight in production integration, aligned reporting regressions with fail-closed pairing, removed false public `time_utc` labels, and hardened restore replacement guards.
- `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1` focused runs: **351 passed in 10.11s** and **304 passed in 18.67s**.
- Exact remediation selection: **10 passed, 118 deselected in 2.25s**; structural permission/no-trade scan: **108 passed in 4.30s**.
- Final storage seam regression: bounded-BLAS transaction/ingest/repository selection **38 passed in 3.18s**; focused read-only Ruff **All checks passed**.
- Critical migration rollback remediation: RED reproduced missing-destination rollback failure; GREEN migration suite **8 passed in 2.35s** and related storage selection **46 passed in 3.89s**; focused read-only Ruff **All checks passed**. Post-swap failure now retains the migrated DB and atomically restores verified original bytes, while same-second backup/failed artifacts use exclusive collision-safe names.
- Pre-freeze MCP comment normalization: stale claims that broken research terminals bypass startup were corrected to describe owned-PID eager preflight followed by disconnected lazy serving; launcher/production integration **82 passed in 5.50s**, focused Ruff **All checks passed**. No logic changed.
- Judgment Day R1 bounded fix JD-001: identity-less same-side overlap now suppresses every knowingly ambiguous FIFO `Trade` slice until the affected queue drains, while identified overlap and non-overlap remain unchanged. Focused analytics/reporting **138 passed in 1.51s**; Ruff **All checks passed**. Fix unit: ~36 changed lines, below the 200-line cap; rollback boundary is pairing ambiguity tracking plus its focused assertions.
- RRD correction R4-001: mutation-boundary handlers now rollback on `BaseException`, so post-swap `KeyboardInterrupt`/`SystemExit` retains the migrated schema-29 artifact, restores verified original bytes, and re-raises; checkpoint connections close in `finally`. Migration suite **10 passed in 3.47s**; Ruff **All checks passed**. Transaction: 74 changed lines, below 200; rollback boundary is migration exception/connection handling plus two interruption tests.
- Ruff read-only `python -m ruff check src tests`: **All checks passed**; `ruff format` was not run.
- Structural tester guard: 21 passed.
- A combined structural subset reached 139 passed before an unrelated fresh-process OpenBLAS memory-allocation failure in `test_permissions.py`; parent verify must rerun under normal resources.
- No actual `research.db` was touched.
- No trade/order mutation capability was introduced.

## Parent-operated evidence

- Actual `research.db` consumers were stopped and WAL checkpointed. The live file was already schema 29 after checkpoint recovery; the operator CLI created SHA-256 backup `research.db.backup-20260812T030226Z`, verified schema 29, migration attestation, integrity, and rowids, and an isolated restore drill proved byte equality.
- Real-terminal selection collected exactly 8 tests and all 8 passed with the documented `RTB_*` opt-ins.
- Final parent regression: 5465 passed, 8 deselected; Ruff clean; frontend 330/330, lint completed with four existing warnings, build passed.

## Remaining

- 4.2 full backend regression, final Ruff/frontend/structural evidence.
- 4.5-4.7 immutable Judgment Day, receipt gates, commits, push/merge/cleanup.
