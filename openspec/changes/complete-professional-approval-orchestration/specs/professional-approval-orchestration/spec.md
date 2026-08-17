# Professional Approval Orchestration Specification

## Purpose

Compose existing professional evidence through the single standard driver without weakening approval authority.

## Requirements

### Requirement: One Provider-Free Production Path

Profile-bound campaigns MUST use the standard research driver and existing freeze gate. Natural-language authoring MUST remain external through MCP from any compatible terminal/TUI LLM; the application MUST NOT require a model, provider, key, or second driver.

#### Scenario: External authoring reaches the standard path
- GIVEN an external MCP client mints a candidate for a profile-bound campaign
- WHEN the candidate is driven
- THEN the standard driver composes its evidence without an application LLM or alternate approval authority

### Requirement: Decisive Evidence Is Complete and Attested

Every decisive run MUST use a two-stage identity. Before dispatch, a canonical reservation MUST contain only facts then available plus a stable attempt nonce and MUST be durably charged as `DISPATCHED`. Reservation MUST transactionally resolve the numeric candidate row and require its domain candidate identity to match. After execution, typed evidence MUST bind to the reservation digest and attest the actual terminal, dataset, effective parameters, period, window, model, and report identity. Commit MUST verify both stages without requiring report or observed-window facts before dispatch, and a decisive receipt MUST be claimable by exactly one attempt globally. Every dispatched optimization or fold trial, including failures and unselectable results, MUST contribute to persisted trial history and total search cost before statistical evaluation.

#### Scenario: Missing or incomplete evidence
- GIVEN a decisive run lacks attestation or a dispatched trial is absent from history
- WHEN professional evidence is assembled
- THEN the result is `INCONCLUSIVE` and approval is blocked

#### Scenario: Post-run evidence does not belong to the reservation
- GIVEN observed window, effective parameters, report binding, or reservation digest differs from the charged reservation
- WHEN the attempt outcome is committed
- THEN the commit is refused before mutation and the attempt remains `DISPATCHED`

#### Scenario: Exact committed attempt is replayed
- GIVEN reservation, outcome, verdict, and decisive receipt are byte-for-byte identical to a committed attempt
- WHEN commit is retried after an uncertain response
- THEN the existing committed row is returned without another dispatch or mutation

#### Scenario: Receipt is claimed by another attempt
- GIVEN one decisive receipt is already committed to an attempt
- WHEN another attempt tries to commit the same receipt
- THEN the second claim is refused without mutation while exact replay by the owner remains idempotent

#### Scenario: Candidate identities disagree
- GIVEN the numeric candidate foreign key resolves to a different domain candidate identity than the reservation
- WHEN reservation is attempted
- THEN no attempt is charged and the mismatch is refused inside the transaction

### Requirement: Preconditions and Forward-Only Ordering

Causality MUST conclusively pass before OOS launches. True walk-forward MUST train, select, freeze, and evaluate the immediately following window without future influence. The single OOS look MUST occur only after every independent precondition passes.

#### Scenario: Causality is unresolved
- GIVEN causal evidence is failed, missing, or inconclusive
- WHEN the coordinator reaches OOS dispatch
- THEN no OOS process launches and no OOS look is spent

### Requirement: One Write-Once Professional Summary

After required evidence completes, the system MUST append exactly one lineage-bound summary containing profile conformance, causal verdict, search cost, OOS statistics, true walk-forward result, blockers, and reproducibility status. The existing fail-closed freeze gate MUST remain unchanged and authoritative.

#### Scenario: Complete passing lineage
- GIVEN every required item is attested, complete, and passing
- WHEN the summary is committed and the existing freeze gate runs
- THEN the candidate MAY reach `APPROVED_FOR_DEMO`

#### Scenario: Evidence is missing or contradictory
- GIVEN any required item is unavailable, mismatched, or contradictory
- WHEN approval is evaluated
- THEN the outcome is not approved and no substitute PASS is fabricated

### Requirement: Resume Is Crash-Safe and Idempotent

Stage identity and committed evidence MUST determine resume. Writers MUST be atomic and either verification-idempotent or append-once; OOS, trials, and the professional summary MUST NOT be duplicated or reordered after a crash.

#### Scenario: Crash after evidence commit
- GIVEN evidence committed but the process stopped before returning success
- WHEN the same attempt resumes
- THEN committed evidence is verified and reused without rerunning the decisive work

### Requirement: Proof Preserves the Research Safety Boundary

Automated proof MUST include deterministic integration coverage, a pinned real-MT5 run, an MCP stdio trace, and Playwright against the real API/database. Input drift MUST be `INCONCLUSIVE`. Structural scans MUST continue proving that research and audit-readonly surfaces construct no trade/order-mutation capability.

#### Scenario: Pinned fixture drifts
- GIVEN terminal, dataset, EA, or profile identity differs from the proof fixture
- WHEN real-MT5 proof starts
- THEN it reports `INCONCLUSIVE` rather than accepting altered evidence
