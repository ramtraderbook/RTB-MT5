# Professional Approval Orchestration Specification

## Purpose

Compose attested evidence.

## Requirements

### Requirement: One Provider-Free Production Path

Profile-bound campaigns MUST use driver/freeze. Owned generation MUST append each attempt's seed, code authority, terminal status, and successful selection before minting. MCP remains external author; the application MUST NOT require an LLM/provider/key or second driver.

#### Scenario: External authoring reaches the standard path
- GIVEN MCP mints a profile-bound candidate from owned artifacts
- WHEN driven
- THEN evidence uses driver and approval authority

### Requirement: Sole Professional Execution Owner

At spawn, one launcher MUST emit immutable `SpawnOriginIdentity` containing only Job, PID/OS creation, executable, terminal directory, lease, journal path/before-snapshot, and report path. After exit, its owner MUST seal `PostRunArtifactEvidence(origin_digest, journal_after, report_sha256)`. Observer, receipt, and commit MUST rehash their composite. Execution occurs once.

#### Scenario: Diagnostic executes once
- GIVEN authority and an unclaimed reservation
- WHEN diagnostics run
- THEN one spawn yields artifacts

#### Scenario: Evidence violates origin or time
- GIVEN reconstructed/foreign origin, premature post-run facts, or a substituted seal/artifact
- WHEN launch, observation, receipt, or commit validates the composite
- THEN refusal neither commits nor kills foreign processes

#### Scenario: Primitive is used through the legacy wrapper
- GIVEN a legacy wrapper caller
- WHEN it executes
- THEN lifecycle/evidence remain compatible

#### Scenario: A second lifecycle owner is attempted
- GIVEN another lifecycle claimant
- WHEN validated
- THEN refusal precedes spawn

### Requirement: Decisive Evidence Is Complete and Attested

Before dispatch, reservation MUST bind candidate, source/plan/code, profiles, nonce, parameters, window, and charge `DISPATCHED`. Evidence MUST add independent runtime/dependencies, tick equality, owned journal, frames, report, and log. Echoes MUST NOT attest themselves. Every trial enters search cost.

#### Scenario: Missing or incomplete evidence
- GIVEN incomplete attestation, observation, ownership, or trial history
- WHEN assembled
- THEN it is `INCONCLUSIVE`

#### Scenario: Post-run evidence does not belong to reservation
- GIVEN a differing observed binding
- WHEN committed
- THEN `DISPATCHED` is preserved

#### Scenario: Exact committed attempt is replayed
- GIVEN identical committed evidence
- WHEN resumed
- THEN reuse causes zero spawn/mutation

#### Scenario: Receipt is claimed by another attempt
- GIVEN a committed receipt
- WHEN another attempt claims it
- THEN refusal preserves ownership

#### Scenario: Candidate identities disagree
- GIVEN differing candidate identities
- WHEN reserved
- THEN the transaction charges nothing

### Requirement: Preconditions and Forward-Only Ordering

Authority and causality MUST PASS before OOS reservation, claim, launch, or look. True walk-forward MUST train, select, freeze, then evaluate its next window. Invalid prerequisites refuse before OOS.

#### Scenario: Causality is unresolved
- GIVEN non-PASS causality
- WHEN OOS is reached
- THEN no launch or look occurs

### Requirement: One Write-Once Professional Summary

After evidence completes, the system MUST append one lineage-bound summary covering profile, causality, search cost, OOS statistics, true walk-forward, blockers, and reproducibility. Freeze remains authoritative.

#### Scenario: Complete passing lineage
- GIVEN passing complete evidence
- WHEN summary and freeze run
- THEN the candidate MAY reach `APPROVED_FOR_DEMO`

#### Scenario: Evidence is missing or contradictory
- GIVEN unavailable or contradictory evidence
- WHEN evaluated
- THEN approval refuses substitute PASS

### Requirement: Resume Is Crash-Safe and Idempotent

Canonical rehash MUST determine resume. Committed replay spawns zero. Claimed-uncommitted work MUST NOT redispatch without recovery. Writers MUST append atomically/idempotently; OOS, trials, journals, and summary MUST NOT duplicate or change owner.

#### Scenario: Crash after evidence commit
- GIVEN evidence committed before response loss
- WHEN resumed
- THEN rehash enables reuse without rerun

#### Scenario: Crash after claim before commit
- GIVEN a claimed-uncommitted attempt
- WHEN resume occurs
- THEN redispatch is refused without explicit recovery

### Requirement: Proof Preserves the Research Safety Boundary

Proof MUST include generation goldens, integration, pinned real-MT5, MCP, Playwright, replay/crash, and no-trade scans. Drift MUST be `INCONCLUSIVE`.

#### Scenario: Pinned fixture drifts
- GIVEN differing pinned fixture identity
- WHEN proof starts
- THEN it reports `INCONCLUSIVE`
