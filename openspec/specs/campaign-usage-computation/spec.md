# Campaign Usage Computation Specification

## Purpose

Define how each of the six `CampaignUsage` fields checked by
`rtb.campaign.limits.enforce_campaign_limits()` is obtained when
`freeze_and_mint` mints a candidate: which fields are derived from
persisted state, which are echoed caller declarations, and the fail-closed
behavior required of every derivation so the campaign safety ceiling
cannot be silently vacated or a live campaign wrongly rejected.

## Requirements

### Requirement: Four Fields Are Derived, Two Are Echoed

The computation MUST derive `candidate_count`, `parameter_count`,
`optimization_passes`, and `elapsed_runtime_seconds` from persisted
database state and the injected clock. It MUST echo `generation` and
`complexity_score` exactly as declared by the caller, without recomputing
or adjusting them, because no formula for either exists in the codebase
(`rtb.campaign.limits` documents the `complexity_score` formula as
deferred; nothing computes `generation`). A future change MUST NOT alter
this split without an explicit spec amendment.

#### Scenario: Echoed fields pass through unchanged

- GIVEN a caller declares `generation=3` and `complexity_score=12.5`
- WHEN usage is computed for a mint
- THEN `usage.generation == 3` and `usage.complexity_score == 12.5`, unmodified

#### Scenario: Derived fields are never caller-supplied

- GIVEN a caller-declared `generation`/`complexity_score` pair
- WHEN usage is computed
- THEN `candidate_count`, `parameter_count`, `optimization_passes`, and
  `elapsed_runtime_seconds` come only from the database and the injected
  clock, never from a caller-supplied argument for those four fields

### Requirement: `candidate_count` Includes the Pending Candidate

The computation MUST report `candidate_count` as the number of existing
`candidates` rows for the campaign PLUS one, so the application-level
check (`first_violated_limit`'s strict `>`) and the database trigger
`candidates_respect_max_candidates` (a PRE-insert `COUNT(*) >=
max_candidates` check) agree at every value, never disagreeing by
exactly one at the boundary.

#### Scenario: One below the limit mints normally

- GIVEN a campaign with `max_candidates = 10` and exactly 9 existing candidates
- WHEN usage is computed for a 10th pending candidate
- THEN `candidate_count == 10`, which does not exceed the limit, and the mint proceeds

#### Scenario: Exactly at the limit is caught by the application check first

- GIVEN a campaign with `max_candidates = 10` and exactly 10 existing candidates
- WHEN usage is computed for an 11th pending candidate
- THEN `candidate_count == 11`, which exceeds the limit
- AND `enforce_campaign_limits` raises `CampaignLimitExceededError` and commits `CAMPAIGN_REJECTED`
- AND the database trigger never has the chance to abort the insert with an untyped error

### Requirement: `optimization_passes` Is Zero At Mint Time

The computation MUST report `optimization_passes` as `0` for a
freshly-minted candidate, mirroring the schema's own `DEFAULT 0` for a
newly-created row. It MUST NOT sum or otherwise aggregate optimization
passes across the campaign, because ownership of that count belongs
exclusively to `rtb.campaign.optimization_gate`, which increments it
per-candidate after mint time.

#### Scenario: A mint never reports a nonzero optimization-pass count

- GIVEN a campaign whose other candidates have accumulated optimization passes
- WHEN usage is computed for a new candidate being minted
- THEN `usage.optimization_passes == 0`, independent of any other candidate's count

### Requirement: `elapsed_runtime_seconds` Is `now_utc` Minus the Campaign's Persisted Creation Time

The computation MUST derive `elapsed_runtime_seconds` as the difference
between an injected `now_utc` value and the campaign's own persisted
`created_at_utc` column. It MUST NOT read the system clock directly;
`now_utc` MUST be supplied by the caller as an explicit value.

#### Scenario: Elapsed runtime reflects the persisted creation timestamp

- GIVEN a campaign created at `created_at_utc = "2026-01-01T00:00:00+00:00"`
- WHEN usage is computed with an injected `now_utc = "2026-01-01T01:00:00+00:00"`
- THEN `usage.elapsed_runtime_seconds == 3600.0`

#### Scenario: No wall-clock read occurs inside the computation

- GIVEN the computation is invoked with an explicit `now_utc`
- WHEN it runs to completion
- THEN it reads no clock other than the supplied `now_utc` value

### Requirement: A Negative Elapsed Runtime Is Refused, Never Clamped

If the injected `now_utc` is earlier than the campaign's persisted
`created_at_utc`, the computation MUST raise a typed error rather than
returning a clamped or otherwise permissive value. `max_campaign_runtime_seconds`
is checked with `>=` (equal-or-over violates), so under-reporting elapsed
runtime is the permissive direction; a clamp to `0` is the maximal
under-report and would silently disable the runtime ceiling for the
remainder of a campaign already known to have an inconsistent clock
reading.

#### Scenario: now_utc before created_at_utc raises

- GIVEN a campaign with `created_at_utc = "2026-01-01T00:00:00+00:00"`
- WHEN usage is computed with `now_utc = "2025-12-31T23:59:00+00:00"`
- THEN the computation raises a typed error and returns no `CampaignUsage`
- AND no clamped or otherwise substituted value is returned instead

### Requirement: Every Failure Mode Raises a Typed Error the MCP Envelope Renders

Every failure the computation can produce — an unparseable
`created_at_utc` or `now_utc` timestamp, a database read failure, or any
other condition preventing a derivation from completing — MUST raise a
type that is either a `rtb.campaign.errors.CampaignError` subclass or a
`rtb.storage.errors.StorageError` subclass, so it is caught by the
existing `except (CampaignError, StorageError)` clause already present in
`mcp/verification.py`'s `freeze_and_mint` handler. It MUST NOT raise a
bare `ValueError` or `KeyError` for these conditions: an uncaught
`KeyError` would be mislabelled "missing required argument" by that
module's own `_missing_argument_result` handler.

#### Scenario: Unparseable timestamp raises a typed CampaignError

- GIVEN a campaign's persisted `created_at_utc` is not a parseable ISO-8601 UTC timestamp
- WHEN usage is computed
- THEN a `CampaignError` subclass is raised, not a bare `ValueError`
- AND the MCP `freeze_and_mint` handler renders it through its existing structured error envelope

#### Scenario: A database read failure surfaces as a typed error

- GIVEN the `candidates` table read fails with a `sqlite3.DatabaseError`
- WHEN usage is computed
- THEN the failure surfaces as a `StorageError` subclass or is otherwise caught by the existing `except (CampaignError, StorageError)` clause
- AND it is never an unhandled bare `KeyError`

### Requirement: The Computation Is Read-Only and Leaves No Open Transaction

The computation MUST perform no write to any table and MUST NOT leave a
transaction open on the connection it uses, because
`enforce_campaign_limits` raises a bare `RuntimeError` if `conn.in_transaction`
is already `True` at entry.

#### Scenario: No mutation occurs during usage computation

- GIVEN a campaign and a pending candidate
- WHEN usage is computed
- THEN no row in any table is inserted, updated, or deleted as a side effect

#### Scenario: The connection is not left inside an open transaction

- GIVEN usage has just been computed
- WHEN `enforce_campaign_limits` runs immediately afterward on the same connection
- THEN `conn.in_transaction` is `False` and `enforce_campaign_limits` does not raise `RuntimeError`

### Requirement: No Scoring Formula Is Introduced For `complexity_score`

This capability MUST NOT introduce any formula, heuristic, or derivation
for `complexity_score`. That value remains a caller declaration, echoed
unchanged (see "Four Fields Are Derived, Two Are Echoed").

#### Scenario: complexity_score is never computed from design or database state

- GIVEN a caller-declared `complexity_score`
- WHEN usage is computed
- THEN the returned `complexity_score` is byte-identical to the caller-declared value, and no design attribute or database row was consulted to produce it
