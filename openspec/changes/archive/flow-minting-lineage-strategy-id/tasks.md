# Tasks: flow-minting-lineage-strategy-id

## 1. The fix

- [x] 1.1 `backend/src/rtb/flow/minting.py`: `mint_generated_candidate()`
  passes `lineage_strategy_id=design.strategy_id` to
  `CandidateRepository.create()` instead of the unconditional `None`.
- [x] 1.2 Comment the call site with WHY: the column is the candidate's
  OWN business key, the approval gate requires it non-NULL, migration
  002's `candidates_freeze_after_campaign_oos` makes INSERT the only
  moment it can ever be written, and `design.strategy_id` is the SAME
  field `__main__._design_strategy_id()` already reads back (design D4)
  — so this invents no second source of identity.
- [x] 1.3 Update `mint_generated_candidate()`'s docstring write-sequence
  paragraph, which described the block without mentioning the column.

## 2. The post-write assertion (DELIVERABLE 2's open question — decided: YES)

- [x] 2.1 Assert the persisted `lineage_strategy_id` equals what was
  written, over the row the block already re-reads, INSIDE the
  transaction so a mismatch rolls the whole mint back.
- [x] 2.2 `RuntimeError`, not a `MintingError` subclass: every
  `MintingError` documents a caller-input refusal with no mutation, and
  this is a storage-layer regression — same fail-loud bucket as this
  function's own `conn.in_transaction` guards. Reusing
  `StrategyDesignBindingError` would have been docstring drift.
- [x] 2.3 Scope the claim in the comment: it verifies persistence
  fidelity ONLY, never that `design.strategy_id` is the RIGHT identity —
  no `strategies` row need exist at mint time, so there is nothing to
  check it against. "A comment that overclaims what a guard protects" is
  this repo's own recorded signature defect class.

## 3. Outcome classification (DELIVERABLE 4)

- [x] 3.1 `_EVIDENCE_INTEGRITY_ERRORS` in
  `backend/src/rtb/orchestrator/__main__.py`: exactly
  `IncompleteApprovalEvidenceError`. Checked `rtb/campaign/errors.py`
  for siblings — `freeze_approved_package()`'s other raises
  (`CampaignClosedError`, `IllegalTransitionError`,
  `StaleCandidateStateError`, `CampaignLimitExceededError`,
  `ValueError`) are concurrency, state or caller-programming faults and
  are deliberately left unenumerated.
- [x] 3.1b Judgment Day round 1 correction (both judges, independently):
  `CandidateOwnershipError` was in this tuple and has been REMOVED. An
  `except` matches by TYPE across the whole call tree, not by raise
  site, and that type is raised on the same
  `candidate.campaign_id != campaign.id` predicate by the optimization,
  walk-forward, sensitivity and Monte Carlo gates and by
  `machine.py`/`service.py` — so naming it would misattribute an
  ownership fault raised elsewhere to the approval gate. Currently
  unreachable through this launcher, which is why the judges rated it
  WARNING rather than severe; removed anyway, because an unreachability
  argument stops holding the moment an independent campaign selector
  exists. Strict narrowing: the type keeps the broad-handler treatment
  it had before this change. Pinned by
  `test_candidate_ownership_is_not_labelled_an_approval_evidence_fault`.
- [x] 3.2 One `except` clause, ordered after `except _Refusal` and
  before the broad `except Exception`. Same `FAILED` bucket, same exit
  `1`; only the `failure` text changes.
- [x] 3.3 Record the DECISION in the module docstring: exit `1` is no
  longer synonymous with "unclassified", and these must NOT become
  `REJECTED_BY_GATE` — `freeze_approved_package()` has no pass/fail
  criterion, so there is no "did not earn approval" outcome at that
  gate, and exit `3` is documented as normal.
- [x] 3.4 Correct the "Refused vs. failed" docstring section, which said
  the call site needed "zero per-exception-type enumeration".

## 4. Tests

- [x] 4.1 `test_flow_minting.py::TestLineageStrategyId`: the minted
  candidate carries the design's `strategy_id`; the raw COLUMN carries
  it too (every later consumer reads the column, not the returned
  object); the value tracks the design rather than any constant (the
  discrimination half); it equals `design_json["strategy_id"]`, the
  field the orchestrator reads back; and the column is unrepairable once
  the campaign's OOS row exists.
- [x] 4.2 `test_flow_mint_to_approval.py` — NEW, the seam that let this
  through: mint through the production writer, then drive to a
  successful `freeze_approved_package()`. Plus the discrimination half:
  the same drive with a NULL lineage is STILL refused, so alternative
  D3 ("let the gate accept NULL") cannot be silently adopted later.
- [x] 4.3 The woken guard, both directions on the production path: the
  healthy drive still records its `oos_results` row through the real
  `ingest_report()` + `record_oos_result()`; a mismatched backtest is
  still refused with no mutation; the ingested `backtests.strategy_id`
  is asserted EQUAL to the minted lineage rather than assumed; and one
  test states what "dormant" meant by showing the identical foreign
  backtest ACCEPTED against a NULL-lineage candidate.
- [x] 4.4 `test_orchestrator_launcher.py`: both faults are named in
  `failure` with type and message, and both stay `FAILED`/exit `1` and
  never `REJECTED_BY_GATE`/exit `3`.
- [x] 4.5 CONTROL RUN, both directions: with `lineage_strategy_id=None`
  restored, the new lineage/seam/healthy-guard tests FAIL; with the fix,
  all pass. Measured, not inferred.
- [x] 4.6 Full suite + `ruff check`.

## 5. Follow-up (NOT this change)

- [ ] 5.1 **Candidates already minted with a NULL lineage stay
  permanently unapprovable**, and their campaigns' write-once
  out-of-sample looks stay spent. Nothing in this codebase can repair
  either — the column is frozen by trigger and the OOS row is
  write-once. Any recovery is an operational decision (start a new
  campaign), not a code change, and is recorded here so it is not
  mistaken for an oversight.
- [ ] 5.2 **`campaign/pipeline.py:generate_candidate()` still defaults
  `lineage_strategy_id=None`.** Left alone deliberately: it is test-only
  scaffolding rather than a production writer, and its callers pass the
  value explicitly where they need it. Worth revisiting only if it ever
  gains a production caller.
- [ ] 5.3 **`approval_gate.py`'s Judgment-Day comment (~line 113) lists
  `lineage_strategy_id` among the candidate fields the frozen manifest
  would otherwise trust from a stale caller object.** The manifest
  (`manifest.build_manifest()`) does not carry that field at all. The
  fresh re-read still matters for lineage — guard b.5 compares against
  it — so the guard is right and only the comment's field list is
  imprecise. Pre-existing, untouched here, noted so it is not
  rediscovered as new.
