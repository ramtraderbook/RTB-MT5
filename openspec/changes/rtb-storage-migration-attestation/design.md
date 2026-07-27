# Design: Storage Migration Attestation (R2-C7)

## Technical Approach

Migration 019 creates a write-once `schema_migrations` ledger. SQLite has no `sha256()`, so `apply_migrations()` computes hashes/timestamps in Python and inlines them as literals into the SAME `BEGIN IMMEDIATE…COMMIT` script it already builds — the ledger row and the migration commit or roll back together. Migration 019's application additionally performs one-shot adoption of the pre-existing schema (verify-then-backfill). Verification runs at migration time and via an explicit audit call — never on plain connect.

## Architecture Decisions

### Decision 1: Ledger DDL (migration 019 static script)

House style: STRICT table, CHECK-equality invariants (migration 015 shape), `no_update`/`no_delete`/`no_reinsert_existing` triggers (migrations 007/011/015 shapes), single-string-literal RAISE messages (3.45 floor).

```sql
CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY,        -- one row per applied/attested migration
    script_sha256 TEXT NOT NULL,        -- sha256 of the raw _MIGRATION_0NN constant text
    schema_sha256 TEXT NOT NULL,        -- canonical sqlite_master hash (see Decision 2)
    applied_at_utc TEXT NOT NULL,       -- Python-supplied; backfilled rows carry ADOPTION time
    source TEXT NOT NULL CHECK (source IN ('executed','backfilled','blessed')),
    -- Structural bootstrap honesty: the ledger cannot witness events before its
    -- own creation, so the schema itself refuses an 'executed' claim for any
    -- pre-genesis version (019 is this ledger's fixed, pinned genesis forever).
    CHECK ((source = 'executed') = (version >= 19)),
    -- 'blessed' exists only for the adoption terminal row (see Decision 3).
    CHECK (source <> 'blessed' OR version = 18)
) STRICT;

CREATE TRIGGER schema_migrations_no_update BEFORE UPDATE ON schema_migrations
BEGIN SELECT RAISE(ABORT, 'schema_migrations rows are write-once: UPDATE forbidden'); END;

CREATE TRIGGER schema_migrations_no_delete BEFORE DELETE ON schema_migrations
BEGIN SELECT RAISE(ABORT, 'schema_migrations rows are write-once: DELETE forbidden'); END;

CREATE TRIGGER schema_migrations_no_reinsert_existing BEFORE INSERT ON schema_migrations
WHEN EXISTS (SELECT 1 FROM schema_migrations WHERE version = NEW.version)
BEGIN SELECT RAISE(ABORT,
    'schema_migrations are write-once: a row for this version already exists'); END;
```

The static 019 constant contains ONLY the above (golden-pinnable). All INSERTs are wrapper-injected (dynamic values).

### Decision 2: What is hashed, and the canonicalization rule

| Hash | Rule | Threat closed |
|------|------|---------------|
| `script_sha256` | `sha256(constant_text.encode())` over the raw `_MIGRATION_0NN` constant — byte-identical to the existing golden convention (`test_storage_schema_migration_006.py::_sha256`), so ledger rows 1–6+ cross-check against `_MIGRATION_00X_GOLDEN_SHA256`. Wrapper text (BEGIN/user_version/COMMIT/ledger INSERT) is NOT hashed. | DB migrated by a different `MIGRATIONS` revision; ledger tamper (audit recomputes from codebase constants — build-independent). |
| `schema_sha256` | Canonical `sqlite_master` hash, below. | Post-hoc hand edits to the live schema, caught at migration time or audit. |

```python
def canonical_schema_sha256(conn: sqlite3.Connection) -> str:
    rows = conn.execute(
        "SELECT type, name, tbl_name, COALESCE(sql, '') FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
    ).fetchall()
    payload = "\x1e".join("\x1f".join(r) for r in rows)
    return hashlib.sha256(payload.encode()).hexdigest()
```

`NOT LIKE 'sqlite_%'` excludes autoindexes and `sqlite_stat*` (a stray `ANALYZE` must not fail attestation). **Build-drift rule**: every GATING comparison is same-process — canonical hash of the live DB vs. canonical hash of an in-memory replay of the raw `MIGRATIONS` constants (no wrapper, no ledger), same SQLite build on both sides. Stored `schema_sha256` values are point-in-time forensic evidence from the applying process and are NEVER a cross-build gate.

### Decision 3: Adoption of an existing pre-019 database

**Choice**: verify-then-adopt, uniform rule, inside 019's transaction.

When 019 is pending (live version v ≤ 18; migrations v+1..18 execute first, unledgered — the table does not exist yet):

1. BEFORE building 019's script: replay constants 1..18 in memory, compare canonical hashes vs. live. (TOCTOU with a racer is benign — the loser's script fails at `CREATE TABLE` and takes the existing re-check path.)
2. **Match** → wrapper script = 019 DDL + backfill INSERTs for 1..18 (`source='backfilled'`, `script_sha256` = current codebase constants, `schema_sha256` = per-version replay lineage hashes, `applied_at_utc` = adoption time) + 019's own `'executed'` row + version bump — one transaction; adoption is atomic and unrepeatable.
3. **Mismatch** → raise `SchemaAttestationMismatchError` BEFORE any SQL executes (same no-mutation discipline as `SchemaDowngradeError`). The DB stays at v18, no ledger.
4. **Override**: `apply_migrations(conn, adopt_mismatched_schema=True)` — rows 1..17 `'backfilled'` as above; row 18 `source='blessed'` with `schema_sha256` = the OBSERVED live canonical hash (recording reality; the divergence from the recomputable canonical value is the blessed drift, permanently visible).

**Override shape — API argument, env var rejected**: an env var is ambient, process-wide, sticky, and invisible to review; System A runs unattended, so a lingering env var would silently bless every future drift. The kwarg forces a deliberate one-shot operator action (raw `sqlite3.connect` + `apply_migrations(...)` runbook snippet; `db.connect()` is deliberately NOT given the parameter) and leaves a permanent `'blessed'` row.

Fresh DBs take the identical path (replay trivially matches) — no special case.

### Decision 4: Bootstrap honesty

- Every pre-019 version is `'backfilled'`/`'blessed'` — even on a fresh DB where THIS process executed 1..18 moments earlier. The ledger cannot witness events before its own creation; the `(source='executed') = (version>=19)` CHECK makes the schema refuse the stronger claim structurally, not by comment.
- 019's own `'executed'` row is self-reported by the transaction that creates the ledger; the migration comment states plainly that a ledger cannot attest its own genesis. Trust root remains the codebase + test-side golden pins.
- Backfilled rows' comments/spec language: schema EQUIVALENCE at adoption time, never execution history; intermediate (1..17) hashes are replay-derived lineage constants, not observations.

### Decision 5: Concurrency (R1 cold-start race stays closed)

The ledger INSERT rides inside the migration's own `BEGIN IMMEDIATE` script — `recorded == executed` by construction. Race replay: two processes at v18 both attempt 019; the loser blocks at `BEGIN IMMEDIATE` (busy_timeout 5000), then its `CREATE TABLE` fails ("already exists") → `conn.rollback()` → existing re-check sees `current >= 19` → no-op, no spurious failure, exactly one ledger row set (the winner's, committed atomically). For any later migration, if its DDL somehow succeeded after a concurrent commit, the ledger PK on `version` aborts the transaction — the ledger is an ADDITIONAL structural double-apply lock feeding the same re-check path. The post-loop verification compare is skipped when the live `user_version` exceeds this codebase's `latest_version()` (a newer-codebase racer is ahead; verifying its schema is not our job).

### Decision 6: Where verification runs

**Confirmed: not on plain connect.** `connect()` is the hot path (every process start, every test); a DB no writer touched cannot drift between connects, and audits are explicit acts in this codebase (System-B philosophy). Verification runs:

1. Inside `apply_migrations()`, only when this call actually applied a migration: one final live-vs-replay compare (one in-memory replay, milliseconds; zero cost on the no-op connect path). Mismatch → `SchemaAttestationMismatchError` documenting that the migrations ARE committed — detection, not prevention.
2. `verify_migration_attestation(conn)` (explicit audit): checks ledger presence (absent on a ≥19 DB → `MigrationLedgerMismatchError`), exact row coverage 1..user_version, per-row `script_sha256` vs. current constants, live-vs-replay schema hash; returns a frozen `AttestationReport` (verdict `'verified'` | `'verified-blessed-genesis'`, executed/backfilled counts) or raises the typed errors above.

## Data Flow

    apply_migrations(conn, adopt_mismatched_schema=False)
        │  pending includes 019?
        ├─ yes → replay 1..18 in-memory ── hash compare vs live ──┐
        │         match → backfill SQL      mismatch → raise / bless
        └─ per version ≥ 19: script = BEGIN IMMEDIATE; DDL;
             [backfill]; INSERT schema_migrations(...literals...);
             PRAGMA user_version; COMMIT   ← single transaction
        └─ post-loop (if applied anything): live vs replay → typed error on drift

## File Changes

| File | Action | PR | Est. lines |
|------|--------|----|-----------|
| `backend/src/rtb/storage/schema.py` | Modify: 019 constant (~70 incl. comments), `MIGRATIONS` entry, `apply_migrations` wiring + kwarg (~90) | PR1 | ~160 |
| `backend/src/rtb/storage/attestation.py` | Create: `canonical_schema_sha256`, `script_sha256`, replay, backfill-SQL builder | PR1 | ~130 |
| `backend/src/rtb/storage/errors.py` | Modify: `SchemaAttestationMismatchError`, `MigrationLedgerMismatchError` | PR1 | ~45 |
| `backend/tests/test_storage_schema_migration_019.py` | Create: golden pin + structural + adoption + race + atomicity | PR1 | ~280 |
| `backend/src/rtb/storage/attestation.py` | Extend: `verify_migration_attestation` + `AttestationReport` | PR2 | ~90 |
| `backend/tests/test_storage_attestation.py` | Create: verify paths (verified/blessed/mismatch/coverage) | PR2 | ~180 |
| `openspec/.../specs/*` | Spec deltas (`storage-migration-attestation` new, `storage-transactions` delta) | PR2 | docs |

Import direction: `attestation.py` imports `schema` at top; `schema.apply_migrations` uses a function-local import of the pure helpers (documented cycle-breaker). `db.py` unchanged.

**Budget honesty**: PR1 ≈ 550–620 at house comment/test density — it CANNOT fit 400, because append-only migrations make 019 + adoption inseparable (a 019 shipped without backfill permanently strands adopted DBs). Recommended: 2-PR chain with an explicit `size:exception` on PR1. Fallback slice if the exception is refused: split PR1's adversarial tests (race, bless forensics, fault-injected atomicity) into an immediate chained PR1b (~200 lines), leaving PR1a ≈ 400.

## Testing Strategy

| Layer | What | Approach |
|-------|------|----------|
| Golden | `_MIGRATION_019_GOLDEN_SHA256` pin; prior pins re-asserted | New per-migration test file, house convention |
| Structural | STRICT, CHECKs (`executed⇔≥19`, blessed⇔18, source domain), UPDATE/DELETE/`INSERT OR REPLACE` refused | Raw-SQL adversarial, migration-015 test shape |
| Atomicity | Fault-injected failing ≥19 script → no ledger row, version unchanged | Monkeypatched `MIGRATIONS` tail |
| Adoption | Clean v18 replay-built DB → backfilled+verified; tampered v18 (stray table/trigger) → typed refusal, zero mutation; bless → row-18 `'blessed'` with observed hash | Build v18 by raw replay, tamper, apply 019 |
| Race | Two connections cold-start → winner ledgers, loser no-ops, single row-set | Existing R1 race-test pattern |
| Cross-check | Ledger `script_sha256` rows 1–6 == existing golden constants | Direct equality |
| Safety | Structural source-scan unaffected; no Capability change | Existing test suite |

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary. Pure in-process SQLite DDL + hashing.

## Migration / Rollout

Migration 019 is additive and self-adopting (Decision 3). Rollback = revert commits; pre-019 DBs unaffected; post-019 DBs keep an inert extra table (downgrade already refused by `SchemaDowngradeError`). Existing write-once tables/triggers untouched; safety invariant untouched (no trade capability, no MCP surface).

## Open Questions

None blocking.
