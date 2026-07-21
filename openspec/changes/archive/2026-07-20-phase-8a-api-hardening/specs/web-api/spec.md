# Delta for web-api

## ADDED Requirements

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

## Notes

- Non-goal: pagination/filtering on list endpoints remains explicitly
  deferred (single-user local v1, small DB); this delta does not add it.
- Safety invariant unchanged: no trade/order-mutation surface, no
  `Capability` enum change, no schema/migration change (001-009 stay
  byte-identical). All existing fail-closed/HTTP behavior not covered
  above remains as shipped.
