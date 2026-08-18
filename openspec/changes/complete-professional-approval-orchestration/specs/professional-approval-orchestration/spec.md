# Professional Approval Orchestration Specification

## Purpose

Compose professional evidence through one driver without weakening approval.

## Requirements

### Requirement: One Provider-Free Production Path

Profile-bound campaigns MUST use the driver and freeze gate. Authoring MUST remain external through MCP; the application MUST NOT require an LLM/provider/key or second driver.

#### Scenario: External authoring reaches the standard path
- GIVEN MCP mints a profile-bound candidate
- WHEN driven
- THEN evidence uses the driver and approval authority

### Requirement: Sole Professional Execution Owner

Exactly one professional owner MUST reserve, claim, spawn, and commit diagnostics. Its tester primitive MUST execute once without ledger access. The attested-backtest wrapper MUST remain compatible by owning reserve/claim/commit around it. Report, log, START/END frames, and receipt MUST come atomically from that spawn.

#### Scenario: Diagnostic executes once
- GIVEN authority and unclaimed reservation
- WHEN diagnostics run
- THEN one spawn yields all correlated artifacts

#### Scenario: Primitive is used through the legacy wrapper
- GIVEN an existing wrapper caller
- WHEN it executes
- THEN lifecycle and evidence remain compatible

#### Scenario: A second lifecycle owner is attempted
- GIVEN another layer claims lifecycle ownership
- WHEN validated
- THEN refusal precedes spawn or mutation

### Requirement: Decisive Evidence Is Complete and Attested

Before dispatch, canonical reservation MUST contain available facts/nonce, transactionally match candidate identities, and be charged `DISPATCHED`. Evidence MUST bind it and attest terminal, dataset, inputs, runtime/session, parameters, period, window, model, frames, stream, report, and log. One attempt MAY claim a receipt. Every dispatched trial MUST enter history and search cost.

#### Scenario: Missing or incomplete evidence
- GIVEN attestation or trial history is incomplete
- WHEN assembled
- THEN it is `INCONCLUSIVE`

#### Scenario: Post-run evidence does not belong to reservation
- GIVEN an observed binding differs
- WHEN committed
- THEN refusal preserves `DISPATCHED`

#### Scenario: Exact committed attempt is replayed
- GIVEN committed evidence rehashes identically
- WHEN resumed
- THEN reuse performs zero spawn or mutation

#### Scenario: Receipt is claimed by another attempt
- GIVEN a receipt is committed
- WHEN another attempt claims it
- THEN refusal preserves owner replay

#### Scenario: Candidate identities disagree
- GIVEN candidate identities differ
- WHEN reserved
- THEN the transaction charges nothing

### Requirement: Preconditions and Forward-Only Ordering

Causality MUST PASS before OOS. True walk-forward MUST train, select, freeze, then evaluate the next window without future influence. OOS MUST wait for every precondition.

#### Scenario: Causality is unresolved
- GIVEN causality does not PASS
- WHEN OOS is reached
- THEN no process launches or look is spent

### Requirement: One Write-Once Professional Summary

After evidence completes, the system MUST append one lineage-bound summary of profile conformance, causality, search cost, OOS statistics, true walk-forward, blockers, and reproducibility. Freeze MUST remain authoritative.

#### Scenario: Complete passing lineage
- GIVEN all evidence passes
- WHEN summary and freeze run
- THEN the candidate MAY reach `APPROVED_FOR_DEMO`

#### Scenario: Evidence is missing or contradictory
- GIVEN evidence is unavailable or contradictory
- WHEN evaluated
- THEN approval is refused without substitute PASS

### Requirement: Resume Is Crash-Safe and Idempotent

Canonical rehash MUST determine resume. Committed replay MUST spawn zero processes. Claimed-uncommitted work MUST NOT redispatch without explicit recovery. Writers MUST be atomic, idempotent, or append-once; OOS, trials, and summary MUST NOT duplicate.

#### Scenario: Crash after evidence commit
- GIVEN evidence committed before response
- WHEN resumed
- THEN rehash enables reuse without rerun

#### Scenario: Crash after claim before commit
- GIVEN an attempt is claimed-uncommitted
- WHEN resume occurs
- THEN redispatch is refused without explicit recovery

### Requirement: Proof Preserves the Research Safety Boundary

Proof MUST include deterministic integration, pinned real-MT5, MCP stdio, and Playwright against real API/database. Drift MUST be `INCONCLUSIVE`. Structural scans MUST prove no trade/order-mutation capability exists.

#### Scenario: Pinned fixture drifts
- GIVEN pinned fixture identity differs
- WHEN proof starts
- THEN it reports `INCONCLUSIVE`
