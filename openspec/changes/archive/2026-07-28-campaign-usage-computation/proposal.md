# Proposal: Campaign Usage Computation

## Intent

`VerificationContext.usage_fn: Callable[[Campaign, StrategyDesign],
CampaignUsage]` has NO production implementation anywhere in
`backend/src/`. `CampaignUsage` is constructed ZERO times under
`backend/src/`; only tests build it, from hardcoded 1s. It feeds
`enforce_campaign_limits` — the campaign safety ceiling — on
`freeze_and_mint`, the ONLY live production path into that check
(`run_candidate_pipeline` has no production call site).
`docs/ROADMAP.md` names this a BLOCKER in those words: "get it wrong
toward zero and the campaign limits silently never bite."

Today `rtb/mcp/__main__.py`'s `_usage_fn` raises
`CampaignUsageUnavailableError` — an honest refusal placed there
deliberately (change `mcp-server-launcher`, Decision 1) rather than a
fabricated stub. This change replaces that refusal with a real
implementation. The stakes cut BOTH ways, and the comparison polarity
says exactly how (`campaign/limits.py:185-197`): five fields use strict
`>` (equal to the limit PASSES) while `elapsed_runtime_seconds` alone
uses `>=` (equal VIOLATES), so under-counting is the permissive
direction on every field — and `enforce_campaign_limits` is destructive
on violation (`limits.py:245-281`): it commits `CAMPAIGN_REJECTED`,
which the trigger `campaigns_no_reopen_after_rejected` makes terminal.
An over-counting `usage_fn` permanently kills live research campaigns;
an under-counting one silently vacates the ceiling. The derivations
below are therefore chosen to be EXACT, not "conservative".

## Proposal question round — resolved assumptions

Executed non-interactively; the change request pre-resolved most
product questions. Locked assumptions, with the decisions made here
that most need user review marked (*):

1. (*) The seam is WIDENED to receive the two caller-declared values
   plus the clock; `freeze_and_mint` does NOT overwrite them itself
   (Decision 1, with the rejected alternative recorded).
2. `candidate_count` includes the pending candidate (`COUNT(*) + 1`) so
   the app check and the DB trigger agree at the boundary (Decision 2).
3. Negative elapsed runtime RAISES a typed error; it is never clamped
   (Decision 3 — reversed from this proposal's first draft, see there).
4. No `complexity_score` formula is invented; it stays a caller
   declaration, echoed.
5. Breaking `test_mcp_launcher.py`'s refusal-envelope pins is intended,
   not collateral.

## Decisions

### Decision 1 — widen the seam: two fields declared, four derived

Two of the six fields are structurally NOT derivable from the database:

- `complexity_score` — `limits.py:36-40` states the scoring FORMULA is
  deferred and "nothing in `rtb.campaign` computes it". Inventing one
  here would be exactly the fabrication this whole seam exists to avoid.
- `generation` — nothing in the codebase computes or increments it; it
  is supplied as an argument at every call site.

Both are already caller declarations at the MCP tool boundary
(`mcp/verification.py:333-343` — the `freeze_and_mint` inputSchema
REQUIRES `generation` and `complexity_score`), and `flow/minting.py:
298-304` raises `CampaignUsageMismatchError` unless `usage.generation
== generation` and `usage.complexity_score == complexity_score`. But
`usage_fn` currently receives neither, so NO DB-derived implementation
can satisfy that guard. This is the central design problem.

Resolution: widen `usage_fn` to also receive `generation`,
`complexity_score`, and the clock (`now_utc`). The implementation
ECHOES the two declared values and DERIVES the other four. This makes
provenance explicit in the type — four computed, two declared — and it
KEEPS `minting.py`'s `CampaignUsageMismatchError` guard meaningful: the
guard still fires if an implementation ignores its inputs.

Rejected alternative: have `freeze_and_mint` overwrite the two fields
itself via `dataclasses.replace`. Precedent exists — 
`optimization_gate.py:365-366` and `orchestrator/driver.py:1247-1256`
both override a usage field they own — and it would make divergence
structurally impossible, which this repo generally prefers over a
runtime guard. But it would render an existing, reviewed guard
permanently unreachable, and deleting audited safety code is a bigger
change than widening a signature. Revisit if a later change removes or
rewrites the mismatch guard on its own merits; at that point the
override becomes the cheaper AND stronger shape.

### Decision 2 — the four derived fields, each with its authority

- **`candidate_count` = `COUNT(*) FROM candidates WHERE campaign_id =
  ?` + 1 for the pending candidate.** The `+ 1` is load-bearing: the DB
  trigger `candidates_respect_max_candidates` (`storage/schema.py:
  1783-1789`) uses `>=` on the PRE-insert count while
  `first_violated_limit` uses `>`. Reporting the pre-insert count makes
  the two layers disagree by exactly one: at exactly N the app check
  passes and the trigger then aborts with an opaque `RAISE(ABORT)` from
  inside the mint transaction, instead of the typed
  `CampaignLimitExceededError` + committed campaign rejection the spec
  promises. Counting the pending candidate makes `count + 1 > N`
  coincide with the trigger's `count >= N` — the layers agree at every
  value.
- **`parameter_count` = `len(design.parameters)`** — exactly what
  `flow/minting.py:337` persists into the row. No DB read needed.
- **`optimization_passes` = `0`.** A freshly minted candidate has
  `optimization_passes` DEFAULT 0 (`schema.py:587`), and
  `campaign/optimization_gate.py:328-334` documents that IT owns that
  number ("the gate's own computed NEW pass count, never a
  caller-supplied value"). Campaign-wide summing would contradict that
  ownership; the semantic is per-candidate.
- **`elapsed_runtime_seconds` = `now_utc − campaign.created_at_utc`**,
  per the archived design `phase-4-campaign-state-machine/design.md:15`
  and `:146` ("every service entry checks runtime (`now_utc -
  created_at_utc`)"). `Campaign.created_at_utc` exists; there is NO
  duration column anywhere in the schema.

### Decision 3 — negative elapsed runtime RAISES; it is never clamped

This proposal originally decided the opposite (clamp to 0 and log).
That was **reversed before design**, and the reversal is the decision of
record; `design.md` carries the full argument. Recorded here rather than
silently rewritten, so the artifacts agree and the reasoning that lost
stays visible.

If `now_utc` reads before `campaign.created_at_utc`, the difference is
negative. The clamp argument was that this repo's "over-strict is a
regression" lesson makes a refusal on clock jitter an outage rather than
caution.

Why it does not hold here. That lesson asks which property actually
means danger, and whether the refusal can fire on HEALTHY inputs. It
cannot: both operands derive from the same UTC clock, and the campaign
row necessarily exists before `freeze_and_mint` can read it, so
`created_at_utc` is strictly in the past by construction. A negative is
not jitter — it is an ordering violation, meaning a corrupted timestamp
or a stepped clock.

And the cost of being wrong is asymmetric. The runtime comparison is
`elapsed_runtime_seconds >= max_campaign_runtime_seconds`, so
UNDER-reporting is the permissive direction and clamping a negative to
`0` is the MAXIMAL under-report: it asserts the campaign has consumed
zero runtime budget. A `created_at_utc` wrong toward the future would
therefore disable the runtime ceiling entirely, and silently — which is
exactly the failure `docs/ROADMAP.md` names when it calls this work a
blocker ("get it wrong toward zero and the campaign limits silently
never bite").

Raising is not an outage either: it is a typed error riding the existing
structured MCP envelope, so the operator sees an actionable diagnosis
instead of an inert ceiling. No tolerance window is introduced — the
ordering argument makes one unnecessary, and an unjustified magic
constant is a defect class this repo has already been bitten by.

## Scope

### In Scope

- A real usage computation (proposed home: `rtb/campaign/usage.py`,
  beside `limits.py`; exact home decided in design) implementing
  Decisions 1-3.
- Widening the `usage_fn` callable type — touches
  `flow/verification.py`, `mcp/verification.py`, `mcp/__main__.py`, and
  every test fake that supplies a `usage_fn`. Broad but mechanical.
- Replacing the launcher's `_usage_fn` refusal with the real
  implementation. This BREAKS the tests pinning the
  `CampaignUsageUnavailableError` envelope
  (`backend/tests/test_mcp_launcher.py`) — intended, not collateral.
- Typed failure modes: unparseable `created_at_utc`/`now_utc` and a
  missing campaign row MUST raise an error subclassing `CampaignError`
  so it rides `mcp/verification.py:258`'s existing `except
  (CampaignError, StorageError)` into the structured envelope. A bare
  `ValueError` lands there too but with a confusing name; a `KeyError`
  would be MISLABELLED "missing required argument" by
  `_missing_argument_result`.
- The computation is READ-ONLY and leaves no transaction open —
  `enforce_campaign_limits` raises a bare `RuntimeError` if
  `conn.in_transaction` is already true at entry (`limits.py:234-243`).
- The computation stays cheap (one `COUNT`, no clock beyond `now_utc`):
  `usage_fn` runs LATE, after a full diagnostic backtest has already
  executed (`flow/verification.py:1042`); a failure here wastes an
  expensive run, so errors must be typed and actionable.

### Out of Scope

- **No scoring formula for `complexity_score`.** That stays deferred;
  this change must not invent one.
- **No new `Capability`, no `MODE_CAPABILITIES` change, no schema
  migration.** Everything needed already exists as columns; the safety
  invariant is untouched.
- **Not wiring `run_candidate_pipeline`**, which has no production call
  site.

## Capabilities

### New Capabilities

- `campaign-usage-computation`: how each `CampaignUsage` field is
  obtained — four derived (with the exact sources above), two echoed
  caller declarations, the negative-runtime refusal, the typed failure
  modes, and the
  no-open-transaction guarantee.

### Modified Capabilities

- `mcp-stdio-entrypoint`: the requirement "The Campaign-Usage Seam
  Refuses Rather Than Fabricates" is superseded — the seam now supplies
  the real computation. NOTE: this spec currently lives as a delta in
  the unarchived `mcp-server-launcher` change (this branch stacks on
  it); the spec phase must coordinate with that delta, not with
  `openspec/specs/` (which does not yet contain it).

No registry spec under `openspec/specs/` mentions `usage_fn`;
`rtb-flow-minting`'s mismatch-guard behavior is unchanged.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/campaign/usage.py` (proposed) | New | The computation + its typed errors |
| `backend/src/rtb/flow/verification.py` | Modified | Widened `usage_fn` type; call site passes declared values + clock |
| `backend/src/rtb/mcp/verification.py` | Modified | Threads `generation`/`complexity_score` into the seam |
| `backend/src/rtb/mcp/__main__.py` | Modified | Refusal replaced by real `usage_fn`; `CampaignUsageUnavailableError` retired or repurposed (design decides) |
| `backend/tests/` | Modified/New | Refusal-envelope pins replaced; new tests for derivations, boundary agreement, the negative-runtime refusal, typed failures |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Over-counting permanently rejects a live campaign (terminal state) | Low | Exact derivations with cited authorities; boundary-agreement test at exactly N candidates |
| Under-counting silently vacates a limit | Low | Echo-not-recompute keeps the mismatch guard live; per-field derivation tests against seeded DBs |
| Widened signature misses a test fake, leaving a stale 2-arg fake | Med | Type-checked callable change fails loudly at construction; sweep all `usage_fn=` sites |
| A stepped clock makes a legitimate mint refuse | Low | The refusal is typed and names both timestamps, so the operator sees the ordering violation rather than an inert ceiling; the alternative (clamping) would disable the runtime ceiling silently, which is strictly worse |

## Rollback Plan

Code-only revert: no migration, no schema change, no capability change.
Reverting restores the launcher's typed refusal exactly (the
`mcp-server-launcher` state), which is itself a safe, honest baseline —
`freeze_and_mint` goes back to refusing rather than minting unchecked.
No database state depends on this change.

## Dependencies

- Stacks on unarchived change `mcp-server-launcher` (branch
  `campaign-usage-computation` is off `mcp-server-launcher` @
  `87353137`); its `mcp-stdio-entrypoint` delta spec is the artifact
  this change's Modified Capability amends.
- Existing seams only: `enforce_campaign_limits`, `CampaignUsage`,
  `freeze_and_mint`'s mismatch guard, the `candidates` table and its
  `candidates_respect_max_candidates` trigger.

## Success Criteria

- [ ] A research-mode `freeze_and_mint` with a live campaign computes
      real usage: no `CampaignUsageUnavailableError`, and the mint
      succeeds or is rejected via typed `CampaignLimitExceededError`.
- [ ] At exactly `max_candidates`, the app check — not the trigger —
      fires: typed error + committed `CAMPAIGN_REJECTED`, never an
      opaque `RAISE(ABORT)` from inside the mint transaction.
- [ ] `usage.generation`/`usage.complexity_score` echo the declared
      inputs; the `CampaignUsageMismatchError` guard remains reachable
      and is pinned by a test that supplies a non-echoing fake.
- [ ] Negative `now_utc − created_at_utc` RAISES and is never clamped;
      unparseable timestamps and DB read failures raise
      `CampaignError` subclasses that surface in the structured MCP
      error envelope.
- [ ] `conn.in_transaction` is False when `enforce_campaign_limits`
      runs; pinned by test.
- [ ] Structural no-trade source scan and all suites green; no
      `Capability`/`MODE_CAPABILITIES`/schema diff.
