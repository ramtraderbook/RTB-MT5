# Design — RTB-Flow generation front, Slice 4a (schema + minting foundation)

> Scope: **Slice 4a ONLY** — the `strategy_designs` table (migration 015) and the
> single sanctioned minting writer that turns a `GENERATED`
> `rtb.flow.generation.GenerationResult` into a `candidates` row at `GENERATED`.
> **NO MCP tools, NO real codegen, NO candidate-state ENUM change** (those are 4b).
> Deterministic and testable end-to-end with fakes. Builds on shipped Slices 1-3
> (`rtb.flow.models`/`validator`/`generation`) and the hardened candidate core
> (migrations 001-014, byte-identical, golden-pinned). Codegen Model A
> (Claude Code + MCP) is 4b's direction — 4a builds none of it and precludes none
> of it.

## Locked decisions this design implements

1. **4a = schema + minting foundation only.** No MCP, no codegen. Deterministic
   (all timestamps/usage/scores caller-supplied), fake-driven tests.
2. **Mint-on-success + the generation job carries a target `campaign_id`.** A
   `strategy_designs` row is registered at `DRAFTED` carrying the target
   `campaign_id` and the frozen `StrategyDesign` JSON **before** generation runs;
   the `candidates` row is created **only** when generation reaches `GENERATED`.
   A `GENERATION_FAILED` result finalizes the design row and creates **no**
   candidate — enforced structurally by a CHECK, not a runtime flag.
3. **Model A is not precluded.** 4a's writer consumes a `GenerationResult`
   whatever produced it; 4b's MCP/codegen edge simply becomes the producer of
   that result.

## Technical Approach

Two additive pieces, mirroring the shipped gate idioms exactly:

1. **Migration 015 — `strategy_designs`** (`rtb.storage.schema`): one new STRICT
   table + a write-once/append-only trigger set modeled cell-for-cell on
   migrations 007 (`approved_packages`), 008 (robustness-chain lock), 011/012
   (candidate/campaign append-only + immutability). Additive; 001-014 stay
   byte-identical and golden-pinned; migration 015 gets its own golden pin.
2. **The sanctioned minting writer** — SQL confined to
   `rtb.storage.strategy_designs.StrategyDesignRepository`; the orchestrating
   writer in `rtb.flow.minting` (the flow-side analogue of
   `rtb.campaign.approval_gate`/`optimization_gate`). One atomic
   `with transaction(conn):` per operation, insert-evidence-before-state-write
   ordering, ownership/campaign-active guards, fail-closed typed errors,
   retry-safe, deterministic.

Placement rationale (`rtb.flow.minting`, not a `rtb.campaign` module): the
generation front is **upstream** of the campaign pipeline and terminates by
minting a candidate. `rtb.flow` may depend on `rtb.campaign`/`rtb.storage`
(downstream); `rtb.campaign` (the hardened, independently-testable core) must
never learn about the generation front. So the writer lives in `rtb.flow` and
imports `rtb.campaign.machine.transition`/`CandidateRepository`; there is no
circular import (`rtb.campaign` never imports `rtb.flow`). SQL still lives only
in the storage layer, preserving storage/compute separation.

## `strategy_designs` ↔ `candidates` ↔ `campaigns` relationship + FK direction

```
campaigns (001-014, hardened)
   ▲  campaign_id (target job binding, immutable)
   │
strategy_designs (015, NEW)  ──candidate_id (nullable, set only on mint)──▶  candidates (001-014, hardened)
   status: DRAFTED → {GENERATED (+candidate_id), GENERATION_FAILED (no candidate)}
```

**FK direction: `strategy_designs.candidate_id` → `candidates(id)`, nullable,
set on mint.** Justification: (a) the reverse (`candidates.strategy_design_id`)
would require ALTERing the golden-pinned `candidates` table (migration 002) —
forbidden, 001-014 must stay byte-identical; the FK **must** live on the new
table. (b) Semantically one design mints at most one candidate; `NULL` cleanly
models "not yet minted / never minted (failed)". (c) The load-bearing invariant
`(status = 'GENERATED') = (candidate_id IS NOT NULL)` (a table CHECK, mirroring
migration 009's `audit_results` `(verdict='BLOCKED') = (blocked_reason IS NOT
NULL)`) makes mint-on-success **structural**: a `GENERATED` row must carry a
candidate; a `DRAFTED`/`GENERATION_FAILED` row must not.

## Migration 015 DDL (design intent — exact bytes pinned at implementation)

```sql
CREATE TABLE strategy_designs (
    id INTEGER PRIMARY KEY,
    design_id TEXT NOT NULL UNIQUE,                 -- public slug, caller-supplied
    campaign_id INTEGER NOT NULL REFERENCES campaigns (id),  -- target job binding
    design_json TEXT NOT NULL,                      -- canonical StrategyDesign JSON, verbatim
    status TEXT NOT NULL DEFAULT 'DRAFTED'
        CHECK (status IN ('DRAFTED','GENERATED','GENERATION_FAILED')),
    candidate_id INTEGER REFERENCES candidates (id),-- nullable; set only on GENERATED mint
    code_sha256 TEXT,                               -- nullable; ex5 hash on success
    failure_stage TEXT,                             -- nullable; GenerationResult.failed_stage on failure
    created_at_utc TEXT NOT NULL,                   -- DRAFTED time, caller-supplied
    finalized_at_utc TEXT,                          -- nullable; set on terminal finalize
    CHECK ((status = 'GENERATED') = (candidate_id IS NOT NULL)),     -- mint-on-success, structural
    CHECK ((status = 'GENERATED') = (code_sha256 IS NOT NULL)),      -- a GENERATED design has a frozen artifact
    CHECK ((status = 'GENERATION_FAILED') = (failure_stage IS NOT NULL))
) STRICT;
```

Write-once / append-only triggers (mirroring 007/008/011/012; every `RAISE(...)`
a single string literal — the standing RAISE-lint scan applies):

| Trigger | Mirrors | Effect |
|---|---|---|
| `strategy_designs_no_delete` (BEFORE DELETE) | `candidates_no_delete` (011) | append-only; never deletable |
| `strategy_designs_no_reinsert_existing` (BEFORE INSERT, `id`/`design_id` exists) | `candidates_no_reinsert_existing` (011) | blocks `INSERT OR REPLACE` identity reuse, independent of `recursive_triggers` |
| `strategy_designs_insert_must_be_drafted` (BEFORE INSERT, `NEW.status<>'DRAFTED'`) | `candidates_insert_must_be_initial_state` (002) | a design may only be **created** at `DRAFTED`; terminal statuses reached only by finalize UPDATE |
| `strategy_designs_insert_requires_active_campaign` (BEFORE INSERT) | `oos_results_insert_requires_active_campaign` (011) | may only register a job against an `ACTIVE` campaign |
| `strategy_designs_terminal_immutable` (BEFORE UPDATE, `OLD.status IN ('GENERATED','GENERATION_FAILED')`) | `candidates_no_reopen_after_rejected` (008) / `campaigns_no_reopen_after_rejected` (002) | once finalized, no UPDATE at all — the legitimate finalize only ever UPDATEs a `DRAFTED` row |
| `strategy_designs_id_immutable` / `_design_id_immutable` / `_campaign_id_immutable` (BEFORE UPDATE) | `candidates_id_immutable`/`campaigns_*_immutable` (012) | identity + job-binding columns immutable on UPDATE |
| `strategy_designs_candidate_id_immutable_once_set` (BEFORE UPDATE, `OLD.candidate_id IS NOT NULL`) | `candidates_campaign_id_immutable` (011) | a mint, once bound, is permanent |

`db.connect()` enables `recursive_triggers`; the `BEFORE INSERT` guards fire on
the INSERT-half of `INSERT OR REPLACE` regardless, the same defense the evidence
tables already use.

## Minting writer — `rtb.flow.minting`

The writer reuses `machine.transition()` for the `IDEA → GENERATED` edge rather
than hand-rolling a second candidate-UPDATE path: `IDEA → GENERATED` is a legal
edge (`CANDIDATE_TRANSITIONS[IDEA] = {GENERATED, CANDIDATE_REJECTED}`) and
`transition()` does **not** gate-lock `GENERATED` (only OOS/OPTIMIZED/WF/SENS/MC/
APPROVED are refused). There is no evidence-required DB trigger on `GENERATED`,
so no insert-before-update ordering against a candidate trigger is needed;
`transition()` remains THE sanctioned writer for this ordinary edge and brings
its own campaign-active guard, `enforce_campaign_limits`, CAS, ownership check,
and `transition_log` append. `transaction()` is nesting-aware, so the writer's
outer block and the nested `create()`/`transition()` blocks join into **one**
atomic unit.

### `mint_generated_candidate(...)` — the success path

Args (all caller-supplied → deterministic; no wall clock, no randomness):
`conn, *, campaign, design, design_id, candidate_id, generation, complexity_score,
code_sha256, usage, now_utc, generation_result, reason=""`.

Guards, then one transaction (fail-closed, no mutation before every guard passes):

0. `generation_result.kind is GENERATED` — else `GenerationNotSuccessfulError`. Pure.
0.5. `validate_strategy_design(design)` defensively (pure, no DB) — a malformed
     design can never mint. (See "Parameter-policy reconciliation".)
0.6. `code_sha256` is 64-char lowercase hex — else `ValueError` (caller/config
     error, mirrors freeze gate's `validate_code_sha256`). Pure.
1. Fail-loud: `if conn.in_transaction: raise RuntimeError(...)` (mirrors gates).
2. ONE `with transaction(conn):`
   a. Re-read the `strategy_designs` row for `design_id` FRESH; require
      `status='DRAFTED'`, `campaign_id == campaign.id`, `candidate_id IS NULL`,
      and `design_json == design.model_dump_json()` (binds the mint to the exact
      frozen design) — else `StrategyDesignBindingError`, no mutation.
   b. `CandidateRepository.create(campaign_id=campaign.id, candidate_id=candidate_id,
      params_json=<canonical params from design>, generation=generation,
      parameter_count=len(design.parameters), complexity_score=complexity_score,
      created_at_utc=now_utc, state='IDEA', lineage_strategy_id=None)` — the
      candidate is born at `IDEA` (forced by the repo + trigger). `params_json` =
      `json.dumps({p.name: p.default for p in design.parameters}, sort_keys=True,
      separators=(",",":"))` (the same selected-param projection `scaffold_project`
      writes; deterministic). `lineage_strategy_id=None` — no strategy registered
      at `GENERATED` (migration 014's documented "lineage may be NULL early").
   c. `machine.transition(conn, campaign=campaign, candidate=<created>,
      target_state=GENERATED, now_utc=now_utc, usage=usage,
      reason=reason or "generation:minted")` → candidate at `GENERATED`.
   d. `StrategyDesignRepository.finalize_generated(design_id=design_id,
      candidate_id=<candidate.id>, code_sha256=code_sha256, finalized_at_utc=now_utc)`
      — `UPDATE strategy_designs SET status='GENERATED', candidate_id=?,
      code_sha256=?, finalized_at_utc=? WHERE design_id=? AND status='DRAFTED'`;
      `rowcount != 1` → `StrategyDesignStateError` (stale/concurrent), rolling
      back the candidate create + transition too.
   Returns `(updated_candidate, finalized_design_record)`.

### `record_generation_failure(...)` — the failure path (no candidate)

Args: `conn, *, design_id, failure_stage, now_utc, reason=""`. Fail-loud on
`in_transaction`; ONE transaction: re-read the design row FRESH, require
`DRAFTED`, then `UPDATE ... SET status='GENERATION_FAILED', failure_stage=?,
finalized_at_utc=? WHERE design_id=? AND status='DRAFTED'` (CAS, `rowcount==1`).
**No** `candidates` write. The `(status='GENERATED')=(candidate_id IS NOT NULL)`
CHECK guarantees the row keeps `candidate_id IS NULL` structurally. A caller
dispatches on `generation_result.kind`; the two operations are explicit
functions (mirroring "each gate is an explicit function").

### Retry-safety / atomicity

Every write in each operation lands in one atomic unit — a mid-write failure
rolls back the candidate create, the `IDEA→GENERATED` transition, the
`transition_log` append, and the `strategy_designs` finalize together. A failed
`mint_generated_candidate` leaves the design at `DRAFTED` with no orphaned
candidate; re-calling it re-runs the whole sequence.

### Draft registration

`StrategyDesignRepository.draft(campaign_id, design_id, design_json,
created_at_utc)` inserts the `DRAFTED` row (candidate_id/code_sha256/failure_stage
NULL). **`validate_strategy_design(design)` runs here** (draft-time admission
gate); because `design_json` is then write-once immutable, re-validating at mint
is provably redundant. The insert-origin triggers + CHECKs enforce the shape
structurally.

## Parameter-policy reconciliation (Slice-4 "parameter-policy engine")

**4a adds ZERO new parameter caps.** Slice 1's `validate_strategy_design`
already enforces `MAX_PARAMETERS` (16), `MAX_OPTIMIZABLE_PARAMETERS` (8),
`MAX_TOTAL_GRID_COMBINATIONS` (10 000, overflow-safe), positive `step`,
`minimum < maximum`, `default ∈ [minimum, maximum]`, reserved `Inp*` collisions,
case-insensitive duplicate names, and unoptimizable (single-value) ranges. The
AgentQuant "bounded canonical ranges + combination cap" lesson the proposal
attributed to a future "parameter-policy engine" is **already shipped** in that
validator. 4a's only parameter-policy action is to **call the existing
validator at draft time** as the fail-closed admission gate — no new cap, no
duplication. Explicitly **scoped out** of 4a: any new range/combination policy.

## File / module layout

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/storage/schema.py` | Modify | Append `_MIGRATION_015_STRATEGY_DESIGNS` + `(15, ...)` to `MIGRATIONS`; 001-014 untouched |
| `backend/src/rtb/storage/strategy_designs.py` | Create | `StrategyDesignRecord`, `StrategyDesignRepository` (`draft`/`finalize_generated`/`finalize_failed`/`get`) — all `strategy_designs` SQL |
| `backend/src/rtb/storage/errors.py` | Modify | `StrategyDesignStateError(StorageError)` |
| `backend/src/rtb/flow/minting.py` | Create | `mint_generated_candidate()`, `record_generation_failure()` — sanctioned writer |
| `backend/src/rtb/flow/errors.py` | Modify | `MintingError(FlowError)` + `GenerationNotSuccessfulError`/`StrategyDesignBindingError` |
| `backend/src/rtb/flow/__init__.py` | Modify | Re-export the new public minting names |
| `backend/tests/test_storage_schema_migration_015.py` | Create | Golden pin (001-014 + 015), triggers/CHECKs, write-once/append-only, mint-on-success CHECK |
| `backend/tests/test_storage_strategy_designs.py` | Create | Repository draft/finalize/get + CAS |
| `backend/tests/test_flow_minting.py` | Create | Success mint, failure path, atomicity/rollback/retry, OOS-lock/campaign-active interactions |

## Typed errors

`rtb.flow.errors` (new, sibling of `GenerationError`): `MintingError(FlowError)`;
`GenerationNotSuccessfulError(MintingError)`; `StrategyDesignBindingError(MintingError)`.
`rtb.storage.errors`: `StrategyDesignStateError(StorageError)` (CAS/stale). The
writer additionally lets `rtb.campaign.errors`
(`CampaignClosedError`/`CandidateOwnershipError`/`IllegalTransitionError`/
`CampaignLimitExceededError`/`StaleCandidateStateError`) and
`rtb.storage.errors` (`OOSWriteOnceViolationError`/`InvalidCandidateStateError`)
propagate unchanged from the nested `create()`/`transition()`, documented at the
call site exactly like the gates document their sub-step errors.

## DI / determinism

No wall clock, no randomness — `now_utc`, `usage`, `complexity_score`,
`generation`, `candidate_id`, `design_id`, `code_sha256` are all caller-supplied
(`complexity_score` because its formula stays deferred, per the locked scope).
`code_sha256` is caller-precomputed (the writer never reads the `.ex5` file —
storage/compute separation, same discipline as the freeze gate's precomputed
`code_sha256`). `design_json`/`params_json` serialize deterministically
(`model_dump_json()` over a frozen model; sorted compact param JSON). Identical
inputs ⇒ identical rows and identical `transition_log` content.

## Sub-slicing (>800 lines — split, mirroring 2a/2b, 3a/3b)

Anticipated size (~450 authored src + ~700 test lines) exceeds ~800:

- **4a-i (storage foundation, self-contained):** migration 015, `StrategyDesignRepository`, `StrategyDesignRecord`, `StrategyDesignStateError`, `test_storage_schema_migration_015.py`, `test_storage_strategy_designs.py`.
- **4a-ii (minting writer, depends on 4a-i):** `rtb.flow.minting`, the `flow.errors` `MintingError` additions, `flow.__init__` exports, `test_flow_minting.py`.

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file
classification, or process-integration boundary. Pure Python + parameterized SQL
(no string-built SQL, no `eval`, `design_json` stored/compared as opaque text).
No MCP tool, no MQL5 authored. `rtb.flow.minting` and
`rtb.storage.strategy_designs` contain zero forbidden trade literals — the
whole-tree source-scan is trivially green over both.

## Testing Strategy

| Layer | What to test | Approach |
|---|---|---|
| Migration golden | 001-014 byte-identical (all fourteen goldens pinned); migration 015 own golden pinned; `user_version` reaches 15; exact new-table/trigger set; RAISE-lint (no `\|\|`) | Mirror `test_storage_schema_migration_010.py` shape |
| Migration behavior | write-once terminal-immutability; no-delete; no-reinsert; insert-must-be-DRAFTED; insert-requires-ACTIVE-campaign; identity/candidate-binding immutability; `INSERT OR REPLACE` guards with `recursive_triggers=OFF`; the three CHECKs incl. mint-on-success `(GENERATED)=(candidate_id NOT NULL)` | Raw SQL + `pytest.raises(sqlite3.IntegrityError)` |
| Repository | `draft` inserts DRAFTED; `finalize_generated`/`finalize_failed` CAS; `get`; stale-status finalize → `StrategyDesignStateError` | In-memory `db.connect(":memory:")` |
| Minting success | `mint_generated_candidate` on a fake `GENERATED` result → candidate at `GENERATED`, design `GENERATED` + `candidate_id` bound, one `transition_log` row; design-json/campaign/ status binding guards | Fakes only; caller-supplied `now_utc`/`usage` |
| Minting failure | `record_generation_failure` on a `GENERATION_FAILED` result → design `GENERATION_FAILED`, `failure_stage` set, **no** candidate row exists | Fakes |
| Atomicity/retry | injected failure at finalize rolls back candidate+transition+log (design stays DRAFTED, no orphan candidate); re-call succeeds | Monkeypatch a mid-sequence raise |
| Guard interactions | campaign not ACTIVE → `CampaignClosedError` from `transition()`, nothing minted; OOS already recorded for the campaign → `create()` refuses (`OOSWriteOnceViolationError`); limit exceeded → `CampaignLimitExceededError`, nothing minted | Real hardened triggers + repos |

### Definition of Green

- `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q`
  fully green: all new 4a tests plus zero regressions across Slices 1-3 and the
  candidate/campaign suites.
- Migration 001-014 golden hashes intact; migration 015 golden pinned.
- `ruff check` clean under `target-version = "py314"`.
- Whole-tree source-scan (`test_permissions.py`) green over
  `rtb.storage.strategy_designs` and `rtb.flow.minting`.

## Open Questions

- [ ] **`(status='GENERATED') = (code_sha256 IS NOT NULL)` CHECK** — tying the
      artifact hash to `GENERATED` strengthens the invariant but forces every
      caller to precompute the `.ex5` hash. Keep as a hard CHECK, or relax
      `code_sha256` to advisory-nullable? (Recommendation: keep — a `GENERATED`
      design without its frozen artifact hash is not really generated.)
- [ ] **`design_id` vs `candidate_id`** — 4a keeps them as two independent
      caller-supplied slugs (a design and its minted candidate are distinct
      identities). Confirm 4b's MCP tools mint with matching/derivable ids or keep
      them fully independent.
- [ ] **Re-draft after failure** — a `GENERATION_FAILED` design is terminal
      (write-once). A retry is a NEW `design_id` row. Confirm this is the intended
      lifecycle (vs. reopening a failed design — deliberately disallowed here).
- [ ] **Defensive `validate_strategy_design` at mint** — 4a runs it at draft only
      (design_json then immutable). Confirm no caller can bypass `draft()` to
      inject an unvalidated `design_json`; the insert-origin triggers + repository
      being the sole INSERT path are the guardrail.
