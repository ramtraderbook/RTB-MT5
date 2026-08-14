# Operator Job Process Ownership Specification

## Purpose

Contain Windows operator processes without discovery.

## Requirements

### Requirement: Ownership Precedes Payload Execution

The system MUST contain suspended work in an OS-backed owner with tree termination on close before resuming. Setup MUST fail closed.

#### Scenario: Fast payload is contained
- GIVEN payload exits immediately
- WHEN launched
- THEN it is owned before execution and completion remains observable from its handle

#### Scenario: Containment setup fails
- GIVEN setup fails
- WHEN launch runs
- THEN it never executes and failure is recorded

### Requirement: Termination Is Ownership-Scoped

The system MUST wait or terminate only through owned handles. Owner close MUST terminate its tree. Owner and per-database API coordination names MUST use a machine-wide Windows namespace so separate interactive sessions cannot acquire parallel authority. The default token DACL MUST remain restrictive and access denial MUST fail closed. It MUST NOT signal discovered PIDs, image-name kill, or affect foreign work.
One worker MUST exclusively perform wait, termination, and close operations for an owner. Shutdown MUST request termination rather than concurrently operating on those handles. A completion already observed from the handles MUST retain its terminal outcome and evidence.

#### Scenario: API exits with an active tree
- GIVEN owned and unrelated processes run
- WHEN API ownership closes
- THEN only the owned tree terminates

#### Scenario: Foreign process is discovered
- GIVEN discovery reports foreign work
- WHEN reconciliation runs
- THEN it is neither signalled nor waited on

### Requirement: Ownership Does Not Broaden Authority

The owner MUST launch only sanctioned roots. Five roots, no orders, OOS confirmation, and terminal guards MUST remain.

#### Scenario: Structural invariants are scanned
- GIVEN the change
- WHEN guards run
- THEN those invariants remain enforced
