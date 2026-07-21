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
