# Design: Phase 6 — Approved-Package Freezing

## Technical Approach

New pure module `rtb.campaign.manifest` (canonical manifest builder + `sha256` checksums, mirroring `rtb.storage.ingest.run_hash()`'s canonical-JSON pattern) and one freeze gate `rtb.campaign.approval_gate` — a STRUCTURAL MIRROR of `sensitivity_gate.py`'s guard order and single-transaction atomicity — driving the LAST edge `MONTE_CARLO_PASSED -> APPROVED_FOR_DEMO`. Migration 007 adds one STRICT write-once `approved_packages` table (plus write-once triggers hardening the three Phase-5 evidence tables, which underwrite the trust boundary below). `machine.transition()` gains an APPROVED_FOR_DEMO refusal mirroring its OOS lock (machine.py:88-93), making the freeze gate the SOLE path into the terminal approved state. Unlike every prior gate, the freeze has NO reject branch: it either freezes or fails closed with a typed error — the candidate stays `MONTE_CARLO_PASSED`, retry-safe.

## Architecture Decisions

| Decision | Choice | Rejected alternative | Rationale |
|---|---|---|---|
| **1. Manifest schema + canonical serialization** | Exact structure in Interfaces below. Canonical form = `json.dumps(manifest, sort_keys=True, separators=(",", ":"))`, UTF-8 encoded; `package_sha256 = sha256(canonical_bytes)`. Floats as `repr()` strings; stored `*_json` evidence columns embedded VERBATIM as JSON string values (never parsed/re-dumped); DB surrogate row ids EXCLUDED; `manifest_json` column stores exactly the canonical string, so `sha256(stored bytes) == package_sha256` is verifiable forever | Pretty-printed JSON; re-parsing evidence JSON into nested objects; embedding row ids | Byte-for-byte the `run_hash()` recipe already proven in `ingest.py` — sort_keys + compact separators + repr-floats makes the hash independent of dict insertion order and float-formatting drift. Verbatim embedding snapshots the exact stored evidence bytes (tamper evidence of what the DB actually held); re-serialization could silently normalize tampered bytes. Row ids are not portable across DBs — identity is business keys |
| **2. Gate input = precomputed `code_sha256`** | `freeze_approved_package()` takes a REQUIRED `code_sha256: str` (validated `^[0-9a-f]{64}$`, else plain `ValueError` — caller programming error, Fix-4 convention). Separate read-only helper `hash_ea_source(path) -> str` in `manifest.py`: `stat()` size check BEFORE reading (mirrors `report.py`'s `_MAX_REPORT_SIZE_BYTES` fail-closed bound; `_MAX_EA_SOURCE_SIZE_BYTES = 10 MiB`), streamed 64 KiB chunks, `ValueError` on empty/oversize. The gate does ZERO filesystem I/O | Gate takes a `Path` and hashes internally | Confirmed per steer. Keeps the gate pure-DB (testable without files, mirrors every prior gate's no-I/O shape); the caller decides WHICH artifact identifies the code (.mq5 source vs .ex5) and can hash once for many uses. `hash_ea_source` is `manifest.py`'s ONLY I/O function; the gate never calls it |
| **3. Trust boundary: evidence rows are TRUSTED, not re-verified** | The freeze requires each of the four evidence rows to EXIST with `passed=1` (OOS additionally bound: `oos_results.candidate_id == candidate.id`, same campaign) but does NOT re-run any engine or recompute any aggregate | Re-running `build_walk_forward_result()`/`build_sensitivity_result()`/`run_monte_carlo()` at freeze time | Sound because: (a) each row's SOLE write path is its guarded gate, which already did evidence-binding + aggregate-consistency recompute (`gate-aggregate-trust-hardening`) at write time; (b) the rows are write-once — `UNIQUE(candidate_id)` + repositories immutable-by-omission + the NEW migration-007 `no_update`/`no_delete` triggers on all three Phase-5 evidence tables (oos_results was already trigger-locked in 002) make this structural, not conventional; (c) the freeze gate lacks the raw inputs (deal series, grid backtests) — re-verification is the writers' job, already done. Write-once also makes the outside-transaction evidence reads TOCTOU-free |
| **4. Error taxonomy** | ONE new evidence error `IncompleteApprovalEvidenceError(CampaignError)`: any of the four rows absent, `passed=0`, or mis-bound (OOS row for a different candidate; `candidate.lineage_strategy_id` is None or != `strategy.strategy_id`). Plus `ApprovalFreezeViolationError(CampaignError)` raised by `machine.transition()`'s new refusal | Per-row error types; reusing `SensitivityEvidenceError` | Mirrors `FoldConfinementError`/`SensitivityEvidenceError` convention: one typed, pure, fail-before-any-write error per guard concern. The refusal error mirrors `OOSWriteOnceViolationError`'s shape (a bypass-attempt error, distinct from missing evidence) |
| **5. Migration-007 trigger set** | `approved_packages`: `no_update`, `no_delete`, `one_per_candidate` (second-insert, explicit message — the `oos_results` pattern verbatim), plus `approved_packages_insert_requires_approved_candidate` (BEFORE INSERT, candidate must be `APPROVED_FOR_DEMO` — migration-003's insert-side ownership-guard pattern). ALSO `no_update`/`no_delete` on `monte_carlo_results`, `walk_forward_results`, `sensitivity_results` | A `candidates`-side trigger requiring a package row before `APPROVED_FOR_DEMO` (full OOS insert-first pattern) | The candidates-side trigger is the strongest bind but breaks every existing test helper that raw-UPDATEs candidates to `APPROVED_FOR_DEMO` after seeding only an OOS row (`test_campaign_machine._make_candidate`, `test_campaign_service`, `test_storage_campaigns:980`) — wide blast radius for a raw-SQL-only vector; deferred as follow-up. The insert-side trigger costs nothing (gate inserts AFTER the UPDATE, same transaction) and blocks fabricating package rows for unapproved candidates. Evidence-table hardening is test-safe (grep: no test UPDATEs/DELETEs those tables) and is what makes decision 3's "write-once" claim structural |
| **6. transition() refusal** | New guard 2.5 in `machine.transition()`, directly after the OOS lock: `if target is CandidateState.APPROVED_FOR_DEMO: raise ApprovalFreezeViolationError(...)` — unconditional, regardless of `CANDIDATE_TRANSITIONS` (edge stays in the table, same reasoning as the OOS edge: correct graph shape for readers; the guard lives in `machine.py`) | Removing the edge from the table | CONFIRMED existing tests drive this edge via `transition()` and MUST be updated: `test_campaign_integration.py:345-359` (happy path's last hop) and `test_campaign_machine.py`'s exhaustive matrix (legal-edge branch). Matrix gains an APPROVED_FOR_DEMO-target special-case branch mirroring its existing OUT_OF_SAMPLE_PASSED branch |

## Data Flow

    caller: hash_ea_source(ea_path) [manifest.py's ONLY I/O; size-bounded, streamed] ──► code_sha256
        │
        ▼
    freeze_approved_package(conn, campaign, candidate, strategy, code_sha256, usage, now_utc)
      0. ownership guard (candidate.campaign_id == campaign.id) ──► CandidateOwnershipError
      0.2 identity guard (lineage_strategy_id == strategy.strategy_id, non-None) ──► IncompleteApprovalEvidenceError
      0.3 code_sha256 format guard (64 lowercase hex) ──► ValueError
      1. conn.in_transaction fail-loud ──► RuntimeError  [cheap, before any DB read]
      2. evidence guard [outside txn — sound: rows write-once]:
         OOSResultRepository.get(campaign.id)          — exists, passed=1, candidate_id == candidate.id
         WalkForwardResultRepository.get(candidate.id) — exists, passed=1
         SensitivityResultRepository.get(candidate.id) — exists, passed=1
         MonteCarloResultRepository.get(candidate.id)  — exists, passed=1
         any violation ──► IncompleteApprovalEvidenceError, no mutation
      3. build_manifest(...) [pure] ──► canonical_manifest_json ──► package_sha256
      4. enforce_campaign_limits()  [STANDALONE, before atomic block — montecarlo/sensitivity gate ordering]
      5. ONE with transaction(conn):
           fresh campaign ACTIVE guard ──► CampaignClosedError
           fresh candidate MONTE_CARLO_PASSED guard ──► IllegalTransitionError
           (MONTE_CARLO_PASSED, APPROVED_FOR_DEMO) in CANDIDATE_TRANSITIONS ──► IllegalTransitionError
           UPDATE candidates SET state='APPROVED_FOR_DEMO'  [plain UPDATE — migration-002 trigger fires]
           transition_log append (reason or "approval:frozen")
           ApprovedPackageRepository.insert(...)  [nesting-aware; AFTER the UPDATE so the
             migration-007 insert trigger sees APPROVED_FOR_DEMO]
      NO FAIL branch: freeze succeeds or raises typed error; candidate never rejected here. Retry-safe.

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/campaign/manifest.py` | Create | `MANIFEST_VERSION = 1`, pure `build_manifest()`, `canonical_manifest_json()`, `package_sha256()`; I/O-only `hash_ea_source()` |
| `backend/src/rtb/campaign/approval_gate.py` | Create | `freeze_approved_package()` + pure `_validate_approval_evidence()` |
| `backend/src/rtb/campaign/errors.py` | Modify (additive) | `IncompleteApprovalEvidenceError`, `ApprovalFreezeViolationError` |
| `backend/src/rtb/campaign/machine.py` | Modify | Guard 2.5: unconditional APPROVED_FOR_DEMO refusal |
| `backend/src/rtb/storage/schema.py` | Modify (additive) | Migration 007 only; `user_version` 6→7; 001-006 byte-identical |
| `backend/src/rtb/storage/campaigns.py` | Modify (additive) | `ApprovedPackageRecord` + `ApprovedPackageRepository` (nesting-aware `insert`/`get`) |
| `backend/tests/test_storage_schema_migration_006.py` | Modify | Widen `latest_version() == 6` → `>= 6`; exact-tuple/fresh-connect assertions pinned via `target_version=6` (the 004-file precedent) |
| `backend/tests/test_campaign_machine.py` | Modify | Matrix special-case branch for APPROVED_FOR_DEMO target |
| `backend/tests/test_campaign_integration.py` | Modify | Happy path's last hop via `freeze_approved_package()` (seeds the three gate-evidence rows via repositories) |

## Interfaces / Contracts

```python
# manifest.py — logical field order below; canonical bytes use sort_keys anyway
manifest = {
  "manifest_version": 1,
  "identity": {                      # exact run_hash() "binding" key set, from Strategy row
    "strategy_id": str, "version": int, "magic_number": int,
    "symbol": str, "timeframe": str,
  },
  "candidate": {
    "candidate_id": str,             # business key, never row id
    "campaign_id": str,              # campaign.campaign_id business key
    "params_json": str,              # candidates.params_json VERBATIM
    "generation": int, "optimization_passes": int, "parameter_count": int,
    "complexity_score": repr(float), "created_at_utc": str,
  },
  "code_sha256": str,                # also duplicated into its own column for queries
  "evidence": {                      # stored columns verbatim; floats repr(); passed as int 1
    "oos":          {"passed": 1, "backtest_id": int | None, "metrics_json": str,
                     "recorded_at_utc": str},
    "walk_forward": {"passed": 1, "fold_windows_json": str, "fold_metrics_json": str,
                     "profitable_fold_fraction": repr(float),
                     "max_fold_profit_share": repr(float), "recorded_at_utc": str},
    "sensitivity":  {"passed": 1, "base_params_json": str, "grid_points_json": str,
                     "grid_metrics_json": str, "robust_point_fraction": repr(float),
                     "baseline_net_profit": repr(float), "evaluation_from_utc": str,
                     "evaluation_to_utc": str, "recorded_at_utc": str},
    "monte_carlo":  {"passed": 1, "backtest_id": int | None,
                     "real_max_drawdown": repr(float), "result_json": str,
                     "recorded_at_utc": str},
  },
}
# canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))  # ensure_ascii default
# package_sha256 = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

def build_manifest(*, strategy: Strategy, campaign: Campaign, candidate: Candidate,
                   code_sha256: str, oos: OOSResult, walk_forward: WalkForwardResultRecord,
                   sensitivity: SensitivityResultRecord,
                   monte_carlo: MonteCarloResultRecord) -> dict: ...   # pure
def hash_ea_source(path: Path) -> str: ...   # read-only, stat-before-read, 10 MiB bound, streamed

def freeze_approved_package(conn, *, campaign, candidate, strategy, code_sha256: str,
                            usage, now_utc: str, reason: str = ""
                            ) -> tuple[Candidate, ApprovedPackageRecord]: ...
```

Migration 007 (`user_version` 6→7, append-only):

```sql
CREATE TABLE approved_packages (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates (id),
    manifest_json TEXT NOT NULL,        -- the exact canonical bytes package_sha256 covers
    code_sha256 TEXT NOT NULL,
    package_sha256 TEXT NOT NULL,
    recorded_at_utc TEXT NOT NULL
) STRICT;

CREATE TRIGGER approved_packages_no_update BEFORE UPDATE ON approved_packages
BEGIN SELECT RAISE(ABORT, 'approved_packages is write-once: UPDATE forbidden'); END;
CREATE TRIGGER approved_packages_no_delete BEFORE DELETE ON approved_packages
BEGIN SELECT RAISE(ABORT, 'approved_packages is write-once: DELETE forbidden'); END;
CREATE TRIGGER approved_packages_one_per_candidate BEFORE INSERT ON approved_packages
WHEN EXISTS (SELECT 1 FROM approved_packages WHERE candidate_id = NEW.candidate_id)
BEGIN SELECT RAISE(ABORT, 'approved_packages is write-once: candidate already frozen'); END;
CREATE TRIGGER approved_packages_insert_requires_approved_candidate
BEFORE INSERT ON approved_packages
WHEN NOT EXISTS (SELECT 1 FROM candidates
                 WHERE id = NEW.candidate_id AND state = 'APPROVED_FOR_DEMO')
BEGIN SELECT RAISE(ABORT,
    'approved_packages insert requires candidate in APPROVED_FOR_DEMO state'); END;

-- decision 5: make the freeze's trust boundary structural (no_update + no_delete,
-- same two-trigger pair, for each of:)
--   monte_carlo_results, walk_forward_results, sensitivity_results
```

## Testing Strategy

| Layer | What to Test | Approach |
|---|---|---|
| Unit | Canonical manifest + checksum | INDEPENDENT hand-derived oracle (golden-masking lesson): test hand-writes the exact expected canonical JSON string literal for a tiny fixture and asserts `canonical_manifest_json()` equals it byte-for-byte AND `package_sha256` equals `sha256` of that hand-typed literal — never asserts the function against its own output |
| Unit | Determinism | Same inputs → identical bytes/hash across calls; inputs constructed with SHUFFLED dict insertion orders → identical canonical bytes; any single field change → different hash |
| Unit | `hash_ea_source` | Streamed hash equals `hashlib` oracle over the same bytes; empty file and over-bound file fail closed BEFORE read; read-only (no mtime/content change) |
| Unit | Guards | `code_sha256` format `ValueError`; identity-binding and each of the 4 missing/failed/mis-bound evidence cases → `IncompleteApprovalEvidenceError`, zero mutation |
| Integration | Gate | Freeze happy path (state + log + package row, one transaction); atomicity/retry-safety (mid-write failure → candidate still MONTE_CARLO_PASSED, no orphan rows); `in_transaction` fail-loud; ownership; NO reject branch (campaign never touched); migration-002 OOS trigger still fires |
| Integration | Migration 007 | 6→7 bump; 001-006 golden-hash byte-identical (006 pin re-asserted); all approved_packages triggers; evidence-table `no_update`/`no_delete` triggers; upgrade-from-v6 database |
| Integration | Machine refusal | `transition()` to APPROVED_FOR_DEMO → `ApprovalFreezeViolationError`, no mutation (matrix branch) |
| Structural | Safety | Source-scan test stays green; no MT5 symbols anywhere in new modules |

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary. `hash_ea_source()` is a read-only, size-bounded local file read (no execution, no launch path).

## Migration / Rollout

Migration 007 is additive/forward-only; downgrade rejected as before. Rollback = revert the two new campaign modules + machine guard; already-frozen rows remain (write-once) but are inert. ROADMAP follow-up (a) marked resolved on archive.

## Open Questions

- [ ] Should a later change add the `candidates`-side trigger (APPROVED_FOR_DEMO requires a package row — full OOS insert-first pattern)? Deferred: closes the raw-SQL vector but requires reworking three test helpers (decision 5).
- [ ] `code_sha256` is declared over whichever artifact the caller hashes (.mq5 vs .ex5) — Phase 7 (System B consumption) should pin WHICH artifact class is authoritative before first real freeze.
