# Design: Detect Non-Positive Rowid Guard Blocks

## Technical Approach

Provide an explicit, read-only integrity audit derived from the live SQLite schema. `audit_non_positive_rowids(conn)` discovers `BEFORE INSERT` triggers, reads each guarded table's real `INTEGER PRIMARY KEY` alias, and determines whether the rowid comparison includes `NEW.<alias> > 0`.

For each unqualified guard, the audit queries rowids `<= 0`. It reports `blocked` when planted values exist, `clean` only when every unqualified guard was evaluated and none contains such a value, and `incomplete` when any guarded table or DDL cannot be inspected. Qualified guards are reported as `immune` and are not queried for planted rowids.

The audit is an operator-invoked diagnostic and is never called from `db.connect()`. It does not open a transaction, repair rows, or alter trigger definitions. This keeps the change within the proposal and delta-spec scope: make the denial condition diagnosable without changing migration or startup behavior.

## Architecture Decisions

| Decision | Alternatives considered | Rationale |
|---|---|---|
| Derive trigger, table, and rowid alias from `sqlite_master` and table DDL. | Maintain a table list or assume the alias is `id`. | The schema contains other aliases, and derived discovery covers future matching guards without list drift. |
| Keep the audit explicit and read-only. | Run it during `db.connect()` or repair rows automatically. | Sanctioned writers cannot create the condition; startup must not gain hidden cost or mutation. |
| Fail closed with `incomplete`. | Skip unreadable objects and return `clean`. | A partial inspection cannot prove database health. |
| Classify qualified guards as measured `immune` results. | Treat every matching trigger as vulnerable. | The qualifier prevents omitted-rowid placeholders from matching planted values, and classification lets the reported affected set shrink without code changes. |

## Data Flow

```text
Explicit audit call
  -> read BEFORE INSERT triggers from sqlite_master
  -> read each table DDL and derive its INTEGER PRIMARY KEY alias
  -> qualified guard: add table to immune
  -> unqualified guard: SELECT alias WHERE alias <= 0
  -> return clean | blocked | incomplete report
```

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/storage/rowid_audit.py` | Existing implementation | Defines live-schema discovery, immutable report types, qualification detection, and the explicit audit. |
| `backend/tests/test_storage_rowid_audit.py` | Existing tests | Probes SQLite's placeholder behavior and verifies audit verdicts, derivation coverage, immunity, and read-only operation. |

## Interfaces / Contracts

`audit_non_positive_rowids(conn) -> NonPositiveRowidReport` returns:

- `verdict`: `clean`, `blocked`, or `incomplete`.
- `blocked`: table, trigger, rowid column, and observed non-positive values.
- `uncheckable`: table, trigger, and failure reason.
- `checked`: tables whose unqualified guards were evaluated.
- `immune`: guarded tables carrying the positive-rowid qualifier.

The supporting `inspect_rowid_guards(conn)` contract returns derived `GuardedRowidIdentity` values plus `UncheckableTable` results. The public audit performs `SELECT` statements only and opens no transaction.

## Testing Strategy

| Layer | What to Test | Approach |
|---|---|---|
| Unit | Discovery and verdict classification | Exercise healthy, planted `-1`/`0`, immune, and unreadable-schema cases. |
| Integration | Real SQLite read-only behavior | Run the audit through a genuinely read-only connection and compare database contents. |
| Compatibility | Omitted-rowid placeholder behavior | Probe `NEW.<alias>` directly so a future SQLite semantic change fails with an explanatory assertion. |
| Regression | Detection remains non-trivial | Require the seven reproduced vulnerable tables to remain within the derived pre-repair coverage floor. |

## Threat Matrix

N/A - no routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary.

## Migration / Rollout

No migration required. The audit is an explicit diagnostic API with no feature flag and no automatic startup invocation.

## Later Final-State Context

Migration 028, delivered by `close-priority-backlog-1-6`, later repaired the condition this change detects. That separate work does not alter this change's audit-only scope.

## Open Questions

None.
