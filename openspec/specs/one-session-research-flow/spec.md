# One-Session Research Flow Specification

## Purpose

Enable a research operator to create and bind a profile-backed campaign, author and verify a candidate, submit and observe a durable drive, review the persisted pre-Model4 screening evidence, and record one human decision in one open MCP session without weakening existing safety, authorization, OOS, process-ownership, or compatibility contracts.

## Requirements

### Requirement: Walk-Forward Recommendation and Funnel Opt-In

Operators SHOULD consult `GET /walk-forward-policy` for new classic and true walk-forward pins; recommendations depend only on timeframe and in-sample geometry and explicit valid configurations remain accepted. `true_walk_forward.funnel_stage` is opt-in, defaults to false, and false is omitted from canonical JSON. Creation MUST refuse opt-in outside M15–H1 or geometry beyond in-sample. The opted-in Model4 stage follows winner revalidation and precedes OOS; failure rejects and inconclusive evidence stops technically without OOS spending. Unattended authorization requires `true_walk_forward_model4_dispatches` covering `n_windows * (shortlist size + 1)`; unavailable budget pauses with `true-walk-forward-budget-unavailable`.

#### Scenario: Opt-in cannot fit the campaign
- GIVEN an opted-in plan extending beyond in-sample
- WHEN campaign creation is requested
- THEN creation is refused

### Requirement: Research profile discovery and campaign creation

The system MUST expose research-only MCP profile discovery that returns only persisted profiles accepted by the existing READY/selectable authority for the requested symbol, period, and required evaluation windows. The system MUST NOT present a merely stored, superseded, provenance-deficient, schema-invalid, professionally incompatible, or historically `INCONCLUSIVE` profile as selectable.

Research MCP campaign creation MUST require an `execution_profile_id` accepted by that same authority and MUST preserve the existing campaign validation and write-once contracts for campaign declarations, robustness configuration, limits, profile provenance, screening choice, fidelity, and OOS ownership. The created public campaign identifier MUST satisfy the existing date-first identifier rule.

#### Scenario: Discover compatible selectable profiles

- GIVEN persisted profiles with selectable and non-selectable records for a requested professional context
- WHEN the operator requests compatible profiles through research MCP
- THEN every returned profile is READY/selectable for the exact symbol, period, and required evaluation windows
- AND no merely stored, superseded, invalid, provenance-deficient, incompatible, or historically `INCONCLUSIVE` profile is returned as selectable

#### Scenario: Create a profile-bound date-first campaign

- GIVEN a persisted profile accepted as READY/selectable for the campaign's exact professional context
- WHEN the operator submits a valid research MCP campaign creation request using that `execution_profile_id`
- THEN the system creates the campaign under the existing write-once campaign contract
- AND the public campaign identifier satisfies the existing date-first identifier rule

#### Scenario: Refuse an unselectable profile

- GIVEN an `execution_profile_id` that is absent or not accepted by the READY/selectable authority for the exact campaign context
- WHEN the operator submits research MCP campaign creation
- THEN the system refuses creation
- AND no campaign record is created

### Requirement: Explicit screening and fidelity coupling

Research MCP campaign creation MUST require `screening_opt_in` as an explicitly supplied boolean with no default. When `screening_opt_in=true`, the request MUST include canonical `funnel-v1` `execution_fidelity`, and the campaign MUST atomically pin both values. When `screening_opt_in=false`, the request MUST omit `execution_fidelity`; supplying fidelity in that branch MUST be refused. The system MUST NOT infer or force either screening choice.

#### Scenario: Missing screening choice is refused

- GIVEN an otherwise valid research MCP campaign request
- WHEN `screening_opt_in` is omitted
- THEN the system refuses the request
- AND no screening value is defaulted or persisted

#### Scenario: Opted-in campaign pins canonical fidelity

- GIVEN an otherwise valid research MCP campaign request
- WHEN the operator explicitly supplies `screening_opt_in=true` and canonical `funnel-v1` `execution_fidelity`
- THEN the system creates the campaign
- AND screening and fidelity are atomically persisted as creation-time write-once values

#### Scenario: Opted-in campaign without canonical fidelity is refused

- GIVEN an otherwise valid research MCP campaign request with `screening_opt_in=true`
- WHEN `execution_fidelity` is absent or is not canonical `funnel-v1`
- THEN the system refuses creation
- AND no campaign record is created

#### Scenario: Opted-out campaign forbids fidelity

- GIVEN an otherwise valid research MCP campaign request
- WHEN the operator explicitly supplies `screening_opt_in=false` together with any `execution_fidelity`
- THEN the system refuses creation
- AND no campaign record is created

#### Scenario: Explicit opt-out without fidelity succeeds

- GIVEN an otherwise valid profile-bound research MCP campaign request
- WHEN the operator explicitly supplies `screening_opt_in=false` and omits `execution_fidelity`
- THEN the system creates an opted-out campaign
- AND no execution fidelity is pinned

### Requirement: Past-only campaign windows

Research MCP campaign creation MUST accept only campaign windows satisfying the existing past-only OOS rules and MUST refuse a future OOS or incubation interval. OOS declarations MUST remain write-once and unavailable to authoring and pre-OOS screening.

#### Scenario: Past-only OOS is accepted

- GIVEN valid training and OOS windows wholly in the permitted past
- WHEN the operator creates a research MCP campaign
- THEN the system validates and persists those windows as write-once campaign inputs

#### Scenario: Future OOS is refused

- GIVEN a campaign request whose OOS or incubation interval is future-dated
- WHEN the operator submits research MCP campaign creation
- THEN the system refuses creation
- AND no future OOS information becomes available to authoring or screening

### Requirement: Atomic same-session campaign binding

The system MUST provide an explicitly authorized research-only MCP bind/rebind action that can make a created or existing campaign active in the same open server session. The resulting binding MUST derive the campaign-owned symbol, period, `from_date`, and `to_date`, where `to_date = min(train_end, oos_start - 1 day)`, and MUST preserve the validated minimum-trade context. An empty or OOS-overlapping evidence window MUST be refused.

A successful rebind MUST atomically publish one complete campaign-coupled session authority containing all campaign, date, context, adapter, verification, and report-identity values. The persisted binding MUST become authoritative before the live authority changes. A validation, construction, or persistence failure MUST leave both the prior persisted binding and prior live session authority unchanged and usable.

#### Scenario: Rebind uses campaign-derived clamped values

- GIVEN an authorized research session and a valid campaign whose `train_end == oos_start`
- WHEN the operator binds that campaign
- THEN the active symbol and period equal the campaign-owned values
- AND the evidence start equals the campaign training start
- AND the evidence end equals `oos_start - 1 day`
- AND the evidence end equals `min(train_end, oos_start - 1 day)`
- AND the complete validated minimum-trade context is preserved
- AND the same open MCP session remains usable

#### Scenario: Invalid evidence window is refused

- GIVEN a campaign whose derived evidence window is empty or overlaps OOS
- WHEN the operator attempts to bind it
- THEN the system refuses the bind
- AND the prior live and persisted binding remain authoritative

#### Scenario: Failed rebind rolls back completely

- GIVEN a usable live session and persisted binding for campaign A
- WHEN rebinding campaign B fails during validation, authority construction, or persistence
- THEN every live campaign-coupled value remains from campaign A
- AND the persisted binding remains for campaign A
- AND campaign A remains usable without restarting the session

### Requirement: Current-bound design and verification authority

Every design-keyed request, authoring, compile, static, smoke, diagnostic, semantic, and mint operation MUST dereference the current bound session authority. After a successful rebind, no stale campaign, symbol, period, evidence date, adapter dependency, or report identity from the prior binding MAY be used. A design belonging to a prior or different campaign MUST be refused rather than evaluated under the new binding.

#### Scenario: Rebound smoke and diagnostic use the new window

- GIVEN campaign A was bound and campaign B has then been successfully rebound in the same session with a different evidence window
- WHEN the operator performs actual smoke and diagnostic verification for a campaign-B design
- THEN both executions use campaign B's derived symbol, period, and clamped evidence window
- AND their persisted verification and report identities identify campaign B's window
- AND no campaign-A date or adapter value is observed

#### Scenario: Stale design is refused after rebind

- GIVEN a design belongs to campaign A
- AND the open session has successfully rebound to campaign B
- WHEN a design-keyed verification or mint operation is requested for the campaign-A design
- THEN the system refuses the operation as stale or campaign-incompatible
- AND it does not execute verification or mint under campaign B

### Requirement: Campaign-spanning prior-attempt memory

The `check_prior_attempts` operation MUST remain a campaign-spanning advisory lookup by structural fingerprint across all campaigns. It MUST NOT dereference or filter by the current campaign binding, and a successful rebind MUST NOT narrow its prior-attempt or family-memory results to the newly bound campaign. When a prior-source registry is configured, it MUST additionally report cross-source matching counts and unverified sources without changing the current database's existing results. Each other source MUST be queried from a hash-verified temporary database and WAL snapshot, never by opening the original with SQLite. The unattended `prior_family_policy` MUST independently govern measured matches (`stop` by default or `allow`); `prior_family_unverified_policy` MUST independently govern unverified sources (`stop` when absent or null, or `allow`). External measured counts MUST sum per source even when public identifiers overlap. Runner `server.prior_sources` and `server.operational_db`, or compact `prepare.paths` equivalents, are optional and confined to `local_root`. Lookup holds the dispatch lock while snapshots are copied and queried; many sources can delay other dispatches.

#### Scenario: Rebind preserves cross-campaign fingerprint results

- GIVEN campaign A contains a prior design with the same structural fingerprint as a proposed design
- AND the open session has successfully rebound to campaign B
- WHEN the operator calls `check_prior_attempts` for the proposed design
- THEN the result includes the matching campaign-A attempt and applicable cross-campaign family memory
- AND the current campaign-B binding does not filter or replace that campaign-spanning result

### Requirement: Backend authorization before Model4 and OOS

The backend/orchestrator MUST enforce decisive authorization before Model4 shortlist revalidation or final OOS. For an opted-in campaign, only a persisted candidate-scoped `continue` screening decision MAY authorize that boundary; a missing or `reject` decision MUST refuse progression. For an opted-out campaign, the existing explicit operator authorization MUST be present at that boundary. Model1 evidence alone MUST NOT authorize Model4 or OOS.

#### Scenario: Opted-in candidate without continue is refused

- GIVEN an opted-in candidate has no persisted screening decision or has a persisted `reject`
- WHEN progression reaches the pre-Model4 boundary
- THEN the backend/orchestrator refuses Model4 shortlist revalidation and final OOS

#### Scenario: Unauthorized opted-out candidate is refused

- GIVEN an opted-out candidate lacks the existing explicit operator authorization
- WHEN progression reaches the pre-Model4 boundary
- THEN the backend/orchestrator refuses Model4 shortlist revalidation and final OOS

#### Scenario: Authorized opted-out candidate remains drivable

- GIVEN an opted-out candidate has the existing explicit operator authorization and satisfies all other admission rules
- WHEN a separately admitted drive reaches the pre-Model4 boundary
- THEN opt-out status alone does not prevent Model4 or OOS progression

### Requirement: Normative MCP authorization descriptions

The research MCP `create_campaign` tool description MUST tell the agent that the screening choice is write-once and recovery from an incorrect choice requires creating a new campaign, that the robustness axes are forever pinned at creation, and that OOS windows are past-only. The research MCP `drive` tool description MUST state that `oos_spend_confirmed` is the HUMAN operator's explicit authorization for the single OOS look and MUST never be inferred. The research MCP `decision` tool description MUST state that `actor` names the HUMAN operator and MUST never be invented, inferred, or substituted.

#### Scenario: Campaign creation description exposes immutable boundaries

- GIVEN an agent inspects the research MCP `create_campaign` tool description
- WHEN the description is returned
- THEN it states that screening is write-once and recovery requires a new campaign
- AND it states that robustness axes are forever pinned at creation
- AND it states that OOS windows are past-only

#### Scenario: Drive description requires explicit human OOS authorization

- GIVEN an agent inspects the research MCP `drive` tool description
- WHEN the description is returned
- THEN it identifies `oos_spend_confirmed` as the HUMAN operator's explicit authorization for the single OOS look
- AND it states that this authorization MUST never be inferred

#### Scenario: Decision description requires the named human actor

- GIVEN an agent inspects the research MCP `decision` tool description
- WHEN the description is returned
- THEN it states that `actor` names the HUMAN operator
- AND it states that the actor MUST never be invented, inferred, or substituted

### Requirement: Durable drive admission and supervision

Research MCP readiness and drive submission MUST use the existing durable `OperatorJob` admission, closed orchestrator launch contract, ownership, and supervision authorities. Before creating or launching a job, the system MUST validate profile pins, professional evidence, real-tick admission, campaign/candidate/terminal exclusivity, applicable screening or explicit authorization, and OOS confirmation. If a foreign or already-attached MT5 process would block the drive, the system MUST refuse before job creation and launch and MUST NOT kill or signal the terminal. MCP MUST NOT directly launch an orchestrator, MT5 terminal, tester, or other subprocess.

#### Scenario: Admitted drive creates one durable job

- GIVEN a candidate satisfies every existing drive admission rule and no attached MT5 process blocks it
- WHEN the operator submits a drive through research MCP
- THEN exactly one durable OperatorJob is admitted and supervised through the existing launch authority
- AND MCP performs no direct subprocess launch

#### Scenario: Attached MT5 is refused before persistence

- GIVEN a foreign or already-attached MT5 process would block the candidate drive
- WHEN the operator submits the drive through research MCP
- THEN the system refuses before creating or launching an OperatorJob
- AND the existing terminal process is neither killed nor signaled

### Requirement: Exhaustive pre-OOS confirmation

Drive admission MUST require the existing explicit OOS confirmation for every candidate state classified as pre-OOS by the authoritative candidate-state type. Contract tests MUST derive the complete state enumeration and pre-OOS classification from that authoritative type rather than maintain a copied state list.

#### Scenario: Every pre-OOS state requires confirmation

- GIVEN each candidate state derived exhaustively from the authoritative candidate-state type and classified by the production pre-OOS rule
- WHEN drive admission is attempted without explicit OOS confirmation
- THEN every pre-OOS state is refused before job creation
- AND the test fails if a newly added authoritative state is not classified

#### Scenario: Confirmed pre-OOS state proceeds to remaining checks

- GIVEN any authoritative pre-OOS candidate state with explicit OOS confirmation
- WHEN drive admission is attempted
- THEN OOS confirmation does not itself block admission
- AND all other admission and authorization checks still apply

### Requirement: Opted-in drive pauses before decisive work

For the opted-in acceptance path, the first admitted drive MUST persist complete Model1 full in-sample, selected-point, M1 sensitivity, classic walk-forward, and Monte Carlo evidence and then persist a screening pause before any Model4 shortlist revalidation or final OOS. Before a human decision, persisted evidence MUST show no decisive-revalidation attempt row, final-OOS dispatch row, final-OOS result row, or calibration row for the candidate. A later authorized replay SHOULD reuse committed pre-Model4 evidence rather than measure it again.

#### Scenario: Drive reaches the persisted screening pause

- GIVEN an opted-in candidate with canonical fidelity and a valid admitted drive
- WHEN pre-Model4 screening completes
- THEN all required Model1 and robustness evidence is persisted
- AND the candidate is persistently paused before Model4 and OOS
- AND no decisive-revalidation, final-OOS dispatch, final-OOS result, or calibration row exists for that candidate

### Requirement: Mutation-free MCP progress

Research MCP progress MUST be a SELECT-only projection of persisted job progress. It MUST include the report index URL when the persisted/default report-link contract makes it applicable. Progress observation MUST NOT invoke or reproduce reconcile-on-read behavior, append diagnostics, mark jobs lost or failed, repair state, dispatch work, or mutate any database, file, process, or in-memory workflow state.

#### Scenario: Progress returns persisted state and report index

- GIVEN a durable job has persisted progress and an applicable report index
- WHEN the operator observes it through research MCP progress
- THEN the response reflects only persisted projection data
- AND it includes the applicable report index URL
- AND database rows, files, processes, and in-memory workflow state remain unchanged

#### Scenario: Missing runtime owner is not reconciled on read

- GIVEN persisted job state whose runtime owner appears absent
- WHEN research MCP progress is read
- THEN the persisted state is returned truthfully
- AND no lost/error evidence, diagnostic, repair, reconciliation, or dispatch is performed

### Requirement: Persisted screening review and exact report links

Research MCP screening review MUST project only persisted screening status, M1 summary, selected point, sensitivity, classic walk-forward, Monte Carlo, calibration warnings, continuation cost, and available report evidence. It MUST return each available report's exact durable `file://` URL and exact HTTP URL rooted at the established report-base default, plus the exact report index URL where applicable. It MUST truthfully identify absent, malformed, legacy, or unavailable evidence and MUST NOT synthesize a report, path, metric, or passing gate. Review MUST NOT connect to MT5, rerun measurement, reconcile, repair, mutate state, or dispatch work.

#### Scenario: Review returns exact persisted evidence and links

- GIVEN an opted-in candidate paused before Model4 with persisted screening evidence and reports
- WHEN the operator requests screening review through research MCP
- THEN the response equals the persisted screening evidence projection
- AND every available report includes its exact durable `file://` and established-base HTTP links
- AND the applicable exact report index URL is included
- AND no job or pipeline work is dispatched

#### Scenario: Review reports unavailable evidence truthfully

- GIVEN persisted evidence is absent, malformed, legacy, or unavailable
- WHEN the operator requests screening review
- THEN the response identifies that condition without inventing evidence, links, metrics, or a successful gate
- AND no measurement, repair, mutation, or dispatch occurs

### Requirement: One immutable actor-bound screening decision

Research MCP screening decision MUST accept only `continue` or `reject` for an opted-in candidate and MUST require a non-empty explicit human actor. The first valid candidate-scoped decision MUST be persisted through the existing transactional, campaign-owned, write-once authority. After a decision row is committed, every sequential later decision tool call for that candidate MUST be refused, including a call with identical actor and decision values, and the original row MUST remain unchanged. If transaction-level identical-concurrent idempotency already exists, it MAY converge simultaneous racers on the same committed result, but this race convergence MUST NOT permit any later tool call to succeed. A conflicting concurrent decision, actor substitution, or decision amendment MUST be refused. Recording either decision MUST dispatch no work and MUST perform no Model4 or OOS action.

A persisted `reject` MUST permanently prevent Model4/OOS for that candidate and MUST create no calibration row. A persisted `continue` MUST only authorize a later, separately admitted durable drive.

#### Scenario: Empty or inferred actor is refused

- GIVEN an opted-in candidate awaiting a decision
- WHEN a decision omits the actor, supplies an empty actor, or relies on an inferred/default actor
- THEN the system refuses the decision
- AND no decision row is persisted

#### Scenario: First explicit decision is recorded without dispatch

- GIVEN an opted-in candidate awaiting a decision and a non-empty explicit human actor
- WHEN the actor records `continue` or `reject`
- THEN exactly one candidate-scoped immutable decision is persisted
- AND no OperatorJob, Model4 attempt, or OOS work is created or dispatched by that action

#### Scenario: Every sequential second decision call is refused

- GIVEN a candidate already has a committed decision row
- WHEN any sequential later decision tool call is made for that candidate, whether identical or conflicting
- THEN the system refuses the later call
- AND the original row remains unchanged

#### Scenario: Identical concurrent racers may only converge

- GIVEN no decision row is committed when two identical decision calls race concurrently
- WHEN the existing transactional authority provides identical-concurrent idempotency
- THEN the race MAY converge on one committed decision row
- AND that convergence does not allow a sequential later tool call to succeed

#### Scenario: Continue requires a later drive

- GIVEN `continue` has been persisted
- WHEN no later drive has been separately admitted
- THEN no Model4 or OOS work begins

#### Scenario: Reject permanently blocks decisive work

- GIVEN `reject` has been persisted
- WHEN any later drive attempts to progress the candidate
- THEN Model4 and OOS remain refused
- AND no calibration row is created

### Requirement: One-session acceptance path

One open research MCP session MUST support the ordered acceptance path of READY/selectable profile discovery; explicit opted-in profile-bound campaign creation with canonical fidelity and past-only windows; atomic in-process binding; request, prior-attempt, authoring, compile, static, actual smoke, diagnostic, semantic, and mint operations; readiness; durable drive submission; SELECT-only progress to the persisted pre-Model4 pause; persisted screening review with complete links; and one immutable human decision. The promised uninterrupted path ends after decision recording and MUST NOT imply automatic Model4, OOS, or approval progression.

#### Scenario: Complete opted-in flow without restart

- GIVEN one open research MCP session and valid professional inputs
- WHEN the operator performs the acceptance path in order
- THEN each step uses the same server session
- AND every campaign-bound authoring, verification, and mint step uses the current campaign binding
- AND `check_prior_attempts` preserves its campaign-spanning fingerprint lookup
- AND the candidate reaches the persisted pre-Model4 pause with complete pre-decision evidence
- AND screening review returns persisted evidence and complete available links
- AND exactly one explicit actor-bound decision is recorded without dispatch
- AND no server restart is required before that decision

### Requirement: Closed registration, exhaustive dispatch, and safety preservation

All new tools MUST be research-only and registered through the existing closed permission factory and `RtbMcpServer`. Production-path contract tests MUST dispatch through a real `RtbMcpServer` and assert exact set equality between dispatched results and `server.tool_names`, deriving the exhaustive tool enumeration from the server rather than maintaining a hand-copied list. This equality MUST include every newly registered tool and every existing declaration-only tool and MUST NOT bypass MCP by calling `rtb.flow.*` directly.

`Mode.AUDIT_READONLY` MUST retain its existing toolset and behavior, MUST ignore research binding as before, and MUST neither see nor execute these research mutations. The structural no-trade invariant MUST remain unchanged: no trade/order-mutation method, capability, tool, or construction path MAY be added.

#### Scenario: Real server dispatch is exhaustive

- GIVEN a production-composed research `RtbMcpServer`
- WHEN the production-path contract dispatches every name derived from `server.tool_names`
- THEN the exact equality `set(results) == server.tool_names` holds
- AND new and declaration-only tools are included
- AND no direct `rtb.flow.*` bypass supplies the result

#### Scenario: Audit mode remains unchanged

- GIVEN a terminal configured as `Mode.AUDIT_READONLY`
- WHEN its MCP toolset is composed and research binding exists
- THEN its existing read-only tool names and behavior are unchanged
- AND it ignores the research binding
- AND none of the new research mutation tools is visible or executable

#### Scenario: No-trade structure is preserved

- GIVEN the completed change
- WHEN the structural capability and source-scan contracts are evaluated
- THEN no trade or order-mutation method, capability, tool, or construction path exists

### Requirement: Existing interfaces and test isolation remain unchanged

Existing HTTP routes, authentication, campaign and drive request contracts, `screening_opt_in=false` HTTP default, progress/detail reconciliation behavior, report-base and loopback defaults, ports, and CLI review/decision behavior MUST remain unchanged. The new MCP progress path MUST NOT generalize HTTP detail reconciliation, and durable jobs MUST NOT add a report-base override.

Automated contract tests for this change MUST use isolated fakes, temporary stores, or controlled fixtures and MUST NOT open or migrate the runtime database, connect to or control a runtime MT5 terminal, or launch runtime orchestrator, tester, API, MCP, or other production processes. Exhaustive state and tool cases MUST be derived from their authoritative production types or server declarations rather than hand-maintained enumerations.

#### Scenario: Existing HTTP behavior is preserved

- GIVEN an existing HTTP or CLI consumer
- WHEN the change is present
- THEN all pre-existing routes, authentication rules, defaults, request contracts, and documented detail reconciliation behavior remain unchanged
- AND HTTP campaign creation still defaults `screening_opt_in` to `false`
- AND no report-base override is added to the durable drive contract

#### Scenario: Tests avoid runtime resources

- GIVEN the automated test suite for this capability
- WHEN its contract and integration tests execute
- THEN no runtime database is opened or migrated
- AND no runtime MT5, orchestrator, tester, API, MCP, or other production process is connected to, controlled, or launched
- AND exhaustive state and tool coverage is derived from authoritative definitions
