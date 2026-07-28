# Tasks: Campaign Usage Computation

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | Production ~150, tests ~350, docs ~20, total ~520 |
| 400-line budget risk | High |
| Chained PRs recommended | No |
| Suggested split | Single PR |
| Delivery strategy | single-pr |
| Chain strategy | size-exception |

Decision needed before apply: Yes
Chained PRs recommended: No
Chain strategy: size-exception
400-line budget risk: High

Single unit, not chained: the seam-widening sweep, the new module, and the
launcher rewiring are one mechanism — landing the type widening without the
real implementation would leave every fake half-updated, and landing the
implementation without the sweep would leave stale 2-arg fakes failing at
construction. `size:exception` requested because the ~40-site mechanical
sweep inflates the line count without adding independent review surface.

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Real `usage_fn`, widened seam, launcher rewiring, full fake sweep | Single PR | `pytest backend/tests/test_mcp_launcher.py backend/tests/test_campaign_usage.py backend/tests/test_storage_campaigns.py -q` | N/A: pure DB/compute behind an in-process seam, no MT5 terminal involved anywhere in this change | Code-only revert restores the `mcp-server-launcher` refusal state exactly (proposal Rollback Plan); no schema/data depends on this change |

Spec requirement legend — `specs/campaign-usage-computation/spec.md` (8
requirements / 13 scenarios) plus `specs/mcp-stdio-entrypoint/spec.md`'s
superseding delta (1 requirement / 2 scenarios): U1 Four Derived, Two
Echoed (2) — U2 `candidate_count` Includes Pending (2) — U3
`optimization_passes` Is Zero (1) — U4 Elapsed = now_utc − created_at_utc
(2) — U5 Negative Elapsed Refused (1) — U6 Every Failure Is Typed (2) — U7
Read-Only, No Open Transaction (2) — U8 No `complexity_score` Formula (1)
— L1 Seam Supplies Real Usage (2).

**Test placement — DEFAULT suite only.** This change is pure DB/compute
behind an existing in-process seam: no shell, subprocess, VCS, or MT5
terminal boundary anywhere in it (design.md Threat Matrix: N/A). Every new
and modified test in this task list runs in the DEFAULT suite. NONE
require `@pytest.mark.mt5live` or `@pytest.mark.real_terminal`, and none
should be marked with either.

## Phase 1: Seam Shape (types, no behavior yet)

- [x] 1.1 In `backend/src/rtb/campaign/limits.py`, add `CampaignUsageInputs`
      — `@dataclass(frozen=True, slots=True)` with `generation: int`,
      `complexity_score: float`, `now_utc: str` — placed beside
      `CampaignUsage`; add it to `__all__`. (Design Decision 2)
- [x] 1.2 In `backend/src/rtb/campaign/errors.py`, add
      `CampaignUsageComputationError(CampaignError)` and
      `CampaignRuntimeOrderingError(CampaignError)`, each with a docstring
      naming its exact trigger condition; add both to `__all__` and to the
      module's error-hierarchy docstring listing. (Design Decision 4)
- [x] 1.3 Widen `VerificationContext.usage_fn`'s annotation in
      `backend/src/rtb/mcp/verification.py` to
      `Callable[[Campaign, StrategyDesign, CampaignUsageInputs],
      CampaignUsage]`. Two hunks (annotation + `CampaignUsageInputs` import),
      zero behavioural change — no call inside this file changes.
      (Design Decision 2, "zero behavioral edits to that twice-audited
      module")
- [x] 1.4 Widen `usage_fn`'s annotation in
      `backend/src/rtb/flow/verification.py` (currently a 2-arg
      `Callable`) to the 3-arg form; update the call site at
      `freeze_and_mint` to construct
      `CampaignUsageInputs(generation=generation,
      complexity_score=complexity_score, now_utc=now_utc)` and pass it as
      the third positional argument. `generation`/`complexity_score` are
      already parameters `freeze_and_mint` receives; `now_utc` comes from
      the existing clock call already made at this point in the function.

## Phase 2: `candidate_count` Repository Method

- [x] 2.1 Add `CandidateRepository.count_candidates_for_campaign(self,
      campaign_id: int) -> int` in `backend/src/rtb/storage/campaigns.py`,
      placed after `list_candidates_for_campaign`: `SELECT COUNT(*) FROM
      candidates WHERE campaign_id = ?` bound to the INTEGER row id.
      SELECT-only; docstring states it is a count, not a materializing
      read, and that the `+ 1` for the pending candidate is NOT applied
      here. (Design Decision 5)
- [x] 2.2 Test in `backend/tests/test_storage_campaigns.py`: seed two
      campaigns with distinct candidate counts, assert
      `count_candidates_for_campaign` keys on `campaign.id` (row id), never
      on the public text `campaign_id`, and returns 0 for a campaign with
      no candidates. DEFAULT suite.

## Phase 3: `compute_campaign_usage` (the real implementation)

- [x] 3.1 Create `backend/src/rtb/campaign/usage.py`. Module docstring
      states: this module DOES query the DB and read an injected clock
      (scoping `limits.py`'s "never queries the database" docstring claim
      to that module's pure functions, not the package — Design Decision
      3), and that `StrategyDesign` is imported under `TYPE_CHECKING` only
      to avoid a runtime `rtb.campaign -> rtb.flow` import cycle.
- [x] 3.2 Implement timestamp parsing mirroring
      `rtb/orchestrator/driver.py`'s `_parse_datetime`/`_elapsed_seconds`
      precedent: normalize trailing `Z` to `+00:00`,
      `datetime.fromisoformat`, and — the one addition beyond the driver
      precedent — treat a naive parse result as UTC via
      `replace(tzinfo=UTC)` rather than raising, because the stored
      columns are contractually UTC and refusing a naive stored value on
      read-back would be a real over-strict regression. Any `ValueError`
      during parsing raises `CampaignUsageComputationError` naming the
      offending field (`created_at_utc` or `now_utc`). (Design Decision 7)
- [x] 3.3 Implement `compute_campaign_usage(conn, campaign, design,
      inputs) -> CampaignUsage`:
      - `candidate_count = count_candidates_for_campaign(campaign.id) + 1`;
        wrap any `sqlite3.Error` from the count query in
        `CampaignUsageComputationError` via `raise ... from exc`. (U2)
      - `parameter_count = len(design.parameters)`. (U1)
      - `optimization_passes = 0`, unconditionally — no aggregation across
        the campaign's other candidates. (U3)
      - `elapsed_runtime_seconds = now_utc − campaign.created_at_utc` in
        seconds, using the Phase 3.2 parser on both timestamps. (U4)
      - If the parsed difference is strictly negative, raise
        `CampaignRuntimeOrderingError` naming both timestamps and the
        delta; `elapsed == 0.0` is NOT an error and passes through.
        **Do NOT clamp to 0 anywhere in this path** — design.md Decision 1
        reverses the proposal's original clamp-and-log choice; a negative
        elapsed value is a typed refusal, never a substituted value. (U5)
      - `generation` and `complexity_score` are echoed byte-identically
        from `inputs`, never recomputed, never touching `design` or the
        database for either value. (U1, U8)
- [x] 3.4 Implement `make_usage_fn(conn) -> Callable[[Campaign,
      StrategyDesign, CampaignUsageInputs], CampaignUsage]` returning a
      closure over `conn` that calls `compute_campaign_usage`, mirroring
      `flow.adapters.make_real_*_fn`'s factory shape. (Design Decision 3)
- [x] 3.5 Test `backend/tests/test_campaign_usage.py` — echoed fields
      (U1 "Echoed fields pass through unchanged"): a seeded campaign,
      `inputs.generation=3`, `inputs.complexity_score=12.5`; assert
      `usage.generation == 3` and `usage.complexity_score == 12.5`
      unmodified, and that no design attribute or DB row was consulted for
      either (U8 "complexity_score is never computed from design or
      database state"). DEFAULT suite.
- [x] 3.6 Test — `optimization_passes` (U3): seed OTHER candidates on the
      same campaign with nonzero `optimization_passes`; assert a freshly
      computed usage still reports `0`. DEFAULT suite.
- [x] 3.7 Test — elapsed runtime happy path (U4): `created_at_utc =
      "2026-01-01T00:00:00+00:00"`, `now_utc =
      "2026-01-01T01:00:00+00:00"` → `elapsed_runtime_seconds == 3600.0`;
      and a second test asserting the computation reads no clock other
      than the supplied `now_utc` (no `datetime.utcnow()`/`time.time()`
      call inside `usage.py`). DEFAULT suite.
- [x] 3.8 Test — unparseable timestamps (U6): malformed
      `created_at_utc` and malformed `now_utc`, each independently, both
      raise `CampaignUsageComputationError`; assert
      `issubclass(CampaignUsageComputationError, CampaignError)`. DEFAULT
      suite.
- [x] 3.9 Test — DB read failure wrap (U6, U7): simulate a `sqlite3.Error`
      from the count query (e.g. a closed/broken connection or a
      monkeypatched cursor); assert it surfaces as
      `CampaignUsageComputationError` with `__cause__` preserved, never a
      bare `sqlite3.Error`, `ValueError`, or `KeyError`. DEFAULT suite.
- [x] 3.10 Test — no open transaction (U7): call
      `compute_campaign_usage` on a fresh autocommit connection; assert
      `conn.in_transaction is False` immediately after it returns, and
      that calling `enforce_campaign_limits` on the same connection right
      after does NOT raise the `RuntimeError` guarded at
      `limits.py:234-243`. DEFAULT suite.

## Phase 4: `candidate_count` Boundary Agreement (both directions)

- [x] 4.1 Test `backend/tests/test_campaign_usage.py` (or
      `test_campaign_limits.py`, wherever `enforce_campaign_limits`'s
      existing boundary tests live) — **one below the limit**: seed a
      campaign with `max_candidates = 10` and exactly 9 existing
      `candidates` rows; compute usage for the pending 10th; assert
      `usage.candidate_count == 10`, `enforce_campaign_limits` does NOT
      raise, and the mint proceeds. (U2 scenario "One below the limit
      mints normally") DEFAULT suite.
- [x] 4.2 Test — **exactly at the limit**: seed the same campaign with
      exactly 10 existing rows; compute usage for the pending 11th; assert
      `usage.candidate_count == 11`, `enforce_campaign_limits` raises
      `CampaignLimitExceededError`, the campaign is committed
      `CAMPAIGN_REJECTED`, and — driving the mint through
      `mint_generated_candidate`/`freeze_and_mint` end-to-end rather than
      calling `enforce_campaign_limits` alone — the DB trigger
      `candidates_respect_max_candidates` NEVER fires (no raw
      `sqlite3.IntegrityError`/`RAISE(ABORT)` surfaces; the typed
      application error wins the race by construction). (U2 scenario
      "Exactly at the limit is caught by the application check first")
      DEFAULT suite.

## Phase 5: Launcher Rewiring (`mcp/__main__.py`)

- [x] 5.1 Delete `_usage_fn` (currently `mcp/__main__.py:224-232`) and
      `CampaignUsageUnavailableError` (currently `:200-...`), including
      its `__all__` entry (currently `:161`). No residual reference to
      either name anywhere under `backend/src/`. (Design Decision 4,
      "retired... deleted from `mcp/__main__.py` along with `_usage_fn`
      and the `__all__` entry")
- [x] 5.2 Replace the `usage_fn=_usage_fn` wiring (currently
      `mcp/__main__.py:741`) with `usage_fn=make_usage_fn(conn)`, binding
      the SAME connection object used to build `VerificationWorkspace`, so
      the count sees exactly the state the mint will run against. (Design
      Decision 3, Decision 6)
- [x] 5.3 Grep `backend/src/rtb` for `CampaignUsageUnavailableError` and
      `_usage_fn` after 5.1-5.2 and confirm zero matches — this is the
      completeness check for the deletion, not an assumption.

## Phase 6: `test_mcp_launcher.py` — the deliberate breaks (apply exactly, no more, no less)

Direction guard, binding for all of Phase 6: do NOT reintroduce a raising
stub for `usage_fn`, and do NOT relax any surviving assertion to accept an
arbitrary error name or a wider match than what replaces it below. The
anti-fabrication property the deleted tests carried MUST move to 6.3 (the
mismatch-guard test with a non-echoing fake) and to Phase 3/4's per-field
derivation and boundary tests — it must not simply disappear.

- [x] 6.1 DELETE `TestUsageFn` in its entirety (currently `:504-514`:
      `test_usage_fn_always_raises_campaign_usage_unavailable_error` and
      `test_campaign_usage_unavailable_error_is_a_campaign_error`). Do not
      leave an empty class; remove the class and its two methods together.
- [x] 6.2 REWIRE `_launcher_verification_context` (currently
      `:1129-1151`): replace `usage_fn=mcp_main._usage_fn` with
      `usage_fn=mcp_main.make_usage_fn(conn)`. Update the function's
      docstring, which currently claims to prove "the launcher's own
      usage-seam wiring" via the refusal — it must now describe proving
      the REAL wiring.
- [x] 6.3 KEEP `test_bootstrap_wires_usage_fn_through_to_freeze_and_mint`
      (currently `:979-...`) with its assertions FLIPPED: the mint
      `status` must be `"minted"` for an otherwise-mintable candidate (or,
      in a limit-seeded variant, the typed `CampaignLimitExceededError`
      envelope) — never `"error": "CampaignUsageUnavailableError"`. The
      test must still supply `generation`/`complexity_score` in the
      dispatch payload (already present at `:1272-1273`) and, as a
      regression pin for the mismatch guard, add a companion assertion or
      sibling test using a non-echoing fake `usage_fn` that still raises
      `CampaignUsageMismatchError` — this is the replacement for the
      anti-fabrication property `TestUsageFn` used to carry.
- [x] 6.4 FLIP the envelope assertions currently at `:1278-1281`
      (`mint_result["status"] == "error"`,
      `mint_result["error"] == "CampaignUsageUnavailableError"`, the
      `"never built"` message match) to assert a successful mint (or a
      `CampaignLimitExceededError` envelope for a variant that seeds the
      limit), consistent with 6.3.
- [x] 6.5 Confirm `test_authoring_and_verify_tools_are_unaffected_by_the_
      usage_refusal` (following `:1286`) still passes unmodified in intent
      — rename only if its name references the retired refusal — proving
      L1's "authoring and verify tools are unaffected" scenario now holds
      for the real seam rather than the refusal.

## Phase 7: Signature-Widening Sweep (every `usage_fn=` supplier)

- [x] 7.1 Grep `backend/` for `usage_fn` (not just `usage_fn=`) across
      `backend/src` and `backend/tests`; enumerate every call site and
      every fake/stub definition that constructs or supplies a
      `usage_fn`. Design.md names ~40 sites across 6 distinct fake
      definitions in `test_flow_verification.py`,
      `test_mcp_verification.py`, `test_mcp_authoring.py`,
      `test_mcp_server.py`, `test_flow_verification_live.py`, and
      `test_mcp_launcher.py` — treat that list as a floor to re-verify,
      not a ceiling to assume.
- [x] 7.2 Update every fake `usage_fn` definition found in 7.1 to accept
      the third `CampaignUsageInputs` parameter and to ECHO
      `inputs.generation`/`inputs.complexity_score` into the returned
      `CampaignUsage` (matching the production contract), rather than
      returning hardcoded values for those two fields.
- [x] 7.3 **Completeness verification — do not assume, prove.** Run
      `pytest -q` for the full default suite after 7.1-7.2. Because
      `usage_fn` is a `Callable[[Campaign, StrategyDesign,
      CampaignUsageInputs], CampaignUsage]` (not a `Protocol` with runtime
      arity enforcement), a stale 2-arg fake fails LOUDLY at the call site
      with a `TypeError` on invocation, not silently — confirm this by
      showing the full suite is green ONLY after every site in 7.1's
      enumeration is updated (a single missed 2-arg fake surfaces here).
      Re-run the grep from 7.1 as a final diff-completeness check: every
      matched definition must reference `CampaignUsageInputs` or the
      third-parameter name.

## Phase 8: Typed-Error-Through-MCP-Envelope Confirmation

- [x] 8.1 Test in `backend/tests/test_mcp_verification.py` (or
      `test_campaign_usage.py`, wherever the MCP-level `freeze_and_mint`
      dispatch tests live): dispatch `freeze_and_mint` against a seeded
      campaign whose `created_at_utc` is AFTER an injected `now_utc`
      (forcing `CampaignRuntimeOrderingError`), through the real
      `mcp/verification.py` handler — not by calling `usage.py` directly.
      Assert the structured envelope is `{"status": "error", "error":
      "CampaignRuntimeOrderingError", ...}`, riding the existing `except
      (CampaignError, StorageError)` clause at `mcp/verification.py:258`,
      and that no bare `ValueError`/`KeyError` traceback escapes the
      dispatch call. (U6 "Unparseable timestamp raises a typed
      CampaignError", generalized to the ordering error — both ride the
      same clause)
- [x] 8.2 Confirm (via the same dispatch path, or a targeted unit test)
      that an unparseable stored `created_at_utc` also surfaces through
      the identical envelope shape with `error ==
      "CampaignUsageComputationError"`, never mislabelled by
      `_missing_argument_result` as a missing-argument `KeyError`.

## Phase 9: Schema Migration Check (verify the "no migration" claim, don't assume it)

- [x] 9.1 Confirm every column this change reads already exists at the
      current schema version (`PRAGMA user_version` 20, per `CLAUDE.md`):
      `candidates` (for the COUNT), `campaigns.created_at_utc`, and
      `candidates.parameter_count` — cross-check against
      `backend/src/rtb/storage/schema.py`'s live DDL, not against
      design.md's assertion alone.
- [x] 9.2 Confirm `MIGRATIONS` in `backend/src/rtb/storage/schema.py`
      gains NO new entry, and `test_storage_schema_migration_020.py`'s
      byte-identity/golden-hash assertions are unaffected by this change
      — run that test file specifically and show it green with zero
      modification. DEFAULT suite.
- [x] 9.3 If 9.1 turns up any column this design assumed but the live
      schema lacks, STOP and escalate before proceeding to Phase 3 — do
      not add an ad hoc migration to patch over a wrong assumption inside
      this task list.

## Phase 10: Structural Safety & Lint

- [x] 10.1 Confirm `backend/src/rtb/campaign/usage.py` falls under
      `test_permissions.py::TestNoTradeCapabilityExists`'s scan target
      (regex + AST over `backend/src/rtb`); run it and confirm zero
      offending matches, `Capability`/`MODE_CAPABILITIES` byte-identical
      before and after.
- [x] 10.2 Run `./.venv/Scripts/python.exe -m ruff check .`; confirm zero
      findings across every file touched in Phases 1-8. `ruff format` is
      NOT adopted by this project (`CLAUDE.md` "Linting") — no formatting
      task, do not run `ruff format --check`.

## Phase 11: Delivery Evidence

- [x] 11.1 Run `pytest backend/tests/test_campaign_usage.py
      backend/tests/test_storage_campaigns.py
      backend/tests/test_mcp_launcher.py -q` (the directly touched
      modules) and paste the raw output.
- [x] 11.2 Run `./.venv/Scripts/python.exe -m pytest
      --ignore=backend/tests/test_mcp_server.py -q` (full default suite)
      and paste the raw output; confirm no test anywhere is newly marked
      `@pytest.mark.mt5live`/`@pytest.mark.real_terminal` by this change.
- [x] 11.3 Run `./.venv/Scripts/python.exe -m ruff check .` and paste the
      raw output as final delivery evidence, matching 10.2's result.

## Out of scope (see proposal)

- No `complexity_score` formula (U8; stays a caller declaration forever).
- No new `Capability`, `MODE_CAPABILITIES` change, or schema migration
  (Phase 9 verifies this claim rather than assuming it).
- No `run_candidate_pipeline` wiring (no production call site).
- No tolerance/epsilon window on the negative-elapsed check (design.md
  Decision 1, point 4 — deliberately rejected as an unjustified magic
  constant).
