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
The Job Object MUST be associated with an IO completion port while empty and
before assignment or resume. `NEW_PROCESS` notifications MUST retain
observation-only handles after verifying both PID identity and Job membership;
those handles MUST NOT be used to signal a process. Final evidence MUST use Job
accounting `ActiveProcesses == 0` as the authoritative empty-tree condition,
drain ready completion messages at that boundary, and record a missing
`ACTIVE_PROCESS_ZERO` notification as an observation gap. It MUST combine exit
codes from every observed member with `TotalProcesses` accounting. Normal
execution MUST remain unbounded; only waiting after termination is requested
may use a bounded timeout. When termination was invoked, PID reuse, a missing
handle or notification, a completion-key mismatch, or an accounting mismatch
MUST make termination attribution fail closed. When termination was not
invoked, natural completion MAY remain natural despite an observation gap.

After `TerminateJobObject`, the supervisor MUST classify the tree as exactly
one of: `NOT_INVOKED_NATURAL`, `INVOKED_AFFECTED`, `INVOKED_NO_EFFECT`, or
`INDETERMINATE`. A token observed on any tree member proves affected only when
observation coverage is complete; incomplete coverage after invocation is
indeterminate. Full coverage with no token proves no effect. Affected and
indeterminate MUST persist `lost`; natural and proven no-effect MUST preserve
the root outcome.
Success returned by `TerminateJobObject` and the root exit code alone MUST NOT
be treated as proof. This rule does not remove the separate `lost` outcomes for
pre-ownership shutdown or restart reconciliation after kill-on-close.

#### Scenario: API exits with an active tree
- GIVEN owned and unrelated processes run
- WHEN API ownership closes
- THEN only the owned tree terminates

#### Scenario: Foreign process is discovered
- GIVEN discovery reports foreign work
- WHEN reconciliation runs
- THEN it is neither signalled nor waited on

#### Scenario: Shutdown races natural completion
- GIVEN shutdown requests termination after the root exits while a descendant may remain
- WHEN completion messages, retained handles, and accounting prove no member received the owner token
- THEN the natural outcome and output persist instead of `lost`

#### Scenario: Only a descendant is terminated
- GIVEN the root exits naturally and an observed descendant remains active
- WHEN Job termination gives that descendant the owner token
- THEN the job becomes `lost` even though the root exit code is successful

#### Scenario: Tree evidence has a gap
- GIVEN Job termination was invoked
- WHEN notifications, verified handles, or final accounting do not provide full coverage
- THEN the job becomes `lost` with an indeterminate diagnostic

### Requirement: Ownership Does Not Broaden Authority

The owner MUST launch only sanctioned roots. Five roots, no orders, OOS confirmation, and terminal guards MUST remain.

#### Scenario: Structural invariants are scanned
- GIVEN the change
- WHEN guards run
- THEN those invariants remain enforced
