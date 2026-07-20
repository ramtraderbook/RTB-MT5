# Design: State-Machine Structural Hardening (airtight robustness chain)

## Technical Approach

Mirror the two settled locks EXACTLY, three more times. Each robustness gate moves its evidence INSERT to before the candidate UPDATE inside its existing single `with transaction(conn):` block (the `record_oos_result()` / post-Judgment-Day freeze-gate discipline — approval_gate.py step (e) inserts the package FIRST for precisely this reason). Migration 008 then adds six triggers closing both forge directions: three BEFORE INSERT insert-origin guards on the evidence tables (migration-003's `oos_results_insert_requires_owned_optimized_candidate` shape) and three BEFORE UPDATE evidence-required guards on `candidates` (migration-002/007's `candidates_*_requires_*` shape). `machine.transition()` gains three unconditional refusals (guards 2.6-2.8, mirroring guards 2/2.5) raising one shared `RobustnessGateWriteOnceViolationError`. A standing RAISE-lint test pins the SQLite-<3.47 single-string-literal rule. Everything is additive; no gate criterion, manifest, freeze, or real-terminal code changes.

## Architecture Decisions

### Decision 1: Per-gate statement reordering (identical across all three gates)

**Choice**: Everything BEFORE the transaction is UNCHANGED: ownership guard → confinement/evidence guard → aggregate-consistency guard → `conn.in_transaction` fail-loud → criterion → `enforce_campaign_limits()` (standalone). Inside `with transaction(conn):`, the ONLY change is moving the evidence insert from last position (current step g) to directly after the table-legality check:

1. Fresh campaign `ACTIVE` guard → `CampaignClosedError` (unchanged)
2. Fresh candidate PRIOR-state guard → `IllegalTransitionError` (unchanged; PRIOR = `OUT_OF_SAMPLE_PASSED` / `WALK_FORWARD_PASSED` / `SENSITIVITY_PASSED` for WF/sensitivity/MC respectively)
3. `(PRIOR, target)` in `CANDIDATE_TRANSITIONS` → `IllegalTransitionError` (unchanged)
4. **`{WalkForward,Sensitivity,MonteCarlo}ResultRepository.insert(...)`** — MOVED HERE. Candidate still holds PRIOR state (step 2 just confirmed it fresh; nothing between mutates it), so the new migration-008 insert-origin trigger is satisfied. Runs on BOTH pass and fail paths (the row carries `passed=0` on fail, exactly like `record_oos_result()`'s fail path); the insert-origin trigger does not inspect `passed`.
5. `UPDATE candidates SET state = ?` (unchanged position relative to log/fail writes). Migration-002's `candidates_oos_passed_requires_passed_result` still fires and still finds the same-campaign passed=1 `oos_results` row (untouched by this change). The NEW candidates-side trigger fires only when target is the PASSED state and finds the passed=1 row inserted in step 4 — same transaction, so the trigger's `EXISTS` subquery sees it. No deadlock.
6. Candidate `transition_log` append (unchanged)
7. FAIL path only (all three gates — KEPT): `UPDATE campaigns SET state = 'CAMPAIGN_REJECTED'` + campaign-level `transition_log` append (unchanged; target is `CANDIDATE_REJECTED`, so no new trigger fires on step 5 in this branch)

**Alternatives considered**: insert between candidate UPDATE and fail branch (deadlocks against the new candidates-side trigger — the exact `approved_packages_insert_requires_approved_candidate` deadlock migration 007's DEVIATION NOTE documents and forbids re-introducing); insert before the fresh-state guards (a guard failure would then need a rollback; today a guard failure leaves nothing to roll back — keep that property).
**Rationale**: Byte-mirrors the two shipped insert-before-update precedents. Statement SET is identical, only order changes → atomicity, rollback, and retry-safety guarantees carry over verbatim (same one transaction). The aggregate-consistency guard stays pre-transaction and is UNAFFECTED: it recomputes from the caller-supplied result OBJECT (`build_*_result()` / `run_monte_carlo()`), never reads the evidence tables, so insert timing is invisible to it. Bonus property: after migration 008, the DB itself enforces this ordering — a regression that re-inserts AFTER the update aborts the legitimate gate loudly (insert-origin trigger sees the already-advanced state), it can never silently rot.
**Note**: the gates do not wrap the insert's `sqlite3.IntegrityError` the way `record_oos_result()` wraps its race case; no new wrapping is added — a duplicate evaluation still fails earlier, at the fresh PRIOR-state guard (the candidate has already left PRIOR), exactly as today.

### Decision 2: Migration 008 (B) — insert-origin triggers, exact SQL

**Choice**: Three BEFORE INSERT triggers mirroring migration-003's WHEN shape. Evidence tables carry only `candidate_id` (no `campaign_id` column — migrations 004/005/006), so the WHEN matches on candidate state only; campaign binding is already transitively enforced (the candidate's own post-OOS state required a same-campaign passed=1 `oos_results` row via migration 002):

```sql
CREATE TRIGGER walk_forward_results_insert_requires_oos_passed_candidate
BEFORE INSERT ON walk_forward_results
WHEN NOT EXISTS (
    SELECT 1 FROM candidates
    WHERE id = NEW.candidate_id
      AND state = 'OUT_OF_SAMPLE_PASSED'
)
BEGIN
    SELECT RAISE(ABORT,
        'walk_forward_results insert requires candidate in OUT_OF_SAMPLE_PASSED state');
END;

CREATE TRIGGER sensitivity_results_insert_requires_walk_forward_passed_candidate
BEFORE INSERT ON sensitivity_results
WHEN NOT EXISTS (
    SELECT 1 FROM candidates
    WHERE id = NEW.candidate_id
      AND state = 'WALK_FORWARD_PASSED'
)
BEGIN
    SELECT RAISE(ABORT,
        'sensitivity_results insert requires candidate in WALK_FORWARD_PASSED state');
END;

CREATE TRIGGER monte_carlo_results_insert_requires_sensitivity_passed_candidate
BEFORE INSERT ON monte_carlo_results
WHEN NOT EXISTS (
    SELECT 1 FROM candidates
    WHERE id = NEW.candidate_id
      AND state = 'SENSITIVITY_PASSED'
)
BEGIN
    SELECT RAISE(ABORT,
        'monte_carlo_results insert requires candidate in SENSITIVITY_PASSED state');
END;
```

**Alternatives considered**: also requiring `passed` semantics or campaign joins at insert time (the tables have no campaign column; over-constraining diverges from the 003 mirror). **Rationale**: closes the forge at its origin — a nonexistent candidate, or one at any state other than the gate's own PRIOR state, cannot receive evidence. The WHEN also implicitly rejects inserts for candidates already PAST the gate (write-once dedup beyond `UNIQUE(candidate_id)`). All RAISE messages are single string literals (no `||`).

### Decision 3: Migration 008 (D) — candidates-side evidence-required triggers, exact SQL

**Choice**: Three BEFORE UPDATE triggers on `candidates`, mirroring `candidates_approved_for_demo_requires_package` / migration-002's naming and shape. PASSED states ONLY — `CANDIDATE_REJECTED` is deliberately unguarded (rejection must stay reachable from every non-terminal state with no evidence, and the fail path writes `passed=0` evidence):

```sql
CREATE TRIGGER candidates_walk_forward_passed_requires_passed_result
BEFORE UPDATE ON candidates
WHEN NEW.state = 'WALK_FORWARD_PASSED'
 AND NOT EXISTS (
     SELECT 1 FROM walk_forward_results WHERE candidate_id = NEW.id AND passed = 1
 )
BEGIN SELECT RAISE(ABORT,
    'candidate needs a passed=1 walk_forward_results row to enter WALK_FORWARD_PASSED');
END;

CREATE TRIGGER candidates_sensitivity_passed_requires_passed_result
BEFORE UPDATE ON candidates
WHEN NEW.state = 'SENSITIVITY_PASSED'
 AND NOT EXISTS (
     SELECT 1 FROM sensitivity_results WHERE candidate_id = NEW.id AND passed = 1
 )
BEGIN SELECT RAISE(ABORT,
    'candidate needs a passed=1 sensitivity_results row to enter SENSITIVITY_PASSED');
END;

CREATE TRIGGER candidates_monte_carlo_passed_requires_passed_result
BEFORE UPDATE ON candidates
WHEN NEW.state = 'MONTE_CARLO_PASSED'
 AND NOT EXISTS (
     SELECT 1 FROM monte_carlo_results WHERE candidate_id = NEW.id AND passed = 1
 )
BEGIN SELECT RAISE(ABORT,
    'candidate needs a passed=1 monte_carlo_results row to enter MONTE_CARLO_PASSED');
END;
```

**Rationale**: with Decision 1's reordering, the legitimate gate's UPDATE always finds the row it just inserted → no deadlock (Decision 1 step 5). Combined with Decision 2, the chain is airtight BOTH directions at every edge up to the already-locked `APPROVED_FOR_DEMO`: state requires passed=1 evidence (002/008-D/007), evidence requires exact prior state (003/008-B/007's full-evidence insert guard). By induction, ANY candidate at state S — regardless of write path, raw SQL included — carries the complete passed evidence chain up to S. The only unguarded writes remain `IDEA` creation and `CANDIDATE_REJECTED`.

### Decision 4: (A) transition() refusals + shared error

**Choice**: One new `RobustnessGateWriteOnceViolationError(CampaignError)` in `errors.py` (exported in `__all__`, module-docstring entry), plus THREE refusal blocks in `machine.transition()` as guards 2.6/2.7/2.8 — directly after the guard-2.5 `APPROVED_FOR_DEMO` refusal, before `enforce_campaign_limits()` and the table lookup — each mirroring the existing `if target is CandidateState.X: raise ...` shape with a message naming the sole sanctioned path (`evaluate_walk_forward_gate()` / `evaluate_sensitivity_gate()` / `evaluate_monte_carlo_gate()`). Edges STAY in `CANDIDATE_TRANSITIONS` (same reasoning as the OOS and approval edges: correct graph shape for readers; the guard lives in `machine.py`).
**Alternatives considered**: per-state error classes (rejected — `AggregateMismatchError` set the one-shared-error-across-the-three-gates precedent); one combined `in {...}` membership block (rejected — three blocks mirror guards 2/2.5's shape and give each state its own sole-path message).
**Rationale**: gates issue their own UPDATEs and never call `transition()` → zero production impact; this closes the last non-gate write path through the sanctioned API.

### Decision 5: (C) RAISE-lint test

**Choice**: In `test_storage_schema.py` (home of the structural schema tests): read `schema.py` source (`inspect.getsource(schema)`), locate every `RAISE(` occurrence, and walk forward with a tiny quote-aware paren-depth scanner (tracking `'` string state so a `(`/`)` inside a message literal cannot desync) to its matching `)`; assert `||` never appears inside any such span. ALSO assert the occurrence count is ≥ the current count (~40) so a broken scanner that matches nothing can never green-wash.
**Rationale**: SQLite < 3.47 parses `RAISE(ABORT, expr)` only for a single string literal; supported floor is >= 3.45 (migration-007 header comment). A naive `[^)]*` regex would desync on a parenthesized message; the scanner is ~15 lines and exact.

### Decision 6: Fixture-rewrite strategy (per file)

**Shared principle — "correctly-staged raw staircase"**: keep raw-SQL helpers, but interleave insert-then-update per rung, mirroring the real gate order: `OPTIMIZED` → insert oos(passed=1) → `OUT_OF_SAMPLE_PASSED` → insert walk_forward(passed=1) → `WALK_FORWARD_PASSED` → insert sensitivity(passed=1) → `SENSITIVITY_PASSED` → insert monte_carlo(passed=1) → `MONTE_CARLO_PASSED` → [insert approved_packages → `APPROVED_FOR_DEMO`]. The full staircase is now the ONLY way to construct advanced states — which is itself the property under test. Gate-driven construction is reserved for the E2E only (storage/machine tests importing campaign gates would invert layering).

| File | Approach |
|---|---|
| `test_campaign_machine.py` | Generalize `_make_candidate(state=...)`'s existing `APPROVED_FOR_DEMO` branch into a rung-loop staircase up to the requested state (least churn — the helper already does insert-before-update for OOS and the package). Matrix test gains three refusal branches mirroring the `OUT_OF_SAMPLE_PASSED`/`APPROVED_FOR_DEMO` special cases. |
| `test_approval_gate.py` | Fold `_seed_walk_forward/_sensitivity/_monte_carlo` calls INTO `_make_candidate_at_monte_carlo_passed` at the correct rungs (staircase); `_seed_all_evidence`-after-state disappears from happy paths. Missing-evidence tests (`IncompleteApprovalEvidenceError` for an absent/failed robustness row) now exercise states UNCONSTRUCTIBLE at v8 — pin those test classes to `apply_migrations(conn, target_version=7)` (the exact 004/005/006-file pinning precedent): a real historical v7 database is precisely what that defense-in-depth guard still defends against. Keep the old helpers verbatim inside the pinned classes. |
| `test_storage_schema_migration_004/005/006.py` | Schema/repository classes run at latest via `db.connect()` → extend each file's `_make_candidate` to a staircase landing at that table's required prior state (004 → `SENSITIVITY_PASSED`, seeding oos+WF+sens; 005 → `OUT_OF_SAMPLE_PASSED`, seeding oos; 006 → `WALK_FORWARD_PASSED`, seeding oos+WF). UNIQUE/CHECK assertions unchanged. Version-pinned additivity classes untouched. |
| `test_storage_schema_migration_007.py` | `_make_candidate_at_monte_carlo_passed` + `_seed_all_evidence` → same staircase absorption. Widen `latest_version() == 7` → `>= 7`; pin exact-tuple/fresh-connect assertions via `target_version=7` (the standing precedent). Forge-shape tests that v8 makes unconstructible pin `target_version=7`. |
| `test_campaign_integration.py` | E2E REWRITE (gate-driven — the one place the real path is the point): the three robustness hops call the real `evaluate_walk_forward_gate` / `evaluate_sensitivity_gate` / `evaluate_monte_carlo_gate` with results built by the real builders (`build_walk_forward_result` over confined folds, `build_sensitivity_result`, `run_monte_carlo` with an explicit seed) so the aggregate guards pass honestly; OOS hop stays `record_oos_result()`, last hop stays `freeze_approved_package()`. The E2E then exercises the production write path end to end. |
| `test_storage_campaigns.py` | Only the `MONTE_CARLO_PASSED` jump (~line 988) needs the staircase; the `OUT_OF_SAMPLE_PASSED` forcings already seed the oos row first and are untouched by 008. |
| `test_montecarlo_gate.py`, `test_sensitivity_gate.py` (NOT in the original list — WILL break) | Their force-to-PRIOR-state helpers (`SENSITIVITY_PASSED` / `WALK_FORWARD_PASSED`) need the staircase up to that rung. `test_walk_forward_gate.py`'s helper (forces `OUT_OF_SAMPLE_PASSED`, oos row seeded first) is already correct — untouched. Their raw-forge tests (e.g. montecarlo:515's raw `MONTE_CARLO_PASSED` UPDATE) now hit the NEW trigger first — update expected error/message assertions. |

### Decision 7: Migration 008 packaging

**Choice**: `_MIGRATION_008_ROBUSTNESS_CHAIN_LOCK` appended to `MIGRATIONS` as `(8, ...)`, `user_version` 7→8, triggers only (no tables, no data rewrite), header comment restating the single-string-literal RAISE rule and the bidirectional-closure argument. Migrations 001-007 byte-identical (007's golden hash re-asserted; 008 gets its own golden hash in the standing golden-pin test). New `test_storage_schema_migration_008.py` mirrors the 007 file's structure: bump, additivity (upgrade-from-v7 DB), and all six triggers. No MT5 order-mutation symbols anywhere (structural source-scan test stays green over `backend/src/rtb/`).

## Data Flow

    evaluate_*_gate(conn, ...)                       [pre-txn: UNCHANGED]
      ownership → confinement/evidence → aggregate-recompute (result object,
      never DB) → in_transaction fail-loud → criterion → enforce_campaign_limits
        │
        ▼  ONE with transaction(conn):
      fresh ACTIVE ─ fresh PRIOR-state ─ table legality        [guards, no writes]
        │
        ▼
      INSERT evidence row (passed=0|1)  ◄── candidate still PRIOR ⇒ 008-B trigger OK
        │
        ▼
      UPDATE candidates SET state = PASSED|CANDIDATE_REJECTED
        ├─ 002 trigger: oos row exists (unchanged)
        └─ 008-D trigger (PASSED only): row from previous step exists ⇒ OK
        │
        ▼
      transition_log append ──► FAIL only: campaigns→CAMPAIGN_REJECTED + audit row

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/campaign/machine.py` | Modify | Guards 2.6/2.7/2.8: three robustness-target refusals |
| `backend/src/rtb/campaign/errors.py` | Modify (additive) | `RobustnessGateWriteOnceViolationError(CampaignError)` |
| `backend/src/rtb/campaign/walk_forward_gate.py` | Modify | Evidence insert moved before candidate UPDATE; docstring step order updated |
| `backend/src/rtb/campaign/sensitivity_gate.py` | Modify | Same reorder |
| `backend/src/rtb/campaign/montecarlo_gate.py` | Modify | Same reorder |
| `backend/src/rtb/storage/schema.py` | Modify (additive) | Migration 008 only; 001-007 byte-identical |
| `backend/tests/test_storage_schema_migration_008.py` | Create | Bump, additivity, six trigger suites (legit + forge vectors) |
| `backend/tests/test_storage_schema.py` | Modify | RAISE-lint test; 008 golden hash |
| `backend/tests/` (8 files, Decision 6 table) | Modify | Staircase fixtures, v7 pinning, matrix branches, gate-driven E2E |

## Interfaces / Contracts

```python
class RobustnessGateWriteOnceViolationError(CampaignError):
    """Direct attempt to enter WALK_FORWARD_PASSED, SENSITIVITY_PASSED,
    or MONTE_CARLO_PASSED through rtb.campaign.machine.transition() --
    only the corresponding evaluate_*_gate() may write those states."""
```

Migration 008 SQL: exactly the six triggers in Decisions 2 and 3, in that order, under the header comment. No Python API changes to any gate signature.

## Testing Strategy

| Layer | What to Test | Approach |
|---|---|---|
| Integration (008-B, x3) | Each insert-origin trigger, INDEPENDENTLY hand-derived | Legit: staircase to PRIOR state → insert succeeds. Forge vectors, each refused with the exact message: insert at IDEA; at OPTIMIZED; at the gate's own TARGET state (post-hoc backfill); nonexistent `candidate_id` |
| Integration (008-D, x3) | Each candidates-side trigger | Legit: passed=1 row inserted first (same txn and cross-txn) → UPDATE succeeds. Forge vectors refused: no row; `passed=0` row; passed=1 row for a DIFFERENT candidate. Negative-control: UPDATE to `CANDIDATE_REJECTED` with zero evidence still succeeds |
| Integration (gates) | Reorder preserves audited guarantees | Existing atomicity/retry/rollback/guard-order tests re-run green on all three gates; fail path still writes passed=0 evidence + campaign rejection in one txn; migration-002 trigger still fires. Ordering itself is now DB-enforced (Decision 1) — the E2E fails loudly on any regression |
| Integration (machine) | Three refusals | Matrix branches: `RobustnessGateWriteOnceViolationError`, no mutation |
| E2E | Full chain via real gates | `IDEA → ... → APPROVED_FOR_DEMO` calling only sanctioned writers; forged raw-SQL shortcut attempts at every edge refused |
| Structural | RAISE lint + safety scan | Decision 5 scanner (count floor asserted); MT5 source-scan stays green |

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary. Pure SQLite DDL + in-process Python guards.

## Migration / Rollout

Migration 008 is additive/forward-only (triggers only; drop = revert code, data intact). Downgrade rejected as before. Rollback = revert the three gate reorders, machine guards, error, and tests; the chain returns to the known discipline-guarded state. Review MUST include `review-risk` + `review-reliability` regardless of line count (proposal risk: three just-audited gates reordered); fixture surface likely >400 lines → full 4R.

## Open Questions

- [ ] None blocking. (Fixture staircase helpers are near-identical across ~5 files; a shared `tests/` helper module was considered and rejected for this change — per-file helpers are the established convention and keep each test file self-contained.)
