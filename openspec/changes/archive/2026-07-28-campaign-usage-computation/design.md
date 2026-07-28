# Design: Campaign Usage Computation

## Context

`freeze_and_mint` fetches the `Campaign` row itself
(`flow/verification.py:1036`, wrapping the repository's `KeyError` into
`CampaignNotFoundError`) and only then calls `usage = usage_fn(campaign,
design)` (`:1042`). Downstream, `mint_generated_candidate` runs the
echo/mismatch guard (`minting.py:298`) and then
`enforce_campaign_limits` as a standalone step outside any transaction
(`minting.py:311`, guard at `limits.py:234`). The MCP handler for
`freeze_and_mint` catches `(CampaignError, StorageError)` at
`mcp/verification.py:258` and is additionally wrapped by
`_map_database_error` (`:376`). Every decision below is constrained by
those facts.

## Decision 1 — Negative elapsed runtime RAISES a typed error. This reverses only this proposal's FIRST DRAFT of Decision 3; the delivered `proposal.md` already agrees (its own Decision 3 is titled "negative elapsed runtime RAISES; it is never clamped").

This proposal's first draft chose clamp-to-0-and-log, citing the
"over-strict is a regression" lesson. That lesson was misapplied, and the
polarity analysis the proposal itself performs for every other field says
so:

1. **Clamping is fail-open, maximally.** The runtime comparison is
   `elapsed_runtime_seconds >= max_campaign_runtime_seconds`
   (`limits.py:191`) — a ceiling where UNDER-reporting is the
   permissive direction. Clamping a negative to 0 is the maximal
   under-report: it asserts the campaign has consumed zero runtime
   budget. If `created_at_utc` were ever wrong toward the future, the
   runtime ceiling would be permanently and SILENTLY disabled — the
   exact failure `docs/ROADMAP.md` names when calling this seam a
   blocker ("get it wrong toward zero and the campaign limits silently
   never bite"). A stderr log line does not repair that: nothing reads
   the launcher's stderr on a schedule, and the mint SUCCEEDS.
2. **The refusal cannot fire on healthy inputs.** The over-strict
   lesson demands identifying the property that actually means danger
   and checking whether the refusal reaches healthy inputs. Here it
   cannot: both timestamps come from the same UTC clock family
   (`_now_utc_iso`, `mcp/__main__.py:217`; `created_at_utc` written at
   campaign creation), and the campaign row necessarily exists before
   `freeze_and_mint` can read it — in practice minutes before, since
   authoring, compilation, and a full diagnostic backtest all run in
   between. `created_at_utc` is strictly in the past by construction. A
   negative difference is therefore never jitter; it is an ordering
   violation — a corrupted timestamp or a stepped clock. That IS the
   dangerous property.
3. **The refusal is not an outage.** It is a `CampaignError` subclass
   riding the existing structured envelope: the operator sees an
   actionable diagnosis naming both timestamps. Nothing is mutated and
   nothing is rejected terminally — contrast `enforce_campaign_limits`,
   which commits an irreversible `CAMPAIGN_REJECTED`. A false raise
   costs one retried mint after fixing the clock; a false clamp costs
   the ceiling, forever, silently. The costs are asymmetric and both
   favor raising.
4. **No tolerance window.** The obvious objection is sub-second NTP
   jitter. Deliberately NOT answered with an epsilon: any window is an
   unjustified magic constant — the defect class this repo has been
   bitten by before (the R2-S2 tolerance comment off by 10x, the
   retired `_INDICATOR_SCALE_CEILING`). And the ordering argument makes
   it unnecessary: the true gap between the two readings is minutes,
   so a skew large enough to invert it is a stepped clock, not slew.
   Zero is allowed (`elapsed == 0.0` is not an ordering violation);
   only strictly negative raises.

## Decision 2 — Seam shape: a frozen inputs dataclass, third positional parameter

**Chosen**: `usage_fn: Callable[[Campaign, StrategyDesign,
CampaignUsageInputs], CampaignUsage]`, where `CampaignUsageInputs` is a
frozen/slots dataclass `(generation: int, complexity_score: float,
now_utc: str)` living in `rtb/campaign/limits.py` beside
`CampaignUsage` — the declared half next to the computed half. The call
site (`flow/verification.py:1042`) becomes
`usage_fn(campaign, design, CampaignUsageInputs(generation=...,
complexity_score=..., now_utc=now_utc))`.

**Rejected — positional widening** to a 5-arg callable: an
`(int, float, str)` positional tail invites transposition, and any
future field breaks every implementation and every fake again (~6
distinct fake definitions across `test_flow_verification.py`,
`test_mcp_verification.py`, `test_mcp_authoring.py:156`,
`test_mcp_server.py:187`, `test_flow_verification_live.py:255`,
`test_mcp_launcher.py`). With the dataclass, a future field with a
default breaks nothing.

**Rejected — keyword-only parameters**: `typing.Callable` cannot
express them; it would force a `Protocol`, heavier than the plain
`Callable` aliases this codebase's seams use (`flow/deps.py`).

`mcp/verification.py` gains exactly two hunks and NO behavioural change:
the widened `VerificationContext.usage_fn` annotation, and an import of
`CampaignUsageInputs`. (Earlier drafts of this line said "annotation
only", which understated it by the import hunk; the file uses postponed
annotation evaluation, so the import binds a name and changes no call.)
The threading of
`generation`/`complexity_score` happens inside `freeze_and_mint`, which
already receives both. Zero behavioral edits to that twice-audited
module.

## Decision 3 — Module home: `rtb/campaign/usage.py`, confirmed with evidence

The apparent objection — `CampaignUsage`'s own CLASS docstring
(`limits.py:166`) says "Every field is CALLER-supplied -- this module
never queries the database or reads a clock to compute usage" — scopes
to `limits.py`'s pure functions, not to the package. The package
routinely takes `conn`: `enforce_campaign_limits` itself issues an
`UPDATE` (`limits.py:260`), and `machine.py`, `service.py`, and every
gate module construct storage repositories over a passed `conn`.
Moreover that same docstring assigns computing usage to "the caller's
(PR3/PR4 service and integration layer's) responsibility" — and PR3
(`rtb.campaign.service`) lives in this same package. `usage.py` beside
`limits.py` is the stated owner finally built.

Shape: `compute_campaign_usage(conn, campaign, design, inputs) ->
CampaignUsage` plus a factory `make_usage_fn(conn)` returning the
3-arg closure (mirrors `flow.adapters.make_real_*_fn`). The
`StrategyDesign` annotation is imported under `TYPE_CHECKING` only —
at runtime the function touches `design.parameters` by attribute — so
no runtime `rtb.campaign -> rtb.flow` edge exists and no import cycle
with `rtb.flow.minting -> rtb.campaign.limits` can form.

## Decision 4 — Error taxonomy: two new `CampaignError` subclasses; `CampaignUsageUnavailableError` retired

In `rtb/campaign/errors.py` (the package's single error module):

- `CampaignUsageComputationError(CampaignError)` — unparseable
  `created_at_utc`, unparseable `now_utc`, and any `sqlite3.Error`
  from the count query (wrapped with `raise ... from exc`, message
  naming the campaign and operation). Wrapping the DB failure is
  required by the contract that every failure mode rides
  `mcp/verification.py:258`; a raw `sqlite3.OperationalError` would
  instead hit `_map_database_error`'s redacting generic branch.
- `CampaignRuntimeOrderingError(CampaignError)` — strictly negative
  elapsed (Decision 1), message carrying both timestamps and the delta.

A missing campaign row is NOT a failure mode of this function:
`freeze_and_mint` resolves the row before `usage_fn` runs and already
raises `CampaignNotFoundError` (`flow/verification.py:1035-1041`).

`CampaignUsageUnavailableError` is **retired** — deleted from
`mcp/__main__.py` along with `_usage_fn` and the `__all__` entry. No
residual case remains that could honestly raise it; keeping an
unraisable error class would be this repo's signature
comment-overclaims-protection defect in class form.

## Decision 5 — `candidate_count`: a repository COUNT method, `+1` applied in `usage.py`

New `CandidateRepository.count_candidates_for_campaign(campaign_id:
int) -> int` in `rtb/storage/campaigns.py`:

```sql
SELECT COUNT(*) FROM candidates WHERE campaign_id = ?
```

bound to `campaign.id` — the INTEGER row id, never the public text
`campaign_id` (the column stores the row id; `Candidate.campaign_id:
int`, `campaigns.py:172`). A repository method rather than inline SQL
because this codebase's stated boundary is "SQL still lives only in the
storage layer" (`minting.py` docstring), and the closest existing
method, `list_candidates_for_campaign` (`:852`), materializes full rows
— wasteful for a count and not the same contract. SELECT-only,
additive, mirroring that method's own docstring pattern.

The `+ 1` for the pending candidate is applied in
`compute_campaign_usage`, NOT in the repository: the repository reports
the true persisted count (reusable fact); "count the candidate this
mint is about to insert" is the usage computation's claim, made so the
app check `count + 1 > N` agrees with the trigger
`candidates_respect_max_candidates`'s pre-insert `count >= N`
(`schema.py:1782-1789`) at every value — at exactly N the typed
`CampaignLimitExceededError` + committed rejection fires, never the
trigger's opaque mid-transaction `RAISE(ABORT)`.

Other derivations (unchanged from the proposal): `parameter_count =
len(design.parameters)`; `optimization_passes = 0` (per-candidate
semantic; the optimization gate owns later values);
`elapsed_runtime_seconds = now_utc − created_at_utc`. `generation` and
`complexity_score` are echoed from `inputs`, keeping
`CampaignUsageMismatchError` (`minting.py:298`) reachable for
non-echoing implementations.

## Decision 6 — Transaction discipline: verified, not assumed

`rtb/storage/db.py:94` opens every connection with
`isolation_level=None` — true autocommit; its docstring (`db.py:65-87`)
pins that the `sqlite3` module never issues an implicit `BEGIN` in this
mode. A bare `conn.execute("SELECT COUNT(*) ...")` therefore leaves
`conn.in_transaction` `False`, so the computation cannot trip
`enforce_campaign_limits`'s fail-loud guard (`limits.py:234-243`) or
`mint_generated_candidate`'s (`minting.py:266`). Pinned by a test that
asserts `conn.in_transaction is False` immediately after
`compute_campaign_usage` returns. Production wiring binds the SAME
connection as `VerificationWorkspace.conn`, so the count sees exactly
the database state the mint will run against.

## Decision 7 — Timestamp parsing rule

Mirror `orchestrator/driver.py:291-299` (`_parse_datetime` +
`_elapsed_seconds`, the codebase's existing runtime-elapsed precedent):
normalize a trailing `Z` to `+00:00`, `datetime.fromisoformat`, subtract,
`.total_seconds()`. One addition the driver never needed: a NAIVE parse
result is interpreted as UTC (`replace(tzinfo=UTC)`) — the columns are
contractually UTC by name, this codebase's repositories accepted naive
values at write time, and refusing them on read-back would be a genuine
over-strict regression (a refusal firing on healthy stored rows); it
also prevents the naive/aware `TypeError` on subtraction. Any
`ValueError` from parsing raises `CampaignUsageComputationError` naming
the field.

## What breaks, deliberately — and in which direction

In `backend/tests/test_mcp_launcher.py`:

- `TestUsageFn::test_usage_fn_always_raises_campaign_usage_unavailable_error`
  (`:505`) and `::test_campaign_usage_unavailable_error_is_a_campaign_error`
  (`:511`) — DELETED with the class. Replaced by derivation tests
  against a seeded DB and `issubclass(..., CampaignError)` assertions
  for the two NEW error types.
- `test_bootstrap_wires_usage_fn_through_to_freeze_and_mint` (`:979`)
  — KEPT, assertion flipped: `mint_result["status"]` is `"minted"` (or
  a typed `CampaignLimitExceededError` envelope in a limit-seeded
  variant), never `"error": "CampaignUsageUnavailableError"`. It still
  pins the bootstrap wiring end-to-end.
- `_verification_context` (`:1130-1151`) rewires
  `usage_fn=make_usage_fn(conn)`; the envelope assertion at
  `:1278-1281` flips like the bootstrap test.

Direction guard for apply: do NOT "fix" these by reintroducing a
raising stub, and do NOT relax them to accept any error name. The
anti-fabrication property the deleted tests carried moves to (a) the
mismatch-guard test with a non-echoing fake and (b) per-field
derivation tests against seeded rows.

Additionally every `usage_fn` fake gains the third parameter and must
echo `inputs.generation`/`inputs.complexity_score` — mechanical sweep
of the ~40 `usage_fn=` sites (6 distinct definitions) listed under
Decision 2.

## File Changes

| File | Action | Description |
|------|--------|-------------|
| `backend/src/rtb/campaign/usage.py` | Create | `compute_campaign_usage` + `make_usage_fn` factory |
| `backend/src/rtb/campaign/limits.py` | Modify | Add `CampaignUsageInputs` (frozen, slots) + `__all__` |
| `backend/src/rtb/campaign/errors.py` | Modify | Add the two error classes + docstring entries + `__all__` |
| `backend/src/rtb/storage/campaigns.py` | Modify | Add `CandidateRepository.count_candidates_for_campaign` |
| `backend/src/rtb/flow/verification.py` | Modify | Widen `usage_fn` type (`:822`); call site builds `CampaignUsageInputs` (`:1042`) |
| `backend/src/rtb/mcp/verification.py` | Modify | Two hunks, zero behavioural change: widened `VerificationContext.usage_fn` annotation + `CampaignUsageInputs` import |
| `backend/src/rtb/mcp/__main__.py` | Modify | Delete `_usage_fn` + `CampaignUsageUnavailableError`; wire `make_usage_fn(conn)` |
| `backend/tests/` | Modify/New | Fake sweep; launcher pins replaced per above; new derivation/boundary/ordering/transaction tests |

## Testing Strategy

| Layer | What | Approach |
|-------|------|----------|
| Unit | Each derived field | Seeded in-memory DB; two campaigns to prove counts key on `campaign.id`, never the text id |
| Unit | Boundary agreement at exactly N | Seed N-1 rows, mint the Nth: typed `CampaignLimitExceededError` + committed `CAMPAIGN_REJECTED`; trigger never fires |
| Unit | Negative elapsed | `created_at_utc` in the future → `CampaignRuntimeOrderingError`; `elapsed == 0` passes through |
| Unit | Unparseable timestamps, DB failure wrap | `CampaignUsageComputationError`, `__cause__` preserved |
| Unit | No open transaction | `conn.in_transaction is False` after the call |
| Integration | Echo + mismatch guard | Real `usage_fn` echoes; a non-echoing fake still raises `CampaignUsageMismatchError` |
| Integration | Launcher end-to-end | Reworked `test_bootstrap_wires_usage_fn_through_to_freeze_and_mint` |

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file
classification, or process-integration boundary. The change is
read-only SQL plus arithmetic behind an existing in-process seam.

## Safety Invariant

No new `Capability`, no `MODE_CAPABILITIES` change, no trade symbol.
The computation is a read-only `SELECT COUNT(*)`; the only mutation on
any path remains `enforce_campaign_limits`'s own audited rejection. The
structural no-trade source scan covers `usage.py` automatically
(`rglob` over `backend/src/rtb`).

## Migration / Rollout

No schema migration — verified: `candidates` (count), `campaigns.
created_at_utc`, and `candidates.parameter_count` all already exist;
nothing new is persisted. Code-only revert restores the
`mcp-server-launcher` refusal state exactly.

## Known Limitations

- Elapsed runtime uses the reader's clock against a stored timestamp;
  cross-host skew SMALLER than the ordering gap under/over-reports
  proportionally and is undetectable here. Disclosed, bounded; only
  the inverted-ordering case is detectable, and it now fails loudly.
- The echoed `generation`/`complexity_score` remain unverified caller
  declarations — the same declaration-vs-reality residual class as the
  stated-reading residual (obs #3352). Out of scope by proposal.
- `optimization_passes = 0` is the per-candidate mint-time semantic; a
  campaign-wide sum would be a different limit and is not this seam's
  to invent.

## Open Questions

None blocking. The spec phase must amend the `mcp-stdio-entrypoint`
delta inside the unarchived `mcp-server-launcher` change (this branch
stacks on it), superseding "The Campaign-Usage Seam Refuses Rather Than
Fabricates" — and must adopt Decision 1 (raise). The proposal agrees:
its Decision 3 is titled "negative elapsed runtime RAISES; it is never
clamped" and records that only its FIRST DRAFT chose clamp. (A review
lens caught this line still saying "the proposal's Decision 3 (clamp)"
after the Decision 1 heading above had already been corrected — the same
stale attribution surviving in a second spot of the same file.)
