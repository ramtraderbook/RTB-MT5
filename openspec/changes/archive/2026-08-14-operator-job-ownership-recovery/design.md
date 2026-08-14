# Design: Operator Job Ownership and Recovery

## Technical Approach

Replace PID discovery with a Windows handle owner. Persist its name before launch; create the payload suspended, assign a kill-on-close Job Object, persist `running`, then resume. Migration 032 adds ownership columns and overlap-tolerant triggers. `rtb.api --recover-operator-jobs` is the existing-root recovery surface.

## Architecture Decisions

| Decision | Choice | Alternatives / rationale |
|---|---|---|
| Win32 adapter | Add Windows-only `pywin32` behind an injectable adapter. | Raw `ctypes` duplicates fragile structures; `Popen(CREATE_SUSPENDED)` closes the primary thread handle before assignment. `win32process.CreateProcess` returns both handles. |
| Pre-execution containment | Persist machine-wide `Global\\RTB-MT5-{db-hash}-{job-id}` at admission; create Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`; create redirected child with `CREATE_SUSPENDED`; assign; mark running; `ResumeThread`. The token default DACL restricts access and any cross-account denial fails closed. | Post-`Popen` assignment retains the fast-exit race. Session-local names allow duplicate owners across interactive sessions. Any create/assign/persist failure terminates the still-suspended process by handle and waits; payload never runs. Existing-name collision is a refusal. |
| Completion authority | Drain pipes concurrently, read exit from the process handle, and wait for Job `ActiveProcesses == 0` before terminal CAS. The worker exclusively owns handle operations; shutdown submits a termination request that the worker executes. | PID discovery cannot prove descendants. A completed handle outcome wins over a concurrent shutdown request and retains exit/output/result evidence. |
| Restart proof | Owned queued/running rows carry the name before spawn. A named Job Object that is absent is proof that it never existed or its last handle closed and kill-on-close destroyed its tree; reconcile to `lost`, never success. Presence remains active and is never opened for signalling. | Legacy v31 rows are tagged `legacy-unowned`; absence of a PID alone is not proof. |
| Conflict upgrade | Migration 032 uses `BEFORE INSERT` plus scope-changing/reactivation `BEFORE UPDATE` triggers for active drive campaign/candidate conflicts. | Unique indexes reject inherited duplicates. Triggers install over duplicates, block new admissions atomically, and allow queued-to-running/terminal transitions of inherited rows. Existing terminal/export indexes remain. |
| Recovery authority | Acquire a mutex derived from the existing file identity, then preflight v31/v32 read-only before any migration-capable connection. Recovery requires a verified reboot boundary later than every legacy process start, plus absence of another same-file API and any drive terminal. Only then migrate and atomically mark the unchanged snapshot `lost`; original evidence is appended to, never replaced. | Parent links cannot prove an orphaned grandchild absent. A confirmation flag or missing root PID is not proof. Every refusal leaves v31 byte-identical. |

## Data Flow

```text
API admission -> queued + owner name -> suspended CreateProcess
     -> assign Job -> running commit -> resume -> drain/wait root + Job zero
     -> terminal CAS -> close handles
API shutdown -> close registered Job -> wait zero -> lost CAS
restart -> named-owner absence/presence -> lost / keep active
```

## File Changes

| File | Action | Description |
|---|---|---|
| `pyproject.toml` | Modify | Declare `pywin32` on Windows. |
| `backend/src/rtb/owned_process.py` | Rewrite | Suspended launch, pipes, Job lifetime, fakes. |
| `backend/src/rtb/operator_jobs/supervisor.py` | Modify | Registry, handle outcomes, shutdown/restart CAS. |
| `backend/src/rtb/operator_jobs/recovery.py` | Create | Offline proof and evidence-preserving recovery. |
| `backend/src/rtb/storage/schema.py` | Modify | v32 columns and overlap-tolerant triggers. |
| `backend/src/rtb/storage/operator_jobs.py` | Modify | Owner fields, transactional admission, CAS/recovery updates. |
| `backend/src/rtb/api/__main__.py`, `backend/src/rtb/api/app.py` | Modify | Mutually-exclusive recovery mode, API mutex, shutdown hook. |
| `backend/tests/test_owned_process.py`, existing operator/schema/structural tests | Create/Modify | RED proofs below. |

## Interfaces / Contracts

`OwnedProcessLauncher.start(owner_name, argv) -> OwnedProcess`; the result exposes immutable metadata, `resume()`, `communicate_tree()`, `terminate_tree()`, and `close()`. No method accepts a discovered PID/image. Rows add nullable `owner_kind`/`owner_name`; new active rows require both.

## Testing Strategy

| Layer | What to Test | Approach |
|---|---|---|
| Unit | Exact Win32 call order, fast exit, pipe drain, assignment/persist/resume failures, handle closure | Fake adapter/handles; assert no resume before containment and no foreign signal. |
| Integration | Trigger races, inherited duplicates, restart/shutdown, CLI recovery all-or-nothing | SQLite v31 fixtures, fake owner registry/inventory, API lifespan tests. |
| Structural | Five roots, no trade/image kill, closed argv grammar | Existing scans plus forbid PID-discovery termination in operator jobs. |

## Threat Matrix

Reference rows are N/A: documentation-like paths (no file classification), Git selection, commit state, push state, and PR commands are untouched. Process-specific RED cases are applicable: hostile argv (closed grammar refusal), fast exit (handle outcome), Job-name collision/assignment failure (never resume), inherited/live/foreign/ambiguous process (no mutation or signal), API shutdown (owned Job only), and concurrent admission (trigger refusal).

## Migration / Rollout

Migration 032 is atomic, preserves every v31 row, tags inherited active rows `legacy-unowned`, and installs triggers despite overlaps. Recovery is optional and fail-closed. Rollback before migration is code revert; after v32, restore the verified v31 backup rather than down-migrating.

## Open Questions

None.
