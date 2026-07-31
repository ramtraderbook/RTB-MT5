# orchestrator-cli-entrypoint (delta)

## ADDED Requirements

### Requirement: Approval-Evidence Integrity Faults Are Named, Not Emitted as a Bare repr()

`rtb.campaign.errors.IncompleteApprovalEvidenceError` MUST be named
explicitly in the launcher's stdout `failure` string, identifying the
exception type and its message as an approval-evidence integrity fault,
rather than reaching stdout as the bare `repr(exc)` the broad
unclassified-failure handler emits.

It MUST remain in the `FAILED` outcome class at exit `1`, and MUST NOT be
reclassified as `REJECTED_BY_GATE` (exit `3`).

The reason is a property of the gate, not a style preference.
`rtb.campaign.approval_gate.freeze_approved_package()` computes NO
pass/fail criterion of its own — it is evidence-completeness-gated: it
either finds all four upstream evidence rows present and passing and
freezes, or it raises. There is therefore no "the candidate did not earn
approval" outcome available at that gate at all, and every failure there
is an evidence-integrity fault. Exit `3` is specified as a NORMAL,
non-error outcome meaning the research factory did its job; routing an
integrity fault to it would hide a real problem behind the one outcome
class an operator is told not to investigate.

The enumeration MUST hold exactly this ONE exception type. A Python
`except` clause matches by exception TYPE across the whole call tree,
never by which function raised it, so a type may be named here only when
type-matching and origin-matching coincide for it.
`IncompleteApprovalEvidenceError` is raised in
`rtb.campaign.approval_gate` and nowhere else, so it qualifies.
`rtb.campaign.errors.CandidateOwnershipError` MUST NOT be named here: it
is raised on the same `candidate.campaign_id != campaign.id` predicate by
the optimization, walk-forward, sensitivity and Monte Carlo gates and by
`rtb.campaign.machine`/`rtb.campaign.service`, all reachable from inside
`run_candidate_pipeline()`, so naming it would misattribute an ownership
fault raised at another gate to the approval gate. That it is currently
unreachable through this launcher — `_resolve_campaign()` derives the
campaign from `candidate.campaign_id`, and that column is never updated —
is NOT sufficient grounds to name it: an unreachability argument stops
being true the moment an independent campaign selector is added.

This requirement changes the `failure` TEXT of one fault inside the
`FAILED` bucket. It moves no outcome between classes and weakens no
guard.

#### Scenario: an incomplete-evidence fault names itself

- GIVEN `run_candidate_pipeline()` propagates an `IncompleteApprovalEvidenceError`
- WHEN the launcher exits
- THEN stdout carries exactly one JSON document with `"kind": "FAILED"`
- AND `failure` identifies it as an approval-evidence integrity fault, naming `IncompleteApprovalEvidenceError` and its message
- AND the process exit code is `1`

#### Scenario: a candidate-ownership fault is not given the approval gate's label

- GIVEN `run_candidate_pipeline()` propagates a `CandidateOwnershipError`
- WHEN the launcher exits
- THEN `failure` names `CandidateOwnershipError` through the unclassified-failure handler
- AND `failure` does NOT describe it as an approval-evidence integrity fault
- AND the outcome class is `FAILED` and the process exit code is `1`

#### Scenario: an evidence-integrity fault is never reported as a normal gate rejection

- GIVEN an `IncompleteApprovalEvidenceError` or a `CandidateOwnershipError` propagates
- WHEN the launcher exits
- THEN the outcome class is NOT `REJECTED_BY_GATE`
- AND the process exit code is `1`, never `3`
