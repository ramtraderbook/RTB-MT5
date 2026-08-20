# Delta for Storage Migration Attestation

## ADDED Requirements

### Requirement: Non-positive Rowid Audit Is Explicit, Derived, and Fail-Closed

The system MUST provide an explicit `audit_non_positive_rowids(conn)` integrity
audit. It MUST use read-only queries, MUST NOT open a transaction or mutate the
database, and MUST NOT run from `db.connect()`. The audit MUST derive guarded
tables, trigger names, and each table's actual `INTEGER PRIMARY KEY` alias from
the live schema rather than a hand-maintained list. A guard qualified with
`NEW.<alias> > 0` MUST be reported as `immune`; an unqualified guarded arm MUST
be checked for rowids `<= 0`. The verdict MUST be `clean` only when every
unqualified guard was evaluated and no such row exists, `blocked` when a
non-positive rowid is found, and `incomplete` whenever any guarded table cannot
be evaluated. An incomplete audit MUST name each table and reason and MUST NOT
be reported as clean.

#### Scenario: A planted rowid is diagnosed on a legacy schema

- GIVEN a pre-repair schema whose guarded table contains rowid `-1` or `0`
- WHEN `audit_non_positive_rowids()` runs
- THEN it returns `blocked` with the table, trigger, rowid column, and values
- AND a subsequent production-style insert is refused by that guard

#### Scenario: A healthy legacy database is clean

- GIVEN a schema with unqualified guards and no non-positive rowids
- WHEN the explicit audit runs
- THEN it returns `clean` and lists the guarded tables it examined

#### Scenario: Corrected guards are measured as immune

- GIVEN a guarded table whose rowid arm contains `NEW.<alias> > 0`
- WHEN the audit runs
- THEN that table appears in `immune`, is not checked for planted rowids, and
  legitimate inserts remain possible even if a non-positive rowid is planted

#### Scenario: An unreadable guarded table fails closed

- GIVEN a trigger whose guarded table or DDL cannot be read
- WHEN the audit runs
- THEN it returns `incomplete` and names the table and reason
- AND it does not return `clean`

#### Scenario: The audit works on a read-only connection

- GIVEN a genuinely read-only SQLite connection to a healthy database
- WHEN the explicit audit runs
- THEN it completes without a write or transaction and returns the derived
  verdict without changing database contents
