# Apply Progress: Operator Job Ownership and Recovery

## Status

All 18 tasks are complete. Mode: Standard (strict_tdd=false). Delivery: size:exception, explicitly authorized for the integrated professional-flow follow-up target.

## Completed Work

- Preserved and integrated the pre-existing staged P0-P6 follow-up delta.
- Added Windows-only pywin32 as a direct dependency.
- Replaced PID discovery/taskkill supervision with a suspended CreateProcess -> kill-on-close named Job Object -> persisted running CAS -> ResumeThread sequence.
- Added concurrent stdout/stderr pipe drains and handle-authoritative fast-exit outcomes.
- Added per-database API mutex, owner registry, restart reconciliation, and shutdown termination restricted to owned Job handles.
- Made migration 032 preserve inherited overlaps, tag legacy active work, and install transactional insert/update conflict triggers.
- Added offline, one-inventory, all-or-nothing legacy recovery in the existing rtb.api root.
- Preserved the staged UI follow-ups for immutable preview identity, visible failures, bounded polling/retry, refresh, and approved export.
- Documented recovery, backup rollback, and no-kill behavior.

## Work Unit Evidence

| Unit | Focused test command and exact result | Runtime harness | Rollback boundary |
|---|---|---|---|
| Storage/recovery | `pytest -q backend/tests/test_professional_operator_flow.py backend/tests/test_operator_job_recovery.py backend/tests/test_api_operator_workflow.py backend/tests/test_storage_schema_migration_022.py` -> 70 passed, 1 upstream warning | Existing `rtb.api --recover-operator-jobs` root exercised by CLI test; mutex collision and absent/live/foreign/queued recovery scenarios passed | migration 032, operator repository, recovery/mutex, API maintenance flag, their tests/docs |
| Windows ownership | `pytest -q backend/tests/test_owned_process.py backend/tests/test_professional_operator_flow.py backend/tests/test_operator_job_recovery.py` -> 25 passed | Real pywin32 harness: immediate child -> `(0, 'hello\r\n', 'bad\r\n')`; verbose child -> exit 0 with 1,000,000 stdout and 1,000,000 stderr bytes; kill-on-close harness observed live=True then dead=True | owned_process adapter, supervisor lifecycle, ownership tests |
| API/UI/guards | `pytest -q` -> 5581 passed, 9 real-terminal tests deselected; `npm test -- --run` -> 364 passed across 36 files | FastAPI route/lifespan tests plus React Vitest; real MT5 remains intentionally gated | API routes/app plus staged frontend API/pages/tests |
| Static/build | Ruff -> All checks passed; Oxlint -> exit 0; `tsc -b && vite build` -> 55 modules, successful bundle | Vite production build | source-only normalization/build surfaces |

## Threat Evidence

The pre-apply RED condition was the exhausted Judgment Day lineage: fast exits could remain queued forever and conflicted v31 databases could not advance. Added tests now pin containment-before-resume, assignment/collision failure without resume, fast/verbose output, handle closure, shutdown ownership, restart absence, inherited overlap preservation, atomic insert/update refusal, offline blockers, closed argv grammar, five-root/no-trade/OOS guards, and the absence of image/PID discovery termination.

## Deviations

- Recovery treats another API with a relative/malformed --db as an offline blocker because Windows process inventory does not expose that peer's working directory; an absolute path for a different database is not blocked. This is deliberately more conservative than guessing same-database identity.
- Tests are split between dedicated test_owned_process.py and the existing professional-flow integration module rather than placing every ownership scenario in one file.
- No real MT5 terminal was launched; the nine mt5live/real_terminal tests remain gated by project policy.

## Remaining

None for apply. Independent SDD verify, archive, and Judgment Day remain orchestrator phases.

## Verify Remediation

SDD verify finding #4155 was corrected in apply. Offline recovery now runs the shared
closed dispatcher grammar over every persisted argv, verifies the job kind/candidate/
terminal/database bindings, and recomputes `command_fingerprint` from the persisted
argv, PID, start time, and executable before treating absence as proof. Unsanctioned
`python -c` argv, valid argv carrying another command's fingerprint, and incomplete
identity evidence are refused with the database file byte-identical. Evidence after correction:

- `pytest -q backend/tests/test_operator_job_recovery.py backend/tests/test_professional_operator_flow.py` -> 25 passed.
- Ruff -> `All checks passed!`.
- `git diff --check` -> exit 0 (only existing line-ending notices).

## Authorized Post-Archive Correction

The final adversarial follow-up closed every new finding rather than only the
corroborated severity row. Handle operations now have one worker owner;
shutdown only requests termination and always releases the database mutex in an
inner `finally`. Completion observed before a shutdown request keeps its exit,
stdout, stderr, and export result. Legacy recovery now requires a verified
reboot boundary, performs its full refusal preflight through a read-only v31/v32
connection before migration, binds aliases by physical SQLite file identity,
and appends diagnostics without replacing prior evidence. Closed-root argv,
active ownership updates, and campaign instrument whitespace are also guarded.

Correction evidence:

- Focused ownership/recovery/API suite: **54 passed**, 1 upstream warning.
- Full backend: **5601 passed, 9 deselected**, 1597 upstream warnings.
- Structural safety selection: **148 passed, 5460 deselected**.
- Frontend: **366 passed across 36 files**; Oxlint, TypeScript, and Vite build passed.
- Ruff and `git diff --check`: exit 0 (line-ending notices only).
