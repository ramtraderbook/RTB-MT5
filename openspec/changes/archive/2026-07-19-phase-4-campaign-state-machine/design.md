# Design: Phase 4 — Campaign State Machine + OOS Write-Once Lock

## Technical Approach

New `backend/src/rtb/campaign/` package holds pure orchestration (states-as-data, fail-closed transition function, limit guards). Persistence stays in `rtb.storage`: one new additive migration (002, `PRAGMA user_version` 1→2) adds `campaigns`, `candidates`, `oos_results`, `transition_log` as STRICT tables plus write-once TRIGGERs, and a new repository module. Phase 1/2 code untouched; execution reuses `rtb.tester` (`compile_ea`, `run_backtest`, `run_research_pipeline`) as-is. Deterministic: no clock reads inside decision logic — callers inject `now_utc`.

## Architecture Decisions

| Decision | Choice | Rejected alternative | Rationale |
|---|---|---|---|
| OOS-lock source of truth | Lock = **existence of an `oos_results` row** (derived), never a mutable flag/column | `campaigns.oos_locked` flag | A flag is rewritable state that can drift or be flipped; row existence guarded by write-once triggers cannot be un-happened. Survives process restart because the DB is the truth. |
| Enforcement depth | 4 layers: `UNIQUE(campaign_id)` constraint + RAISE triggers + repository refusal (typed errors) + state-machine guard | App-level guard only | Kickoff #2831/#2867: lock must be structural, immune to raw SQL and to Claude/code discipline failures. Judgment Day audits each layer independently. |
| Transition table | Frozen `Mapping[State, frozenset[State]]` data constant in `states.py` | Transitions encoded in if/else code | Phase 5 plugs in *evaluators* for existing gate states, never new states; data table is the single auditable source, exhaustively testable over the full state × state matrix. |
| Storage placement | New `rtb/storage/campaigns.py` module for the 4 new repositories; `schema.py` only gains appended migration 002 | Growing `repositories.py` | Keeps Phase 3 files near-untouched (additive principle, smaller review diff); same no-ORM, frozen-dataclass, typed-error pattern. |
| Determinism | `transition()` and limit checks are pure functions of (db state, requested transition, injected `now_utc`) | Internal `datetime.now()` | Reproducible tests and audits; `max_campaign_runtime` is checked against persisted `created_at_utc` with caller-supplied now. |
| Audit | `transition_log` append-only (its own RAISE triggers) | No log | Judgment Day needs replayable history; every transition, rejection, and limit hit is recorded with reason. |
| Campaign state | Column with CHECK: `ACTIVE | CAMPAIGN_REJECTED | COMPLETED`; OOS closure NOT a state | Extra `OOS_CLOSED` state | Closure is derived from `oos_results`; duplicating it as a state invites divergence. |

## Module Layout

```
backend/src/rtb/campaign/
├── __init__.py    # public API re-exports
├── states.py      # CandidateState/CampaignState (StrEnum), CANDIDATE_TRANSITIONS,
│                  #   CAMPAIGN_TRANSITIONS, PRE_OOS_STATES, TERMINAL_STATES — all frozen data
├── machine.py     # transition(candidate, to_state, *, ctx) — fail-closed; guard order:
│                  #   1) campaign ACTIVE  2) OOS lock  3) limits  4) table lookup
├── limits.py      # CampaignLimits frozen dataclass (all 6 fields REQUIRED, no defaults);
│                  #   check_limits(...) -> violated-limit name | None (deterministic order)
├── errors.py      # CampaignError base; IllegalTransitionError, OOSLockViolationError,
│                  #   CampaignLimitExceededError, CampaignClosedError, MissingLimitsError
└── service.py     # CampaignService: the ONLY writer; composes storage repos + machine;
                   #   create_campaign / generate_candidate / transition_candidate /
                   #   record_oos_result / reject_campaign
```

## State Machine (data)

Candidate chain (each state also → `CANDIDATE_REJECTED`, terminal): `IDEA → GENERATED → COMPILED → SMOKE_TEST_PASSED → BACKTESTED → OPTIMIZED → OUT_OF_SAMPLE_PASSED → WALK_FORWARD_PASSED → SENSITIVITY_PASSED → MONTE_CARLO_PASSED → APPROVED_FOR_DEMO` (terminal). `OPTIMIZED → OPTIMIZED` allowed for repeat passes (bounded by `max_optimization_passes`). Anything absent from the table raises `IllegalTransitionError` — fail closed, no default branch. Campaign: `ACTIVE → CAMPAIGN_REJECTED | COMPLETED` (both terminal). `OUT_OF_SAMPLE_PASSED` is enterable ONLY via `service.record_oos_result` (the one look); Phase 5 supplies evaluators for the robustness gates, occupiable now.

## Schema Extension (migration 002 DDL)

```sql
CREATE TABLE campaigns (
    id INTEGER PRIMARY KEY,
    campaign_id TEXT NOT NULL UNIQUE,
    spec_json TEXT NOT NULL,
    limits_json TEXT NOT NULL,          -- all 6 limits required; repo validates presence
    train_start_utc TEXT NOT NULL, train_end_utc TEXT NOT NULL,
    validation_start_utc TEXT NOT NULL, validation_end_utc TEXT NOT NULL,
    oos_start_utc TEXT NOT NULL, oos_end_utc TEXT NOT NULL,   -- fixed at creation, shared by all candidates
    state TEXT NOT NULL DEFAULT 'ACTIVE'
        CHECK (state IN ('ACTIVE','CAMPAIGN_REJECTED','COMPLETED')),
    created_at_utc TEXT NOT NULL
) STRICT;

CREATE TABLE candidates (
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL REFERENCES campaigns (id),
    candidate_id TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL DEFAULT 'IDEA'
        CHECK (state IN ('IDEA','GENERATED','COMPILED','SMOKE_TEST_PASSED','BACKTESTED',
                         'OPTIMIZED','OUT_OF_SAMPLE_PASSED','WALK_FORWARD_PASSED',
                         'SENSITIVITY_PASSED','MONTE_CARLO_PASSED','APPROVED_FOR_DEMO',
                         'CANDIDATE_REJECTED')),
    params_json TEXT NOT NULL,
    lineage_strategy_id TEXT,           -- joins strategies.strategy_id once registered
    generation INTEGER NOT NULL,
    optimization_passes INTEGER NOT NULL DEFAULT 0,
    parameter_count INTEGER NOT NULL,
    complexity_score REAL NOT NULL,
    created_at_utc TEXT NOT NULL
) STRICT;

CREATE TABLE oos_results (              -- THE write-once table: one per campaign, ever
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL UNIQUE REFERENCES campaigns (id),
    candidate_id INTEGER NOT NULL REFERENCES candidates (id),
    backtest_id INTEGER REFERENCES backtests (id),
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    metrics_json TEXT NOT NULL,
    recorded_at_utc TEXT NOT NULL
) STRICT;

CREATE TABLE transition_log (           -- append-only audit
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL REFERENCES campaigns (id),
    candidate_id INTEGER REFERENCES candidates (id),   -- NULL for campaign-level events
    from_state TEXT NOT NULL,
    to_state TEXT NOT NULL,
    reason TEXT NOT NULL,               -- e.g. 'limit:max_candidates', 'oos:failed'
    occurred_at_utc TEXT NOT NULL
) STRICT;
```

### Write-once / freeze TRIGGERs (same migration)

```sql
CREATE TRIGGER oos_results_no_update BEFORE UPDATE ON oos_results
BEGIN SELECT RAISE(ABORT, 'oos_results is write-once: UPDATE forbidden'); END;

CREATE TRIGGER oos_results_no_delete BEFORE DELETE ON oos_results
BEGIN SELECT RAISE(ABORT, 'oos_results is write-once: DELETE forbidden'); END;

-- second insert already blocked by UNIQUE(campaign_id); explicit trigger adds a clear message
CREATE TRIGGER oos_results_one_per_campaign BEFORE INSERT ON oos_results
WHEN EXISTS (SELECT 1 FROM oos_results WHERE campaign_id = NEW.campaign_id)
BEGIN SELECT RAISE(ABORT, 'oos_results is write-once: campaign OOS already recorded'); END;

CREATE TRIGGER candidates_no_insert_after_campaign_oos BEFORE INSERT ON candidates
WHEN EXISTS (SELECT 1 FROM oos_results WHERE campaign_id = NEW.campaign_id)
BEGIN SELECT RAISE(ABORT, 'campaign OOS closed: no new candidates'); END;

CREATE TRIGGER candidates_freeze_after_campaign_oos BEFORE UPDATE ON candidates
WHEN EXISTS (SELECT 1 FROM oos_results WHERE campaign_id = OLD.campaign_id)
 AND (NEW.params_json IS NOT OLD.params_json
      OR NEW.campaign_id IS NOT OLD.campaign_id
      OR NEW.candidate_id IS NOT OLD.candidate_id
      OR NEW.generation IS NOT OLD.generation
      OR NEW.parameter_count IS NOT OLD.parameter_count
      OR NEW.complexity_score IS NOT OLD.complexity_score
      OR NEW.lineage_strategy_id IS NOT OLD.lineage_strategy_id)
BEGIN SELECT RAISE(ABORT, 'campaign OOS closed: candidate logic is immutable'); END;

CREATE TRIGGER candidates_no_regression_after_own_oos BEFORE UPDATE OF state ON candidates
WHEN EXISTS (SELECT 1 FROM oos_results WHERE candidate_id = OLD.id)
 AND NEW.state IN ('IDEA','GENERATED','COMPILED','SMOKE_TEST_PASSED','BACKTESTED','OPTIMIZED')
BEGIN SELECT RAISE(ABORT, 'candidate has recorded OOS result: pre-OOS states unreachable'); END;

CREATE TRIGGER transition_log_no_update BEFORE UPDATE ON transition_log
BEGIN SELECT RAISE(ABORT, 'transition_log is append-only'); END;

CREATE TRIGGER transition_log_no_delete BEFORE DELETE ON transition_log
BEGIN SELECT RAISE(ABORT, 'transition_log is append-only'); END;
```

## How "One Look, Closes the Campaign OOS" Is Guaranteed

1. Candidates are generated/optimized against train + validation windows only; `service.record_oos_result` is the sole code path touching the OOS window, and it inserts the `oos_results` row in the same transaction as the candidate's state change (`→ OUT_OF_SAMPLE_PASSED` on pass; `→ CANDIDATE_REJECTED` + campaign `→ CAMPAIGN_REJECTED` on fail, per #2867).
2. A second look is impossible at every layer: `UNIQUE(campaign_id)` + `oos_results_one_per_campaign` reject a second insert even via raw SQL; the repository re-raises trigger/constraint aborts as `OOSWriteOnceViolationError`; `machine.transition()` guard #2 queries `oos_results` and raises `CampaignClosedError` for generation or logic changes.
3. Rewriting history is impossible: UPDATE/DELETE triggers ABORT unconditionally — no code path, ORM-less repo, or ad-hoc `sqlite3` session can alter a recorded result short of deleting the database file.
4. Restart-proof: all guards read the DB, never process memory.

## Campaign Limits

`CampaignLimits(max_candidates, max_generations, max_optimization_passes, max_campaign_runtime_seconds, max_parameter_count, max_strategy_complexity_score)` — frozen, all required; `CampaignRepository.create` raises `MissingLimitsError` if any key is absent from `limits_json`. Enforcement points (all inside `CampaignService`, checked in that fixed order for determinism): candidate creation checks candidates/generations/parameter-count/complexity; `→ OPTIMIZED` checks optimization passes; every service entry checks runtime (`now_utc - created_at_utc`). First violated limit → same transaction: campaign `UPDATE state='CAMPAIGN_REJECTED'`, `transition_log` row `reason='limit:<name>'`, then `CampaignLimitExceededError`. Same inputs always produce the same rejection.

## Data Flow

```
CampaignService ──create──▶ campaigns (limits REQUIRED, windows fixed)
      │ generate_candidate ──guards──▶ candidates (train/validation work only)
      │ transition_candidate ─▶ machine.transition (fail-closed table) ─▶ candidates.state + transition_log
      │ record_oos_result (ONE look) ─▶ oos_results INSERT  ──triggers freeze campaign──▶
      ▼ post-OOS: only WALK_FORWARD → … → APPROVED_FOR_DEMO on the evaluated candidate, or terminal rejection
   rtb.tester (Phase 2, unchanged) supplies compile/backtest evidence; rtb.storage persists everything
```

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/campaign/{__init__,states,machine,limits,errors,service}.py` | Create | Orchestration package (above) |
| `backend/src/rtb/storage/schema.py` | Modify | Append `(2, _MIGRATION_002_CAMPAIGNS)` to `MIGRATIONS` (additive only) |
| `backend/src/rtb/storage/campaigns.py` | Create | `CampaignRepository`, `CandidateRepository`, `OOSResultRepository`, `TransitionLogRepository` (frozen dataclasses, hand-written SQL) |
| `backend/src/rtb/storage/errors.py` | Modify | Add `OOSWriteOnceViolationError`, `MissingLimitsError` (additive) |
| `backend/src/rtb/storage/__init__.py` | Modify | Re-export new repos/errors |
| `backend/tests/test_campaign_*.py`, `backend/tests/test_storage_campaigns.py` | Create | See testing strategy |

## Testing Strategy

| Layer | What to Test | Approach |
|---|---|---|
| Unit (machine) | Full state×state matrix: allowed iff in table; unknown/illegal → `IllegalTransitionError`; determinism (same input ⇒ same output) | Pure functions, exhaustive `itertools.product` over enum |
| Unit (limits) | Each of the 6 limits, at boundary and past it → `CAMPAIGN_REJECTED` + typed error + log row; missing limit → `MissingLimitsError` | In-memory `connect(":memory:")` |
| DB triggers | Raw-SQL `UPDATE`/`DELETE` on `oos_results` → `sqlite3.IntegrityError`; second insert per campaign rejected; post-OOS candidate `INSERT` rejected; frozen-column `UPDATE` rejected; pre-OOS state regression rejected; `transition_log` UPDATE/DELETE rejected | Bypass repositories on purpose — prove raw access cannot break invariants |
| Integration | One-look flow: record OOS → generation forbidden, evaluated candidate advances only forward; OOS fail → `CAMPAIGN_REJECTED`; migration 1→2 idempotent, downgrade refused | Temp-file DB; also **restart test**: reopen connection, guards still enforced |
| E2E | None needed — no MT5; `rtb.tester` is consumed via its existing tested API | N/A |

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary is added or modified; all process execution remains behind Phase 2's existing guarded choke point (`rtb.tester.process.launch`).

## Migration / Rollout

Migration 002, forward-only, `user_version` 1→2, appended to `MIGRATIONS` per the existing additive contract (downgrade raises `SchemaDowngradeError`). Rollback = revert code; if the schema must be vacated, ship a no-op successor version — never DROP.

## Deferred (named non-goals)

Phase 5: walk-forward/sensitivity/Monte-Carlo evaluators (states exist, evaluators don't). Phase 6: package freezing/manifests/checksums. Phase 7: demo/real audit tables (`deployments`, `demo_reviews`, ...). Phase 8: UI. No live trading; nothing auto-promotes past `APPROVED_FOR_DEMO`.

## Open Questions

- [ ] `complexity_score` computation is Phase 4 input data (caller-supplied); its formula is a Phase 5 evaluator concern — confirm at spec/tasks that Phase 4 only enforces the ceiling.
