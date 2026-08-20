# Professional Approval Orchestration Specification

## Purpose

Compose staged-fidelity evidence through one approval authority.

## Requirements

### Requirement: One Provider-Free Production Path

Profile-bound campaigns MUST use the standard driver and freeze authority. Owned generation MUST persist attempt seed, code authority, terminal status, and successful selection before minting. MCP remains the external author; the application MUST NOT require an LLM/provider/key or second driver.

#### Scenario: External authoring enters production
- GIVEN MCP mints a profile-bound candidate from owned artifacts
- WHEN it is driven
- THEN the standard driver and approval authority own its evidence

### Requirement: Sole Professional Execution Owner

One launcher MUST emit immutable spawn-time identity and, after exit, seal its owned journal/report evidence. Observer, receipt, and commit MUST rehash the composite. Reconstructed, foreign, premature, or substituted facts MUST be refused without killing foreign processes; legacy wrappers MUST preserve this lifecycle.

#### Scenario: Composite is substituted
- GIVEN a seal or spawn identity differs
- WHEN evidence commits
- THEN refusal occurs and no second spawn is inferred

### Requirement: Staged Search Has One Immutable Authority

Before dispatch, the system MUST freeze screening grid/order/window, scoring, versioned plateau/stability and normalized-diversity policy, fixed `K`/ties, exact Model 4 reevaluation, and Model 4-only WFO. Model 1 M1-OHLC screening MUST complete before promotion and MUST never select the professional winner or satisfy a decisive gate.

#### Scenario: Policy or evidence changes
- GIVEN any staged dispatch exists
- WHEN a policy, point, or root differs on resume
- THEN it is `INCONCLUSIVE` without replanning

#### Scenario: Fixed parameter is declared
- GIVEN a non-optimizable strategy input
- WHEN its design and grid bindings are validated
- THEN its canonical bounds equal its default and it is carried unchanged but excluded from every optimization axis

#### Scenario: Equal-bounds axis claims optimization
- GIVEN a parameter has equal minimum and maximum but `optimizable=true`
- WHEN the design is validated
- THEN it is refused before mint or grid dispatch

### Requirement: Decisive Evidence Is Complete and Attested

Before dispatch, each reservation MUST bind candidate, authority, profiles, parameters, window, nonce, stage, and search-cost charge. Evidence MUST add independently observed runtime, dependencies, scoped tick identity, owned artifacts, and report. Exact committed replay MUST cause zero spawn; incomplete, echoed, foreign, or receipt-reused evidence MUST be `INCONCLUSIVE`.

#### Scenario: Evidence is incomplete
- GIVEN any required binding or observation is missing
- WHEN assembly runs
- THEN no decisive PASS or promotion is produced

### Requirement: Preconditions Are Forward-Only

Authority and causality MUST PASS before OOS reservation or look. Model 4 WFO MUST train on the frozen shortlist, select, freeze, then validate its next window.

#### Scenario: Causality is unresolved
- GIVEN causality is not PASS
- WHEN OOS is reached
- THEN no reservation, launch, or look occurs

### Requirement: One Write-Once Professional Summary

After completion, one summary MUST bind staged-plan, screening, shortlist, decisive reevaluation, WFO selection, separately reported validations, profile, causality, OOS, search cost, blockers, and reproducibility. Freeze MUST rehash every root and remains authoritative.

#### Scenario: A root is omitted
- GIVEN any required root is absent or contradictory
- WHEN summary or freeze verifies
- THEN approval is `INCONCLUSIVE`

### Requirement: Resume Is Crash-Safe and Idempotent

Canonical rehash MUST reuse committed per-point evidence with zero spawn. Claimed-uncommitted work MUST NOT redispatch without authenticated recovery. OOS, attempts, artifacts, and summary MUST NOT duplicate or change owner.

#### Scenario: Crash after claim
- GIVEN an attempt is claimed but uncommitted
- WHEN resume runs
- THEN it refuses redispatch pending explicit recovery

### Requirement: Proof Preserves the Research Safety Boundary

Proof MUST separate software-path validation from strategy-edge evaluation. A controlled, explicitly non-edge harness MUST carry one MCP-minted candidate through all nine application transitions in one database and expose the same lineage through the read-only API and GET-only Playwright. A separate Research-01 harness MUST prove owned execution, evaluation-scoped pinning, independent observations, crash/replay, OOS isolation, and drift refusal. Its technically valid outcome MAY be `PASS`, `REJECT`, or `INCONCLUSIVE`; software completion MUST NOT depend on finding profitable edge. Drift MUST be `INCONCLUSIVE`.

#### Scenario: Controlled approval path completes
- GIVEN controlled attested boundary evidence labelled non-edge
- WHEN one MCP-minted candidate is driven and read through DB, API, and GET-only Playwright
- THEN all nine transitions and projections are proven without claiming real strategy performance

#### Scenario: Real terminal rejects honestly
- GIVEN ownership, profile pinning, independent observations, and no-order constraints verify on Research-01
- WHEN the frozen evaluation produces `REJECT` or `INCONCLUSIVE`
- THEN the technical proof records that verdict without tuning, replay, or requiring an approved package

#### Scenario: Pinned fixture drifts
- GIVEN fixture identity differs
- WHEN proof starts
- THEN it reports `INCONCLUSIVE`
