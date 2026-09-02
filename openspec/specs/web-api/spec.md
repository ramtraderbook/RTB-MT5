# web-api Specification

## Purpose

A local, loopback-only FastAPI backend (`rtb.api`) exposing campaign,
candidate, evidence, approved-package, report, binding, readiness, job, and
audit projections to one operator. Its mutation boundary contains exactly 11
sanctioned POST actions: `/audits/run`, `/campaigns`,
`/campaigns/{campaign_id}/bind`, `/candidates/{candidate_id}/drive`,
`/candidates/{candidate_id}/tick-divergences/{incident_id}/decision`,
`/candidates/{candidate_id}/screening/decision`,
`/candidates/{candidate_id}/staged-executions`,
`/approved-packages/{approved_package_id}/export`,
`/campaigns/{campaign_id}/research-requests`,
`/research-requests/{request_id}/advance`, and `/operator-jobs/{job_id}/recover`.
`/execution-profiles/compatibility` is one read-only compatibility POST. None
edits write-once research evidence or exposes a trade/order-mutation surface.

## Requirements

### Requirement: Loopback Binding and Scoped Operator-Decision Authentication

The server MUST bind to `127.0.0.1` only. Loopback projections remain
unauthenticated for the single-user local tool. The two audited operator-decision
POSTs — divergence and screening decisions — MUST require configured
bearer-principal authentication and fail closed when it is unavailable or invalid.

#### Scenario: Server binds to loopback only

- GIVEN the API server is started with its documented entrypoint
- WHEN its listening socket is inspected
- THEN it is bound to `127.0.0.1` and not to `0.0.0.0` or any other interface

#### Scenario: Loopback projections need no authentication

- GIVEN a request with no credentials, token, or session cookie
- WHEN it hits a loopback projection endpoint
- THEN it is processed without an authentication requirement

#### Scenario: Operator decisions fail closed without configured bearer principal

- GIVEN the operator decision actor/token is absent, or a bearer token is missing or invalid
- WHEN a divergence or screening decision POST is called
- THEN it is rejected and no decision is persisted

### Requirement: Read Endpoints Are Projection-Oriented With One Reconciliation Exception

Read endpoints MUST NOT mutate research evidence, pins, frozen rows, or baselines. `GET /operator-jobs/{job_id}` MAY reconcile owned-process evidence. Sanctioned POST actions SHALL be limited to campaign/binding, divergence and
screening decisions, staged execution, research requests, failed-job recovery,
confined bundle export, and audit execution, as enumerated by
`rtb.api.route_policy`. Costly actions MUST accept bounded idempotency and return
persisted target attribution.

(Previously: natural-language request actions and uniform idempotent attribution were absent.)

#### Scenario: Evidence reads remain mutation-free

- GIVEN persisted workflow data
- WHEN a list or detail route is called
- THEN stored research evidence is returned without mutation

#### Scenario: Operator-job read reconciles lifecycle evidence

- GIVEN an active job whose owned process is provably absent
- WHEN its projection is read
- THEN reconciliation MAY persist `lost` before returning without editing research evidence

#### Scenario: Mutation boundary

- GIVEN registered routes
- WHEN inspected
- THEN no arbitrary command, evidence edit, or order-mutation action exists

## ADDED Requirements

### Requirement: Audit-Execution Endpoint Validates Terminal Mode Before Connecting

The audit-execution endpoint MUST resolve the named terminal from the
registry and verify its mode is `audit_readonly` BEFORE attempting any MT5
connection. A `research` terminal or an unknown terminal id MUST be
rejected with a 4xx response and MUST NOT trigger a connection attempt.

#### Scenario: research terminal rejected before connecting

- GIVEN a request naming a terminal whose registry mode is `research`
- WHEN the audit-execution endpoint handles it
- THEN it responds 4xx and no `MT5Connection.connect()` call is made

#### Scenario: unknown terminal id rejected before connecting

- GIVEN a request naming a terminal id absent from the registry
- WHEN the audit-execution endpoint handles it
- THEN it responds 4xx and no connection attempt is made

#### Scenario: audit_readonly terminal proceeds to connect

- GIVEN a request naming a terminal whose registry mode is `audit_readonly`
- WHEN the audit-execution endpoint handles it
- THEN it proceeds to build an `MT5Connection` wrapped in `ReadOnlyMT5Proxy`
  and call `connect()`

### Requirement: Audit Execution Fails Closed With No Partial State

The endpoint MUST connect per request, run `run_audit()`, and disconnect in
a `finally` block. Any connection failure
(`TerminalNotInstalledError`/`TerminalConnectFailedError`) or missing/invalid
input MUST map to a clear HTTP error response with no `audit_results` row
written. A successfully persisted `BLOCKED` verdict is NOT an error.

#### Scenario: Connection failure yields an HTTP error and no persisted row

- GIVEN the named `audit_readonly` terminal's `connect()` raises
  `TerminalConnectFailedError`
- WHEN the audit-execution endpoint handles the request
- THEN it responds with an HTTP error status and no `audit_results` row is
  inserted

#### Scenario: Missing required input yields a 4xx response

- GIVEN a request missing `candidate_id`, `terminal_id`, or a window bound
- WHEN the audit-execution endpoint validates the request
- THEN it responds 4xx before any connection attempt, with no persisted row

#### Scenario: A persisted BLOCKED verdict is a successful response

- GIVEN a valid request whose audit has no active baseline or otherwise
  cannot be compared
- WHEN `run_audit()` returns and persists verdict `BLOCKED`
- THEN the endpoint responds HTTP 200 with the stored `BLOCKED` result — this
  is a successful audit run, not an error

#### Scenario: Connection is released even when run_audit raises

- GIVEN a connected MT5 session
- WHEN `run_audit()` raises an unexpected exception after connecting
- THEN `disconnect()` still runs via `finally` and the error propagates as an
  HTTP error response

### Requirement: HTTP Status Mapping Is Explicit

Successful reads and successful audit runs (any verdict, including
`BLOCKED`) MUST return 200 with a JSON body. Bad/missing input or a
non-`audit_readonly` terminal MUST return 4xx. MT5 connection/terminal
unavailability MUST return an appropriate 4xx/5xx error, never 200.

#### Scenario: Successful PASS/FAIL/BLOCKED audit always returns 200

- GIVEN `run_audit()` completes and persists any of `PASS`, `FAIL`, or
  `BLOCKED`
- WHEN the endpoint returns its response
- THEN the HTTP status is 200 in all three cases

#### Scenario: Connection unavailability never returns 200

- GIVEN the target terminal cannot be connected to
- WHEN the endpoint returns its response
- THEN the HTTP status is NOT 200

### Requirement: No Trade/Order-Mutation Surface Introduced

`rtb.api` MUST NOT define, import, or expose any order-mutation symbol, MUST
NOT add a `Capability` enum member, and MUST NOT alter `MODE_CAPABILITIES`.
`rtb.api` MUST NOT import `rtb.tester` (the sole process-launch surface).

#### Scenario: rtb.api never imports rtb.tester

- GIVEN the `rtb/api/` module tree
- WHEN scanned for imports of `rtb.tester`
- THEN no such import exists anywhere in the package

#### Scenario: Structural source-scan stays green with rtb.api included

- GIVEN the `rtb/api/` package tree
- WHEN the structural source-scan test runs
- THEN it finds no forbidden trade/order-mutation symbols and no
  `Capability`/`MODE_CAPABILITIES` diff introduced by `rtb.api`

### Requirement: Host-Header Restriction to Loopback Names

The application MUST reject any HTTP request whose `Host` header does not
match an allowed loopback name (`127.0.0.1`, `localhost`) via
`TrustedHostMiddleware`, defeating DNS-rebinding against the loopback-bound
listener. Requests with an allowed `Host` MUST be processed normally.

#### Scenario: Non-loopback Host header is rejected

- GIVEN the API server is running and bound to `127.0.0.1`
- WHEN a request arrives with `Host: attacker.example.com`
- THEN the server responds with an HTTP error and does not reach any route
  handler

#### Scenario: Loopback Host header passes through

- GIVEN the API server is running
- WHEN a request arrives with `Host: 127.0.0.1` or `Host: localhost`
- THEN the request is routed normally and handled by its endpoint

### Requirement: 5xx Responses Return Generic Error Detail

Every 5xx response (connection/terminal failures, e.g.
`TerminalNotInstalledError`/`TerminalConnectFailedError` -> 503,
`AccountInfoUnavailableError` -> 502) MUST return a generic `detail` string
that contains no filesystem path, install path, or MT5 diagnostic code. The
JSON body's `error` type field MUST be retained unchanged. 4xx responses
(403/404/422 and other user-caused errors) MUST keep their existing
descriptive `detail` unchanged.

#### Scenario: 5xx body contains no diagnostic detail

- GIVEN a terminal connection failure raises
  `TerminalConnectFailedError`
- WHEN the exception handler maps it to an HTTP response
- THEN the response status is 5xx, its `error` field identifies the error
  type, and its `detail` field is a generic message with no path or MT5
  diagnostic code

#### Scenario: 4xx detail remains descriptive

- GIVEN a request that fails validation or names an unknown/forbidden
  terminal
- WHEN the exception handler maps it to an HTTP response
- THEN the response status is 4xx and `detail` retains its existing
  descriptive content, unchanged from prior behavior

### Requirement: Server-Side Logging of Full Exception Detail

Every exception mapped by the API's exception-handler path MUST be logged
server-side with its full detail (exception type, message, and terminal
context where available), regardless of whether the HTTP response body is
generic or descriptive.

#### Scenario: 5xx exception is logged with full detail

- GIVEN a connection failure is mapped to a generic 5xx response
- WHEN the exception handler runs
- THEN a log record is emitted containing the exception type, full
  message, and terminal context, even though the HTTP body is generic

#### Scenario: 4xx exception is also logged

- GIVEN a 4xx validation or terminal-mode error occurs
- WHEN the exception handler runs
- THEN a log record is emitted with the same full detail used to build the
  descriptive HTTP response

### Requirement: Window-Parsing Refactor Is Behavior-Preserving

Extracting canonical-UTC window parsing/validation into a shared public
module (`rtb.audit.window`) MUST NOT change observable parsing or
validation semantics. `rtb.audit.runner` and `rtb.api.models` MUST both
consume the same shared implementation, and no caller-visible behavior
change MUST result from the move.

#### Scenario: Window validation behavior is unchanged after the move

- GIVEN a window bound value that was previously accepted or rejected by
  `rtb.audit.runner`'s private parser
- WHEN the same value is parsed via the shared `rtb.audit.window` module
  through either `rtb.audit.runner` or `rtb.api.models`
- THEN the accept/reject outcome and any resulting error are identical to
  the prior behavior

### Requirement: Declared v1 Scope Boundaries

Three omissions in the v1 local API are settled decisions rather than
gaps: campaign, candidate, package, and audit list endpoints are unpaginated,
the `Host` allow-list carries no IPv6 loopback entry, and 5xx log records identify
the request but not the terminal behind it. Each MUST be recorded in `docs/NON-GOALS.md` together
with its rationale, its evidence in the source, and the condition that
would reverse it. A change that implements any of the three MUST retire
that entry in the same commit.

These omissions MUST NOT be pinned by a test asserting their absence.
They record a deferred decision, not an invariant: such a test would have
to be deleted by the very change that implements the feature. This is
deliberately unlike the safety invariant, which IS structurally enforced
and covered by the source scan.

The IPv6 boundary carries one binding coupling: `Host` handling and the
listener's bind address are a single decision expressed in two files. Any
change that makes the server accept a non-`127.0.0.1` address MUST
resolve `Host`-header handling for that address in the same change.
Adding an `[::1]` allow-list entry MUST NOT be treated as that
resolution: `TrustedHostMiddleware` extracts the host as
`split(":")[0]`, reducing `[::1]:8000` to `[`, so such an entry can never
match and would be configuration that does nothing. Requests reaching the
server by name (`Host: localhost`) pass today regardless of address
family, and so does an IPv4 literal (`Host: 127.0.0.1:8000`, which
extracts cleanly to a listed value); it is specifically the bracketed
IPv6 literal that is rejected.

#### Scenario: Campaign, candidate, package, and audit lists return complete result sets

- GIVEN the single-user, loopback-bound API over a small local database
- WHEN a campaign, candidate, package, or audit list endpoint is called
- THEN it returns the complete result set
- AND no `limit`, `offset`, `page`, or cursor parameter is accepted or required
- AND `GET /operator-jobs` remains the exception with keyset pagination and
  `state`/`candidate` filtering

#### Scenario: The Host allow-list omits the IPv6 loopback literal

- GIVEN the server binds `127.0.0.1` and never accepts an IPv6 connection
- WHEN the `Host` allow-list is inspected
- THEN it contains `127.0.0.1` and `localhost` and no IPv6 literal
- AND this is consistent with the bind address rather than a narrower restriction than intended
- AND the absence is not a missing safeguard: an `[::1]` entry would be unmatchable under the middleware's `split(":")[0]` host extraction, which reduces any bracketed literal to `[`

#### Scenario: A 5xx log record identifies the request, not the terminal

- GIVEN a mapped exception is logged server-side
- WHEN the emitted `rtb.api` record is inspected
- THEN it carries the request method, path, status, exception type and detail
- AND it carries no terminal-id attribution, because the only terminal-naming endpoint receives `terminal_id` in its request body and every terminal shares one path
- AND the boundary is the absence of UNIFORM structured attribution, not of every trace: the logged detail is `str(exc)`, so an exception whose own message embeds the terminal's install path (`TerminalNotInstalledError`) still identifies it indirectly

### Requirement: Read-only interpretation projections

The API MUST expose stage histories, outcome explanations, design-to-candidate/report lineage, and campaign comparison projections without mutation or inferred evidence.

#### Scenario: Partial and legacy records

- GIVEN partial, rejected, or legacy persisted data
- WHEN an interpretation endpoint responds
- THEN explicit status and nullable provenance-preserving values are returned
- AND absent evidence is not reported as success or failure

### Requirement: Candidate visualization read contract

The API MUST expose a typed candidate-scoped SELECT-only artifact projection. Reads MUST perform no simulation, mutation, interpolation, or repair.

#### Scenario: Valid artifact is returned verbatim

- GIVEN a valid supported candidate artifact
- WHEN its visualization endpoint is read
- THEN stored curves, units, bounds, and provenance return without recomputation

#### Scenario: Invalid or legacy artifact fails closed

- GIVEN evidence is absent, malformed, or unsupported
- WHEN the endpoint is read
- THEN a typed unavailable result is returned and aggregate evidence remains unaffected

### Requirement: Safety boundaries

Workflow actions MUST preserve loopback and no-trade guarantees, use closed arguments, avoid `rtb.tester` imports, and MUST NOT kill discovered processes.

#### Scenario: Structural scan
- GIVEN the workflow API
- WHEN scanned
- THEN no tester import, arbitrary command, order capability, or process-kill surface exists

### Requirement: Research Request Projections Are Read-Only

The API MUST expose request details, lists, checkpoints, outcomes, ambiguities, and request-to-design lineage as persisted projections. It MUST NOT submit, interpret, advance, or otherwise mutate a research request, and startup MUST require no LLM composition.

#### Scenario: Monitor request

- GIVEN a persisted request
- WHEN its projection is read
- THEN stored state and nullable attribution return without mutation or inference

#### Scenario: Legacy request

- GIVEN a legacy request lacks design attribution
- WHEN its projection is read
- THEN the absent link is represented truthfully rather than repaired

#### Scenario: Mutation attempt

- GIVEN a client attempts request creation or advancement through HTTP
- WHEN routing is resolved
- THEN no such application route exists
