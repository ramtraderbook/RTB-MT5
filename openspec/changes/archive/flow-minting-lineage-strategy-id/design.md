# Design: Mint the Candidate's Own Business Key

## Technical Approach

One value changes: `mint_generated_candidate()`'s
`CandidateRepository.create(..., lineage_strategy_id=...)` argument goes
from an unconditional `None` to `design.strategy_id`. No schema change,
no migration, no signature change, no new module. A narrow post-write
assertion and an explicit launcher classification ride along; both are
additive and neither moves an outcome between buckets.

## Architecture Decisions

| # | Decision | Choice | Rejected alternative | Rationale |
|---|---|---|---|---|
| D1 | Where the value is written | At INSERT, inside `mint_generated_candidate()`'s existing single `with transaction(conn):` block | Making the column mutable so the orchestrator fills it at identity-resolution time | The column is inside migration 002's `candidates_freeze_after_campaign_oos` trigger (`schema.py:813`), so a backfill `UPDATE` is refused once the campaign's `oos_results` row exists — verified empirically (`IntegrityError: campaign OOS closed: candidate logic is immutable`). Making it mutable would break a DOCUMENTED immutability guarantee and need a migration against a table already hardened across four of them (002, 007, 021, 022). INSERT is not the convenient moment; it is the only one |
| D2 | Where the value comes from | `design.strategy_id` | Introducing a new `strategy_id` parameter on the writer, or deriving it at the gate | Invents nothing: `rtb/orchestrator/__main__.py:_design_strategy_id()` already reads `design_json["strategy_id"]` to resolve the `strategies` row the approval gate is later handed (design decision D4, chosen precisely so the identity "could not desync from the row"). One source, read at step 1 instead of only at step 9. A new parameter would create a second channel that CAN desync — the exact thing D4 exists to prevent |
| D3 | The gate's NULL check | Left exactly as it is | Letting `freeze_approved_package()` accept a NULL lineage | That deletes a real provenance control to hide the symptom. The guard is what made the defect visible, and it is also the business-key half of the identity pin (its versioned half comes from `_validate_approval_evidence()`'s backtest-linked branch, F1). A test now pins that a NULL lineage is STILL refused, so this rejection cannot be quietly reversed later |
| D4 | Post-write verification | Assert the persisted lineage equals what was written, inside the same transaction, raising `RuntimeError` | (a) no assertion; (b) reuse `StrategyDesignBindingError` | (a) rejected on this column's peculiar economics alone: it is write-once by trigger from the moment the OOS row lands, and a wrong or absent value is not detected until nine states later, after the campaign's one out-of-sample look has been spent, with no recovery. A future migration or repository change that silently dropped the column on INSERT would reproduce exactly this defect and surface at exactly the same unrecoverable point. Inside the transaction it costs one comparison over a row already re-read, and a mismatch rolls the whole mint back. (b) rejected as docstring drift — every `MintingError` subclass documents a CALLER-INPUT refusal with no mutation; this is a storage-layer regression, and it belongs in the same fail-loud bucket as this function's own `conn.in_transaction` guards |
| D5 | Approval-gate outcome class | `IncompleteApprovalEvidenceError` stays `FAILED`, exit `1`, but is NAMED in the `failure` string | Reclassifying it as `REJECTED_BY_GATE`, exit `3` | `freeze_approved_package()` has NO pass/fail criterion — its own module docstring calls it "EVIDENCE-COMPLETENESS-gated, not criterion-gated": it either finds all four evidence rows present and passing and freezes, or it raises. So no "the candidate did not earn approval" outcome exists at that gate. Exit `3` is documented as a NORMAL non-error result ("the research factory did its job"); filing an integrity fault there hides it behind the one outcome an operator is told not to investigate. What was wrong was never the exit code, only that the machine-readable document said just `repr(exc)` |
| D6 | Scope of the D5 enumeration | Exactly ONE type: `IncompleteApprovalEvidenceError` | Also listing `CandidateOwnershipError` (the first draft did) | Judgment Day round 1, raised independently by BOTH judges. A Python `except` matches by exception TYPE across the whole call tree, never by which function raised it, so a type may be enumerated here only when type-matching and origin-matching coincide. `IncompleteApprovalEvidenceError` is raised in `approval_gate.py` and nowhere else, so it qualifies. `CandidateOwnershipError` is raised on the same `candidate.campaign_id != campaign.id` predicate by the optimization, walk-forward, sensitivity and Monte Carlo gates and by `machine.py`/`service.py` — all reachable from inside `run_candidate_pipeline()` — so naming it would report an ownership fault raised at another gate as an "approval-evidence integrity fault". Both judges rated it WARNING rather than severe because `_resolve_campaign()` derives the campaign from `candidate.campaign_id` and that column is never updated, making it unreachable today; it was removed anyway, because an unreachability argument stops holding the moment an independent campaign selector is added. Removal is a strict narrowing — the type keeps the broad-handler treatment it had before this change |

## What D4 deliberately does NOT claim

The post-write assertion checks ONE thing: that the value passed to
`create()` is the value SQLite stored. It does not and cannot verify
that `design.strategy_id` is the RIGHT identity — no `strategies` row
need exist at mint time at all (the orchestrator registers it later,
from this same `design_json`), so there is nothing to check it against.
It is not a provenance check, and its comment says so. Stating this
matters because "a comment that overclaims what a guard protects" is
this repository's own recorded signature defect class.

## The woken guard

Migration 014's `oos_results_backtest_matches_candidate_lineage`
(`schema.py:1640`) is explicitly NULL-safe: it fires only when BOTH the
backtest's `strategy_id` and the candidate's `lineage_strategy_id` are
non-NULL. Since every production candidate carried NULL, it had never
fired on a flow-minted candidate. This change wakes it.

The equality it will now enforce holds by construction, traced end to
end:

    design_json["strategy_id"]
      ├─ minting.py            -> candidates.lineage_strategy_id   (this change)
      └─ __main__._design_strategy_id()
           -> resolve_strategy_identity() -> strategies.strategy_id
           -> driver: StrategyBinding(strategy_id=strategy.strategy_id)
           -> ingest.py: BacktestRepository.create(strategy_id=binding.strategy_id)
                                             -> backtests.strategy_id

One value, three readers. That is why waking the guard is not an
outage — and it is asserted directly rather than left as this diagram's
word (`test_the_ingested_backtest_carries_the_designs_strategy_id`),
because a diagram cannot fail.

## File Changes

- `backend/src/rtb/flow/minting.py` — the value, the post-write
  assertion, docstring.
- `backend/src/rtb/orchestrator/__main__.py` —
  `_EVIDENCE_INTEGRITY_ERRORS`, one `except` clause ordered before the
  broad one, docstring corrections where it claimed exit `1` is always
  "unclassified".
- `backend/tests/test_flow_minting.py` — `TestLineageStrategyId`.
- `backend/tests/test_flow_mint_to_approval.py` — NEW: the seam, and
  the woken guard's two directions.
- `backend/tests/test_orchestrator_launcher.py` — the classification and
  the not-`REJECTED_BY_GATE` decision.

## Testing Strategy

A differential control run, not a green suite: the pre-fix value was
restored and the new tests were observed to FAIL, then the fix was
restored and they were observed to PASS. Each new test's discrimination
half is explicit — a NULL lineage is still refused at the gate; the
minted value tracks the design rather than any constant; the woken guard
still refuses a mismatch.

## Migration / Rollout

None. No schema change; `PRAGMA user_version` stays at 23. Purely
forward-looking: candidates already minted with a NULL lineage cannot be
repaired (that is the defect), and this change does not attempt to.

## Open Questions

None outstanding. One residual is disclosed rather than closed: a
candidate minted before this change remains permanently unapprovable,
and its campaign's out-of-sample look remains spent. Nothing in this
codebase can undo either.
