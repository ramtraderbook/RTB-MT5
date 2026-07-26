# Design — RTB-Flow generation front, **Slice 5**: generation memory / anti-repetition

> Status: DESIGN ONLY. Branch `feat/rtb-flow-slice5-generation-memory`.
> Depends on Slices 1-4b-ii (all DONE, on `main`).
>
> **⚠ Migration number correction (2026-07-25):** this doc was written when
> the schema HEAD was migration 015 and assumes the fingerprint column is
> **migration 016**. Between design and apply, `main` advanced — a
> Judgment-Day audit added its own migration 016
> (`_MIGRATION_016_MINTING_INTEGRITY_HARDENING`). The fingerprint column
> therefore SHIPPED as **migration 017**
> (`_MIGRATION_017_STRATEGY_DESIGNS_FINGERPRINT`, `user_version` 17). Read
> every "016" below as "017". The DDL/shape are otherwise exactly as
> designed.
> Scope: an ADVISORY structural fingerprint on every registered design, an
> indexed prior-attempt lookup, and two MCP surfaces (`register_strategy_design`
> gains a `prior_attempts` field; a new `check_prior_attempts` tool under the
> EXISTING `AUTHOR_STRATEGY` capability). It NEVER hard-blocks.

---

## 1. Purpose and the advisory contract (load-bearing)

Before an operator (human or LLM authoring session) spends work on an idea,
surface whether an equivalent idea was **already attempted** and how it ended.
This is *advisory only*:

- The fingerprint is **computed and stored**, and prior matches are **surfaced**.
- **Nothing in this slice ever raises, blocks, rejects, or refuses on the basis
  of a fingerprint match.** `register_strategy_design` still drafts the row even
  if 100 prior identical designs exist; `check_prior_attempts` returns matches as
  data, never an error.
- The mechanism is **fail-open**: any failure to compute/look up prior attempts
  must degrade to "no prior attempts surfaced", never to a failed registration.
  (Concretely: `register_strategy_design`'s fingerprint compute is a pure,
  total function over a shape-valid `StrategyDesign`, so it cannot fail on a
  design that already passed `model_validate`; the prior-attempts read is a
  parameterized SELECT whose only failure mode is a `sqlite3.DatabaseError`
  already mapped by the adapter's `_map_database_error` wrapper.)

Semantic / prose dedup (two *reworded* ideas that a human would call "the same")
is explicitly **out of scope** and documented as a known limitation. The
fingerprint is a *structural* identity: same structure ⇒ same fingerprint;
different prose or different parameter values ⇒ *still the same* fingerprint.

---

## 2. Module / file layout

| Path | Change | Why |
| --- | --- | --- |
| `backend/src/rtb/flow/fingerprint.py` | **NEW** | Pure `strategy_fingerprint(design) -> str`. Isolated primitive, mirroring how `rtb.campaign.manifest` isolates its canonical-JSON+sha256 primitive. Imports only `rtb.flow.models` + stdlib `hashlib`/`json`. |
| `backend/src/rtb/flow/__init__.py` | export | Add `strategy_fingerprint` to `__all__`. |
| `backend/src/rtb/storage/schema.py` | migration 016 | `ALTER TABLE strategy_designs ADD COLUMN fingerprint TEXT` + a partial index; append `(16, …)` to `MIGRATIONS`. |
| `backend/src/rtb/storage/strategy_designs.py` | repo | `draft()` gains `fingerprint`; new `PriorAttemptRecord` + `prior_attempts_for()`; `fingerprint` added to columns + `StrategyDesignRecord`. |
| `backend/src/rtb/flow/authoring.py` | domain | `register_strategy_design` computes+stores fingerprint and returns `prior_attempts`; new pure `check_prior_attempts()`; shared `_prior_attempt_payload()` formatter. |
| `backend/src/rtb/mcp/authoring.py` | MCP | 5th tool `check_prior_attempts` under `AUTHOR_STRATEGY` (NO new capability). |
| `backend/tests/test_storage_schema_migration_016.py` | **NEW** | Mirrors `…_015.py`: 001-015 golden-pinned, 016 golden-pinned, column/index present, NULL backfill. |
| `backend/tests/test_flow_fingerprint.py` | **NEW** | Determinism + structural-independence + collision cases. |
| existing test files | update | `test_storage_strategy_designs.py`, `test_flow_authoring.py`, `test_flow_minting.py`, `test_mcp_authoring*` — see §9. |

Placement rationale for `fingerprint.py`: `models.py` is the pydantic *shape*
layer, `validator.py` is the *semantic policy* layer; a canonicalizing hash is
neither. A dedicated pure module keeps the three concerns separate (the
established `rtb.flow` discipline) and makes the fingerprint exhaustively
unit-testable in isolation with no DB, clock, or randomness.

---

## 3. The fingerprint function (`rtb.flow.fingerprint`)

### 3.1 Signature and guarantees

```python
FINGERPRINT_VERSION = 1

def strategy_fingerprint(design: StrategyDesign) -> str:
    """64-char lowercase sha256 hex of the design's STRUCTURAL identity.
    Pure, deterministic, clock-free, randomness-free. Identical structure
    ⇒ identical fingerprint; reworded prose or changed parameter
    values/ranges ⇒ identical fingerprint (structural, not textual)."""
```

Total over any *shape-valid* `StrategyDesign` (i.e. anything that survived
`StrategyDesign.model_validate`). It performs no validation of its own.

### 3.2 Structural inputs (and the excluded prose)

Included (each maps to a concrete `StrategyDesign` field):

| Fingerprint key | Source | Normalization |
| --- | --- | --- |
| `symbol` | `design.market.symbol` | verbatim (already `strip()`-ed by `MarketSpec`); **no case-fold** — a broker symbol string is identity-significant (`EURUSD` vs `EURUSD.m` are different instruments) |
| `timeframe` | `design.market.timeframe` | verbatim (already a validated MT5 token, e.g. `M15`) |
| `evaluate_on` | `design.execution.evaluate_on.value` | the `StrEnum` value (`closed_bar` / `tick`) |
| `sizing_mode` | `design.risk.mode.value` | the `StrEnum` value (`fixed_lot` / `fixed_cash_risk`) |
| `capabilities` | `sorted(c.name for c in design.required_capabilities)` | the capability **names** (the indicators/features used), ascending, verbatim case |
| `parameters` | `sorted([p.name, p.type.value] for p in design.parameters)` | sorted list of `[name, type]` 2-element lists |

**Excluded (documented):** `behavior` (prose), `signals.entry_description` /
`signals.exit_description` (prose), `assumptions` (prose), `acceptance_examples`
(prose/examples), `strategy_id`, `schema_version`, every parameter
`default`/`minimum`/`maximum`/`step`/`optimizable` value, `risk.risk_per_trade`
/`risk.fixed_lot`/`min_lot`/`max_lot` values, `execution.max_positions`, and
each capability's `tier`/`rationale`. This makes the fingerprint robust to
rewording and to range/value tuning while remaining conservative for
anti-repetition.

### 3.3 ⚠️ The `behavior` / "direction(s)" input — DEVIATION, must confirm before apply

Locked decision #3 lists *"sorted `behavior` direction(s)"* as an input, but the
actual `StrategyDesign` contract (Slice 1, frozen) has **no structured
direction data**: `behavior: str` and `signals` are free prose, and the
`Direction`/`directions` enum/field exist **only on `StrategyRequest`**, not on
the design the fingerprint operates over. Decision #3 also mandates *excluding
prose*. These two clauses cannot both hold against the real model.

Resolutions considered:

- **(A) Omit direction from the fingerprint (RECOMMENDED for this slice).**
  Keeps the fingerprint strictly structural and prose-free, requires **no model
  change**, and does not touch the frozen Slice-1 `StrategyDesign` shape or the
  write-once `design_json` serialization. The six structural inputs above are
  the fingerprint. Cost: two designs identical in structure but intended for
  opposite directions collapse to one fingerprint — acceptable, because the
  mechanism is advisory (a false "you already tried this" is a soft nudge the
  operator overrides, never a block), and long/short-of-the-same-idea is
  arguably the same *research* attempt anyway.
- **(B) Add a structured `directions: frozenset[Direction]` to
  `StrategyDesign`** (mirroring `StrategyRequest`) and include its sorted values.
  Faithful to decision #3, but **expands scope well beyond Slice 5**: it edits a
  frozen Slice-1 pydantic model, changes the write-once `design_json` byte shape
  (rippling into every existing `StrategyDesign` fixture and the minting
  binding-equality check `design_json != design.model_dump_json()`), and needs
  its own contract-validator + acceptance work. Not additive; high blast radius.
- **(C) Parse the direction out of `behavior`/`signals` prose.** Rejected:
  non-deterministic and a direct violation of the prose-exclusion rule.

**This design specifies (A)** and flags (B) as the alternative to elect if the
user wants direction in the fingerprint. **This is the #1 open question and the
top pre-apply risk (see §11 / §12).**

### 3.4 Exact canonicalization (byte-stable)

Mirrors `rtb.campaign.manifest.canonical_manifest_json()`'s recipe verbatim:

```python
payload = {
    "v": FINGERPRINT_VERSION,
    "symbol": design.market.symbol,
    "timeframe": design.market.timeframe,
    "evaluate_on": design.execution.evaluate_on.value,
    "sizing_mode": design.risk.mode.value,
    "capabilities": sorted(c.name for c in design.required_capabilities),
    "parameters": sorted([p.name, p.type.value] for p in design.parameters),
}
canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
```

- `sort_keys=True` + tight `separators` ⇒ key-insertion order is irrelevant and
  no insignificant whitespace enters the hash (same guarantee `run_hash()` /
  `package_sha256()` rely on).
- `"v"` (a small algorithm-version tag inside the hashed payload) lets a future
  fingerprint v2 be distinguished; v1 and v2 rows simply never cross-match,
  which is acceptable for an advisory index (documented limitation).
- **Empty collections:** zero parameters ⇒ `"parameters": []`; zero
  capabilities ⇒ `"capabilities": []` — a real empty JSON array, deterministic
  and distinct from a populated one.
- **Sorting is total:** `sorted([name, type])` on 2-element `str` lists orders
  by name then type; capability names sort as plain strings. No `TypeError`
  path (all elements are `str`).
- **Duplicates:** `required_capabilities` / `parameters` duplicates are already
  rejected by `validate_strategy_design` (`CapabilityPolicyError` /
  `ParameterPolicyError`), so a *drafted* design never carries them. A
  shape-valid-but-not-policy-valid design fed only to `check_prior_attempts`
  (shape-only, §6.2) could; `sorted()` keeps duplicates and stays deterministic,
  so the function is total either way. Documented; no dedup applied.

Determinism proof obligations become unit tests (§9.1).

---

## 4. Migration 016

### 4.1 DDL (the first `ALTER TABLE` / `CREATE INDEX` in the ledger)

No prior migration uses `ALTER TABLE ADD COLUMN` or `CREATE INDEX`; 016 is the
first. It is additive on top of 001-015, which stay byte-identical.

```sql
-- Change rtb-flow-generation-front, Slice 5 (design-slice5.md):
-- additive on top of migrations 001-015 -- does NOT modify any prior
-- migration script (001-015 remain byte-identical; 015 golden-pinned).
-- Adds ONE nullable column carrying the design's advisory STRUCTURAL
-- fingerprint (computed once at draft/register time from design_json's
-- structural identity), plus ONE partial index for O(1)-ish prior-attempt
-- lookup. Purely advisory anti-repetition -- no CHECK, no trigger, no FK.
ALTER TABLE strategy_designs ADD COLUMN fingerprint TEXT;

CREATE INDEX idx_strategy_designs_fingerprint
    ON strategy_designs (fingerprint)
    WHERE fingerprint IS NOT NULL;
```

- **STRICT-table legality:** `ADD COLUMN` on a STRICT table is permitted when the
  column's type is a STRICT type (`TEXT`) and the column is nullable with no
  non-constant default — satisfied. Existing (pre-016) rows get `fingerprint =
  NULL`.
- **Partial index** `WHERE fingerprint IS NOT NULL`: lookups are always
  `WHERE fingerprint = ?` with a concrete non-null argument, so the partial
  index fully covers them while excluding every NULL (all pre-016 rows) from the
  index — smaller, and semantically aligned with "a NULL fingerprint never
  matches". (Plain non-partial index is an acceptable fallback; partial is
  recommended.)
- No `RAISE()` text in 016 ⇒ the `||`-concatenation RAISE-lint is trivially
  green.

### 4.2 Immutability-trigger decision — **NO new trigger**

`fingerprint` is written exactly once, by `draft()`'s INSERT. The only
legitimate UPDATE against a `strategy_designs` row — `finalize_generated()` /
`finalize_failed()`, which fire only while `OLD.status = 'DRAFTED'` — does not
name the `fingerprint` column, so the value carries over untouched, and once the
row is terminal, `strategy_designs_terminal_immutable` already refuses *every*
further UPDATE.

Therefore `fingerprint` **inherits `design_json`'s exact protection profile**:
both are set at INSERT, neither has a column-specific immutability trigger, and
both are frozen at terminal by `strategy_designs_terminal_immutable`.

Rejected alternative — a dedicated `strategy_designs_fingerprint_immutable`
trigger (`WHEN NEW.fingerprint IS NOT OLD.fingerprint`): it would make
`fingerprint` *stricter* than the `design_json` it is derived from (which stays
raw-SQL-mutable while DRAFTED), an asymmetry that could freeze a fingerprint
while a still-DRAFTED `design_json` is edited by raw SQL, yielding a
stale/inconsistent pair the current design avoids. It also adds trigger surface
and a larger golden for zero real gain (the repository is the sole writer and
never rewrites a drafted row). So: **no trigger; migration 016 is a pure
ALTER + partial index.**

> **⚠ CORRECTION (2026-07-26, change `rtb-flow-schema-minting-hardening`,
> migration 018):** the premise above — "`design_json` ... stays raw-SQL-mutable
> while DRAFTED" — was true when this section was written (schema HEAD =
> migration 015) but went stale the moment migration 016 shipped
> `strategy_designs_design_json_immutable`, which fires on ANY status,
> including DRAFTED. By the time migration 017 (this slice's fingerprint
> column) actually shipped, `design_json` was ALREADY write-once from INSERT
> onward, not merely "raw-SQL-mutable while DRAFTED" — so the asymmetry this
> section warned about never existed at ship time, and the "no trigger"
> decision above executed on a false premise: `fingerprint` was left strictly
> WEAKER than `design_json`, not merely no-stricter, exactly reproducing the
> asymmetry this section thought it was avoiding. Confirmed by execution: a
> raw `UPDATE strategy_designs SET fingerprint='deadbeef'` against a DRAFTED
> row committed cleanly; the identical statement naming `design_json` was
> refused. Four independent auditors (change `rtb-flow-schema-minting-
> hardening`) confirmed this. Migration 018 adds the previously-rejected
> `strategy_designs_fingerprint_immutable` trigger after all, now symmetric
> WITH `design_json`'s actual (post-016) protection rather than asymmetric
> against it — see `schema.py`'s migration 018 comment and
> `test_storage_schema_migration_018.py` for the closure. Read the
> "Immutability decision" above as historical rationale for the ORIGINAL
> (pre-016) schema state, not as a description of the schema this slice
> actually shipped against.

### 4.3 Golden-pin plan

- Add `_MIGRATION_016_STRATEGY_DESIGNS_FINGERPRINT` string constant + append
  `(16, _MIGRATION_016_STRATEGY_DESIGNS_FINGERPRINT)` to `MIGRATIONS`.
- New `test_storage_schema_migration_016.py`, mirroring `…_015.py`:
  - `_PRIOR_GOLDENS` covers **001-015** — the fourteen 001-014 hashes copied
    verbatim from the 015 test **plus** migration 015's own pinned hash
    `cf24cb3f26f6cca7a95ee6e551563c55282e7044cb32f9dd73930fa388ef7547`.
  - `_MIGRATION_016_GOLDEN_SHA256` computed from the ACTUAL constant once
    written (never hand-typed).
  - Assertions: `current_version == 16`, `latest_version() == 16`,
    `MIGRATIONS` has exactly 16 entries in order, 001-015 byte-identical to
    golden, 016 byte-identical to golden, downgrade below 16 rejected,
    apply-on-top-of-a-version-15 DB, RAISE-lint green, `fingerprint` column
    present in `PRAGMA table_info(strategy_designs)`, index
    `idx_strategy_designs_fingerprint` present in `sqlite_master`, and a row
    inserted before the column existed (or with `fingerprint` omitted) reads
    back `fingerprint IS NULL`.
- The existing `test_storage_schema_migration_015.py` is **untouched** and stays
  green — 016 does not modify migration 015's SQL text, so 015's self-golden and
  the 001-014 goldens it pins remain valid.

---

## 5. Repository (`rtb.storage.strategy_designs`)

The storage layer stays free of any `rtb.flow` import and performs no JSON
parsing — it never *computes* a fingerprint, it only *stores* and *reads* one.

### 5.1 Column + record

- Append `"fingerprint"` to `_STRATEGY_DESIGN_COLUMNS` **as the last element**
  (matching SQLite's `ADD COLUMN` end-of-table placement, so positional
  `StrategyDesignRecord(*row)` unpacking stays correct).
- Add `fingerprint: str | None` as the **last** field of `StrategyDesignRecord`.

### 5.2 `draft()` — thread the fingerprint from the caller

The caller (`register_strategy_design`) already holds the `StrategyDesign`
object and computes the fingerprint; `draft()` just persists it. Signature:

```python
def draft(self, *, campaign_id, design_id, design_json,
          created_at_utc, fingerprint: str | None = None) -> StrategyDesignRecord:
```

`fingerprint` is a keyword-only argument **defaulting to `None`**. Rationale:

- The storage layer must not import `rtb.flow` (its module contract), so it
  cannot derive the fingerprint from `design_json` itself — the caller supplies
  it. This keeps layering intact.
- A `None` default means every existing `draft()` caller that does **not** pass
  a fingerprint stores `NULL` — byte-for-byte the same row a pre-016 design or a
  raw-SQL insert produces, so the storage-layer and minting tests that call
  `draft(...)` with a raw `design_json` string and no design object **stay green
  unchanged** (they simply store NULL, which never matches — correct
  backward-compat behavior).
- The **sole production caller**, `register_strategy_design`, always passes a
  real fingerprint, so every genuinely-registered row is indexed.

INSERT SQL adds the `fingerprint` column + one bound `?`:

```sql
INSERT INTO strategy_designs
 (design_id, campaign_id, design_json, status, candidate_id, code_sha256,
  failure_stage, created_at_utc, finalized_at_utc, fingerprint)
VALUES (?, ?, ?, 'DRAFTED', NULL, NULL, NULL, ?, NULL, ?)
```

`finalize_generated()` / `finalize_failed()` are **unchanged** — they must not
name `fingerprint`, preserving the write-once/immutable-at-terminal guarantee.

### 5.3 Prior-attempt lookup

```python
@dataclass(frozen=True, slots=True)
class PriorAttemptRecord:
    design_id: str
    generation_outcome: str          # strategy_designs.status
    failure_stage: str | None        # strategy_designs.failure_stage
    candidate_id: str | None         # candidates.candidate_id (public text) or None
    candidate_state: str | None      # candidates.state (a CandidateState value) or None
    recorded_at: str                 # strategy_designs.created_at_utc

def prior_attempts_for(self, fingerprint: str | None) -> list[PriorAttemptRecord]:
    if fingerprint is None:
        return []                     # a NULL fingerprint never matches (explicit short-circuit)
    rows = self._conn.execute(
        "SELECT sd.design_id, sd.status, sd.failure_stage, sd.created_at_utc, "
        "       c.candidate_id, c.state "
        "FROM strategy_designs AS sd "
        "LEFT JOIN candidates AS c ON sd.candidate_id = c.id "
        "WHERE sd.fingerprint = ? "
        "ORDER BY sd.id",
        (fingerprint,),
    ).fetchall()
    return [PriorAttemptRecord(*row) for row in rows]
```

- **Read-only, parameterized.** No mutation, no clock.
- **NULL handling, two ways:** (1) explicit `None` short-circuit; (2) even a
  non-null query can never match a stored `NULL` (`x = ?` is `NULL`, i.e. false,
  for a NULL `x`) — so pre-016 rows and any NULL-fingerprint row are invisible to
  the lookup by construction.
- **`LEFT JOIN candidates`:** DRAFTED / GENERATION_FAILED rows (candidate_id
  NULL) still return, with `candidate_id` / `candidate_state` as `None`. A
  GENERATED row surfaces the candidate's **public** `candidate_id` text (portable
  across DB restores, per the manifest precedent) and its current
  `candidates.state`.
- **Global, not campaign-scoped:** anti-repetition asks "was this *ever*
  attempted", so the lookup spans the whole `strategy_designs` history across all
  campaigns. Documented.
- **Deterministic order:** `ORDER BY sd.id` (registration order).

### 5.4 Outcome-summary mapping

No transformation is required. `generation_outcome` is `strategy_designs.status`
(`DRAFTED` / `GENERATED` / `GENERATION_FAILED`); `failure_stage` accompanies a
`GENERATION_FAILED`; `candidate_state` is the raw `candidates.state`, which is
already exactly one `CandidateState` value — `CANDIDATE_REJECTED`,
`APPROVED_FOR_DEMO`, or an in-flight research state (`GENERATED`, `COMPILED`,
`BACKTESTED`, `OPTIMIZED`, `OUT_OF_SAMPLE_PASSED`, …). The advisory reader
interprets the pair `(generation_outcome, candidate_state)`; the code surfaces
the strings, never re-encodes them.

---

## 6. Authoring wiring (`rtb.flow.authoring` + `rtb.mcp.authoring`)

### 6.1 `register_strategy_design` gains `prior_attempts`

Insert two steps into the existing `validate → slug → precheck → scaffold →
draft` order, right before the `draft()` call:

1. Compute `fingerprint = strategy_fingerprint(strategy_design)` (right after
   `validate_strategy_design`, where the object is known-valid).
2. `prior = StrategyDesignRepository(conn).prior_attempts_for(fingerprint)` —
   **before** drafting the new row, so the just-registered design can never
   appear in its own `prior_attempts` (the exclusion requirement is satisfied
   structurally by ordering, not by a post-filter).
3. `draft(..., fingerprint=fingerprint)` as today.

Return shape gains one key:

```python
{"design_id": design_id, "workspace_dir": str(project_dir),
 "status": "DRAFTED",
 "prior_attempts": [_prior_attempt_payload(r) for r in prior]}
```

`prior_attempts` is `[]` when there is no prior match. Registration proceeds
**regardless** of the list's contents — advisory, never blocks.

`_prior_attempt_payload(record: PriorAttemptRecord) -> dict[str, object]` is a
small pure formatter shared with `check_prior_attempts`, producing:

```json
{"design_id": "...", "generation_outcome": "GENERATED",
 "failure_stage": null, "candidate_id": "cand_...",
 "candidate_state": "BACKTESTED", "recorded_at": "2020-..."}
```

### 6.2 New pure domain function `check_prior_attempts`

```python
def check_prior_attempts(
    workspace: AuthoringWorkspace, *, design: StrategyDesign | Mapping[str, object]
) -> dict[str, object]:
    strategy_design = StrategyDesign.model_validate(design)      # SHAPE only
    fingerprint = strategy_fingerprint(strategy_design)
    prior = StrategyDesignRepository(workspace.conn).prior_attempts_for(fingerprint)
    return {"fingerprint": fingerprint,
            "prior_attempts": [_prior_attempt_payload(r) for r in prior]}
```

- **Shape-only validation (decision, documented).** It runs `model_validate`
  (pydantic shape) but **not** `validate_strategy_design` (semantic policy), so an
  operator can check a rough/early design *before* investing in making it
  policy-clean — which is exactly when anti-repetition is most valuable. The
  fingerprint only needs the structural fields, all of which shape-validation
  already guarantees. (Minor open question in §11.)
- **Read-only, never registers, never blocks.** No scaffold, no draft, no
  filesystem write. A match is data in `prior_attempts`, never an error.
- Clock-free: it takes no timestamp (it writes nothing).

### 6.3 MCP tool (`rtb.mcp.authoring`) — 5th `AUTHOR_STRATEGY` def, NO new capability

Mirror the four existing tools exactly (`del connection`; `AuthoringContext`;
`FlowError`/`ValidationError` → structured `_error_result`; `KeyError` →
`_missing_argument_result`; the `(OSError, UnicodeError, ValueError, TypeError,
AttributeError)` catch; `_map_database_error` wrapper):

```python
def _make_check_handler(ctx: AuthoringContext) -> _AuthoringToolHandler:
    def _handler(connection, arguments):
        del connection
        try:
            result = check_prior_attempts(ctx.workspace, design=arguments["design"])
        except KeyError as exc:
            return _missing_argument_result(exc)
        except (FlowError, ValidationError) as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result(result)
    return _handler
```

Tool definition:

```python
_CHECK_TOOL = types.Tool(
    name="check_prior_attempts",
    description=(
        "ADVISORY anti-repetition: given a StrategyDesign, compute its structural "
        "fingerprint and return any PRIOR designs with the same structural identity "
        "and how each ended (drafted / generated / generation-failed, and the minted "
        "candidate's current research state). Read-only; NEVER blocks or rejects -- a "
        "match is information, not a veto. NON-TRADE."
    ),
    inputSchema={
        "type": "object",
        "properties": {"design": {"type": "object", "description": "A StrategyDesign JSON object."}},
        "required": ["design"],
    },
)
```

`build_authoring_tool_definitions(ctx)` returns a **5-tuple** — the four existing
defs plus `_AuthoringToolDefinition(tool=_CHECK_TOOL,
handler=_map_database_error(_make_check_handler(ctx)))`. It stays entirely under
`AUTHOR_STRATEGY`; the `Capability` enum and `permissions.factory` are
**untouched** — no new capability member is created (safety invariant intact).

---

## 7. Backward-compat

- Pre-016 rows and any row drafted without a fingerprint carry `fingerprint =
  NULL` and are invisible to `prior_attempts_for` (both by the `None`
  short-circuit and by SQL NULL `=` semantics). No backfill, no migration data
  rewrite.
- `draft()`'s `fingerprint=None` default keeps every existing `draft(...)` call
  site compiling and behaving identically (stores NULL).
- The `register_strategy_design` return dict **gains** a key; the MCP adapter
  passes it through `_text_result` unchanged. Only exact-equality assertions in
  `test_flow_authoring.py` need the new key added (§9).
- Migrations 001-015 are byte-identical; only `latest_version()` and the
  `MIGRATIONS` length change (14→ wait: 15→16).

---

## 8. Sub-slicing

Slice 5 is cohesive and modest (one pure function, one additive migration, one
repo method + a column, one domain function + one MCP def). **Recommendation:
ship as a single slice.** If review workload guards prefer a split, the natural
seam and dependency order is:

- **5a** — `fingerprint.py` + migration 016 (+ golden) + repository
  (`draft` change, `PriorAttemptRecord`, `prior_attempts_for`). Fully testable
  with no MCP surface.
- **5b** — authoring wiring (`register` `prior_attempts`, `check_prior_attempts`
  domain + MCP tool). Depends on 5a.

---

## 9. Test plan

### 9.1 `test_flow_fingerprint.py` (pure)
- **Determinism:** the same design ⇒ identical 64-char lowercase-hex fingerprint
  across repeated calls; `re.fullmatch(r"[0-9a-f]{64}", fp)`.
- **Order-independence:** reordering `parameters` / `required_capabilities` in
  the constructed design ⇒ identical fingerprint (proves the `sorted()` steps).
- **Structural-independence from prose:** mutating `behavior`,
  `signals.entry_description`/`exit_description`, `assumptions`,
  `acceptance_examples`, and `strategy_id` ⇒ **unchanged** fingerprint.
- **Independence from values/ranges:** mutating any parameter
  `default`/`minimum`/`maximum`/`step`/`optimizable`, and `risk`'s
  `risk_per_trade`/`fixed_lot`/`min_lot`/`max_lot`, and `execution.max_positions`,
  and each capability's `tier`/`rationale` ⇒ **unchanged** fingerprint.
- **Collision / discrimination cases:** changing `symbol`, `timeframe`,
  `execution.evaluate_on`, `risk.mode`, a capability **name**, or a parameter
  **name or type** ⇒ **different** fingerprint.
- **Edge cases:** zero parameters, zero required_capabilities, both zero,
  single-parameter, single-capability — all produce a valid, stable hash;
  empty-collection payloads serialize as `[]`.
- **Version tag:** the hashed payload includes `"v": FINGERPRINT_VERSION` (pin
  one known design → known digest as a regression anchor).

### 9.2 `test_storage_schema_migration_016.py`
As enumerated in §4.3 (001-015 golden intact, 016 pinned, `user_version`→16,
column + partial index present, NULL backfill, downgrade rejected, apply-on-15,
RAISE-lint).

### 9.3 `test_storage_strategy_designs.py` (extend)
- `draft(..., fingerprint="…")` stores and round-trips the fingerprint via
  `get()`; `draft(...)` without `fingerprint` stores `NULL` (backward-compat).
- `prior_attempts_for("<fp>")` returns matching rows in `id` order with correct
  `generation_outcome`/`failure_stage`/`recorded_at`.
- `prior_attempts_for` with a fingerprint that has a **GENERATED** row surfaces
  the public `candidate_id` + the candidate's `state` via the JOIN; a
  **DRAFTED** and a **GENERATION_FAILED** row surface `candidate_id=None`,
  `candidate_state=None` (and the failure's `failure_stage`).
- `prior_attempts_for(None)` ⇒ `[]`; a stored-`NULL` row never matches any
  non-null query; a non-matching fingerprint ⇒ `[]`.
- Global scope: rows from **different campaigns** with the same fingerprint all
  appear.
- Existing 4a `draft`/`finalize` tests still pass unchanged.

### 9.4 `test_flow_authoring.py` (extend)
- `register_strategy_design` return now includes `prior_attempts` (`[]` on first
  registration; populated when a prior same-fingerprint design exists) and
  registration **succeeds regardless** of matches (advisory).
- The new row's own design never appears in its own `prior_attempts`.
- `check_prior_attempts` returns `{fingerprint, prior_attempts}`; matches are
  data; it **never raises** on a match; it registers/writes nothing; it works on
  a shape-valid design that would fail `validate_strategy_design` (shape-only).

### 9.5 `test_mcp_authoring*` (extend)
- `build_authoring_tool_definitions` returns **5** defs; `check_prior_attempts`
  present; all under `AUTHOR_STRATEGY` (no new capability).
- Handler maps a missing `design` arg → `MissingArgumentError`, a
  `ValidationError` → structured error, a DB error → `_database_error_result`;
  a happy path returns the advisory JSON. `del connection` honored (MT5
  connection untouched).

### 9.6 Definition of Green
- Full backend suite green, **including** `test_mcp_*` (mcp installed):
  `./.venv/Scripts/python.exe -m pytest -q`.
- Migrations **001-015 golden-intact**; migration **016 golden-pinned**;
  `user_version` reaches 16.
- `ruff` clean (target py314).
- Structural source-scan green (no trade-mutation symbol anywhere under
  `backend/src/rtb`; `fingerprint.py` is pure Python).
- No-generic-dispatch scan green (the new tool is registered only through
  `build_authoring_tool_definitions`, never a generic dispatcher).
- `Capability` enum + `permissions.factory` unchanged; safety invariant intact.

---

## 10. ADR-style decisions (summary)

| # | Decision | Rejected alternative → why |
| --- | --- | --- |
| D1 | Fingerprint lives in a new pure `rtb.flow.fingerprint` module | Fold into `models.py`/`validator.py` → conflates shape/policy with a hash primitive |
| D2 | Six structural inputs; **direction omitted** (resolution A) | (B) add structured `directions` to frozen `StrategyDesign` → non-additive, high blast radius; (C) parse prose → non-deterministic |
| D3 | Canonical `json.dumps(sort_keys, compact)`+sha256, with a `"v"` version tag | Ad-hoc concatenation → whitespace/order fragility |
| D4 | Migration 016 = pure `ALTER ADD COLUMN` + partial index, **no trigger** | Dedicated fingerprint-immutability trigger → stricter than `design_json`, risks stale pair, needless surface |
| D5 | `draft(fingerprint=None)` computed by the caller | Compute inside `draft()` → forces `rtb.flow` import + JSON parse into storage layer |
| D6 | `prior_attempts_for` global, `LEFT JOIN candidates`, NULL-safe | Campaign-scoped → misses cross-campaign repeats; INNER JOIN → drops DRAFTED/FAILED attempts |
| D7 | `check_prior_attempts` shape-only, advisory, under `AUTHOR_STRATEGY` | New capability → violates "no new capability"; full policy validation → unusable on early designs |
| D8 | `prior_attempts` queried **before** draft ⇒ self-exclusion by ordering | Post-draft query + filter own `design_id` → extra work, race-prone |

---

## 11. Open questions
1. **Direction in the fingerprint (blocking-ish).** Confirm resolution **A**
   (omit) vs **B** (additively add structured `directions` to `StrategyDesign`).
   A is designed here; B is a larger, non-additive change. **Needs user answer
   before apply.**
2. **`check_prior_attempts` validation depth.** Shape-only (recommended) vs also
   running `validate_strategy_design`. Shape-only maximizes pre-work usefulness.
3. **Partial vs plain index.** Partial (`WHERE fingerprint IS NOT NULL`)
   recommended; confirm no external tooling expects a plain index on the column.
4. **Symbol normalization.** Verbatim (no case-fold) recommended — confirm
   broker symbol case should stay identity-significant.

## 12. Risks to flag before apply
- **R1 (top):** the direction/`behavior` deviation (§3.3). Applying resolution A
  silently drops "direction" from decision #3's stated inputs. If the user wants
  B, this becomes a cross-model change touching frozen Slice-1 artifacts and the
  write-once `design_json` shape — re-scope before apply.
- **R2:** migration 016 is the ledger's first `ALTER`/`CREATE INDEX`; the golden
  hash must be computed from the real constant (never hand-typed), and the 016
  test must pin **001-015** (remember to add migration 015's own golden to the
  prior-goldens map).
- **R3:** the `register_strategy_design` return-shape change breaks exact-equality
  assertions in `test_flow_authoring.py` — update them in-slice (expected).
- **R4:** advisory-only must be enforced in code review — no `raise`/early-return
  path may be introduced that turns a fingerprint match into a block.
