# Proposal: Mint the Candidate's Own Business Key So It Can Ever Be Approved

## Intent

`APPROVED_FOR_DEMO` — the terminal state of the System-A research
factory and the entire handoff point to System B — is structurally
unreachable for every candidate the RTB-Flow production front has ever
minted.

`mint_generated_candidate()` (`backend/src/rtb/flow/minting.py`), the
ONLY sanctioned production candidate writer, passes
`lineage_strategy_id=None` unconditionally, with no justifying comment.
`freeze_approved_package()` (`backend/src/rtb/campaign/approval_gate.py`)
refuses a NULL `lineage_strategy_id` with
`IncompleteApprovalEvidenceError` — twice: once on the caller-supplied
snapshot, then again on a fresh re-read inside its own transaction.

The column is not ancestry. `storage/schema.py`'s own comment on it
reads `-- joins strategies.strategy_id once registered`: it is the
candidate's OWN business key.

## Why this is not recoverable, which is what makes it critical

The column sits inside migration 002's
`candidates_freeze_after_campaign_oos` trigger, so it can never be
backfilled once the campaign's `oos_results` row exists. Verified
empirically: an `UPDATE` on a `MONTE_CARLO_PASSED` candidate is refused
with `IntegrityError: campaign OOS closed: candidate logic is
immutable`. **INSERT is the only moment this column can ever be
written.**

And the failure surfaces at the very last gate. Observed live:
candidate `cand-run5-gold-trend` drove `IDEA -> GENERATED -> COMPILED ->
SMOKE_TEST_PASSED -> BACKTESTED -> OPTIMIZED -> OUT_OF_SAMPLE_PASSED ->
WALK_FORWARD_PASSED -> SENSITIVITY_PASSED -> MONTE_CARLO_PASSED` — every
robustness gate PASSED — and then died at the approval gate.

Reaching that gate necessarily spends the campaign's write-once,
one-per-campaign out-of-sample look. So every attempt irreversibly burns
a campaign's only OOS evaluation on a candidate that can never be
approved, with no recovery inside that campaign.

## Change

`mint_generated_candidate()` writes `lineage_strategy_id =
design.strategy_id`.

This invents no new source of truth. `rtb/orchestrator/__main__.py`'s
`_design_strategy_id()` ALREADY derives the strategy identity from the
same `design_json["strategy_id"]` (design decision D4, chosen precisely
so the identity "could not desync from the row"), and that identity is
what resolves the `strategies` row later handed to the approval gate. So
the value the gate demands at step 9 is already determined, from the
same source, at step 1. Writing it at INSERT preserves the documented
immutability guarantee and finally makes the column satisfy its own
schema comment.

Two alternatives were rejected — see `design.md`.

## The seam that let this through

Both suites were green throughout. `test_flow_minting.py` never drove a
minted candidate as far as the approval gate; `test_approval_gate.py`
never used the production writer — it builds candidates with
`CandidateRepository.create(lineage_strategy_id=...)` directly, always
supplying the value the real writer did not. (The test-only
`campaign/pipeline.py:generate_candidate()` has the same shape.) Neither
file could have caught this alone. `test_flow_mint_to_approval.py` is
new and spans them.

## A dormant safety control this wakes up

Migration 014's `oos_results_backtest_matches_candidate_lineage`
provenance trigger is NULL-safe by construction: it fires only when BOTH
the backtest's `strategy_id` and the candidate's `lineage_strategy_id`
are non-NULL. With every production candidate carrying NULL, it had
never once fired on a flow-minted candidate. This change wakes it.

That is desirable, but it is a behaviour change on a safety control, so
BOTH directions are proven on the production path rather than assumed:

- **Healthy path still passes.** Traced and then asserted:
  `ingest_report()` persists `strategy_id=binding.strategy_id`;
  `driver.run_candidate_pipeline()` builds `StrategyBinding(strategy_id=
  strategy.strategy_id, ...)`; that `strategy` is resolved from
  `_design_strategy_id(design)` = `design_json["strategy_id"]`. That is
  the same value the writer now persists as the lineage, so the guard's
  two sides are equal by construction, not by luck. A test drives it end
  to end through the real `ingest_report()` and the real
  `record_oos_result()`.
- **Mismatch is still refused**, so waking it is shown to be meaningful
  rather than inert — plus a test stating what "dormant" meant, by
  showing the identical foreign backtest ACCEPTED against a NULL-lineage
  candidate.

## Outcome classification

Today an approval-gate failure reaches stdout as `kind: FAILED`, exit
`1`, with `failure` set to a bare `repr(exc)` from the launcher's broad
`except Exception` — its "genuine unclassified failure" bucket.

It stays a genuine failure. `freeze_approved_package()` has NO pass/fail
criterion of its own — it either freezes or raises — so there is no
"candidate did not earn approval" outcome available at that gate at all;
every failure there is an evidence-integrity fault. Reclassifying it as
`REJECTED_BY_GATE` (exit `3`, documented as "the research factory did
its job; the candidate simply did not earn approval") would file a real
integrity problem under the one outcome an operator is told is normal.

What was wrong was never the exit code; it was that the document said
only `repr(exc)`. So `IncompleteApprovalEvidenceError` is now named
explicitly in the `failure` string. Same bucket, same exit `1`, no guard
weakened, no other outcome class moved.

The enumeration holds exactly that ONE type. `CandidateOwnershipError`
was listed alongside it in the first draft and was removed after
Judgment Day round 1, where both judges independently pointed out that a
Python `except` matches by exception TYPE across the whole call tree,
never by which function raised it — and that `CandidateOwnershipError`
is raised on the same predicate by the optimization, walk-forward,
sensitivity and Monte Carlo gates and by `machine.py`/`service.py`.
Naming it would have reported an ownership fault raised at another gate
as an "approval-evidence integrity fault". It is currently unreachable
through this launcher, but unreachability is not a licence to ship prose
the code does not support.

## Verification

- Full backend suite: 4107 passed on `main`, 4122 passed after (15 new
  tests). `ruff check` clean.
- **Control run**: with `lineage_strategy_id=None` restored, every new
  test in `TestLineageStrategyId`, `TestMintedCandidateReachesApproved
  ForDemo`, and `TestWokenProvenanceGuard`'s healthy half fails; with
  the fix, all pass. Both directions measured, not inferred.

## Deliberately out of scope

`campaign/pipeline.py:generate_candidate()` still defaults
`lineage_strategy_id=None`. It is test-only scaffolding, not a
production writer, and its callers pass the value explicitly where they
need it — changing it would edit fixtures without closing anything.
