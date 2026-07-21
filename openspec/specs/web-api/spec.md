# web-api Specification

## Purpose

A local FastAPI backend (`rtb.api`) exposing Phases 1-7 data (campaigns,
candidates, robustness evidence, approved packages, audit results) to a
single local operator, plus one on-demand audit-execution endpoint. No
trade/order-mutation surface exists or is reachable through this API.

## Requirements

### Requirement: Loopback Binding, No Authentication

The server MUST bind to `127.0.0.1` only and MUST NOT implement or require
any authentication/session mechanism. This is an explicit decision for a
single-user local tool, not a silent default.

#### Scenario: Server binds to loopback only

- GIVEN the API server is started with its documented entrypoint
- WHEN its listening socket is inspected
- THEN it is bound to `127.0.0.1` and not to `0.0.0.0` or any other interface

#### Scenario: No auth mechanism gates requests

- GIVEN a request with no credentials, token, or session cookie
- WHEN it hits any endpoint
- THEN it is processed the same as an authenticated request would be — no
  auth layer exists to reject it

### Requirement: Read Endpoints Are Strictly Read-Only

Every read endpoint (list campaigns; campaign detail; candidate detail with
robustness evidence; list approved packages; list/get audit results) MUST
perform only SELECT-backed repository calls. The API MUST NOT expose any
endpoint that mutates a campaign, candidate, approved package, or baseline.
`BaselineRepository.approve()` MUST NOT be reachable through the API.

#### Scenario: List and detail endpoints return stored data unmodified

- GIVEN campaigns, candidates, and robustness evidence already persisted by
  Phases 1-7
- WHEN the corresponding list/detail endpoints are called
- THEN each returns the stored data via a `list_*`/`get_*` repository call
  and no row is inserted, updated, or deleted as a side effect

#### Scenario: No mutation route exists for baseline approval

- GIVEN the full set of registered routes
- WHEN the route table is inspected
- THEN no route maps to `BaselineRepository.approve()` or any other
  campaign/candidate/package/baseline mutation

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
