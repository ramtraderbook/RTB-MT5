```yaml
schema: gentle-ai.verify-result/v1
evidence_revision: sha256:42e3e10bd9e37b24652654bcd70ac73621d8162fb6f44c46ea6ef970f6c4973e
verdict: pass
blockers: 0
critical_findings: 0
requirements: 6/6
scenarios: 13/13
test_command: C:\Users\Administrator\Desktop\RTB-MT5\.venv\Scripts\python.exe -m pytest -q ; cd frontend ; npm test -- --run
test_exit_code: 0
test_output_hash: sha256:8efce9eb6547ee472c842f0b9e11debc8d6dd9d4b748be1d8af8c55aeff8cf60
build_command: C:\Users\Administrator\Desktop\RTB-MT5\.venv\Scripts\python.exe -m ruff check backend/src backend/tests ; cd frontend ; npm run lint ; npm run build ; git diff --check HEAD
build_exit_code: 0
build_output_hash: sha256:8888fbffd3013ad8270c3e555e9cd682d1459a29adcd64fd45d44258793d26be
```

## Verification Report

**Change**: operator-job-ownership-recovery
**Version**: OpenSpec delta, SQLite schema 32
**Mode**: Standard (strict_tdd=false)

### Completeness
| Metric | Value |
|---|---:|
| Tasks total | 17 |
| Tasks complete | 17 |
| Tasks incomplete | 0 |

### Build & Tests Execution
- Targeted identity proof: 4 passed, including sanctioned consistent recovery, unsanctioned argv refusal, inconsistent fingerprint refusal, incomplete identity refusal, and byte-identical refusal assertions. Exit 0; sha256:1808b62d62b26dbe9d3f1df6be9c70288434ee8c36743baf85bf74410840e69a.
- Focused ownership/recovery/API/schema suite: 77 passed, 1 upstream warning. Exit 0; sha256:d9a6cd0daf53f50891c0548aed36bc2caff6fee8e32910a6172b5c71e3285493.
- Full backend: 5584 passed, 9 real-terminal tests deselected, 1597 upstream warnings. Exit 0; 161.12s; sha256:2ad04301b122241d08a44cfd4fa51b2c93eb239687d0c6356bd79225487cee9a.
- Frontend: 364 passed across 36 files. Exit 0; sha256:8fbf59ac4d2617f9e2737b5eb805ff32d9942d0e9b9fae1471d052e184edbe29.
- Ruff, Oxlint, TypeScript, Vite, and diff check passed; 55 frontend modules built.
- Coverage: not configured.

### Previous Blocker Reverification
The prior #4155 contradiction is resolved. `recovery._blocker` now:
1. applies the same exact sanctioned-root grammar as launch;
2. binds job kind to module;
3. binds candidate, terminal where applicable, and database path to the persisted row/recovery target;
4. reconstructs ProcessInfo from persisted PID, executable, exact list2cmdline(argv), and start time;
5. requires the reconstructed fingerprint to equal persisted command_fingerprint before absence can authorize `lost`.

Runtime tests establish that a valid sanctioned and internally consistent legacy export may become `lost`, while unsanctioned `python -c`, a sanctioned argv paired with another command's fingerprint, and missing identity evidence are refused. Refusal leaves the prepared v32 database file byte-identical and row evidence unchanged.

### Spec Compliance Matrix
| Requirement | Scenario | Runtime evidence | Result |
|---|---|---|---|
| Ownership Precedes Payload Execution | Fast payload is contained | ownership fake/real tests | COMPLIANT |
| Ownership Precedes Payload Execution | Containment setup fails | assignment and collision tests | COMPLIANT |
| Termination Is Ownership-Scoped | API exits with an active tree | shutdown test and Win32 harness from prior/current unchanged implementation | COMPLIANT |
| Termination Is Ownership-Scoped | Foreign process is discovered | recovery blocker tests and structural no-signal scan | COMPLIANT |
| Ownership Does Not Broaden Authority | Structural invariants are scanned | full suite; five roots/no trade/no image-or-discovered-PID kill | COMPLIANT |
| Durable exclusive drive | Unconfirmed drive | API OOS confirmation test | COMPLIANT |
| Durable exclusive drive | Immediate exit completes | handle outcome and real fast-process tests | COMPLIANT |
| Durable exclusive drive | Overlapping drive is refused | API and v32 trigger tests | COMPLIANT |
| Durable exclusive drive | API restarts after ownership loss | named-owner absence restart test | COMPLIANT |
| Conflict-Tolerant Exclusivity Upgrade | Conflicted v31 database upgrades | preservation/upgrade test | COMPLIANT |
| Conflict-Tolerant Exclusivity Upgrade | New overlap is attempted | concurrent insert/reactivation tests | COMPLIANT |
| Offline Legacy Recovery Is Evidence-Preserving | Dead legacy ownership is proven | sanctioned consistent identity success test | COMPLIANT |
| Offline Legacy Recovery Is Evidence-Preserving | Proof is incomplete | queued/live/foreign/unsanctioned/inconsistent/incomplete byte-preservation tests | COMPLIANT |

**Compliance summary**: 13/13 scenarios compliant.

### Correctness and Design Coherence
| Decision | Status | Notes |
|---|---|---|
| Suspended pywin32 ownership before resume | Followed | Job assignment and kill-on-close precede payload execution. |
| Handle-authoritative completion | Followed | Fast exit and tree completion derive from owned handles. |
| No discovered-PID/image termination | Followed | Structural scans and ownership API surface remain restricted. |
| Conflict-tolerant v32 triggers | Followed | Inherited overlaps survive; new overlaps are atomically refused. |
| Exact-command offline recovery | Followed | Shared closed grammar plus row/database/fingerprint bindings. |
| All-or-nothing evidence preservation | Followed | Blockers are collected before writes; rollback and byte-preservation tests pass. |

### Issues Found
**CRITICAL**: None.
**WARNING**: Nine `mt5live`/`real_terminal` tests remain deselected by project policy; no real MT5 terminal was launched.
**SUGGESTION**: None required for this change.

### Verdict
**PASS** â€” all six requirements and thirteen scenarios have passing runtime evidence, the prior recovery-identity blocker is closed, and full regression/static/build validation is green.
## Post-Archive Correction Reverification

The authorized correction changes the proof strength but not the six-requirement
scope. Runtime evidence now additionally covers worker-owned termination,
completion-before-shutdown preservation, shutdown-failure mutex release,
reboot-boundary refusal for an orphan grandchild, byte-identical v31 refusal,
hard-link database identity, active-owner UPDATE enforcement, exact argv path
grammar, and backend/frontend instrument-whitespace refusal.

- Focused: **54 passed**.
- Full backend: **5601 passed, 9 deselected**.
- Structural safety: **148 passed, 5460 deselected**.
- Frontend: **366 passed in 36 files**.
- Ruff, Oxlint, TypeScript, Vite, and diff check: **PASS**.
