# Delta for web-api

## ADDED Requirements

### Requirement: Declared v1 Scope Boundaries

Three omissions in the v1 local API are settled decisions rather than
gaps: list endpoints are unpaginated, the `Host` allow-list carries no
IPv6 loopback entry, and 5xx log records identify the request but not the
terminal behind it. Each MUST be recorded in `docs/NON-GOALS.md` together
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

#### Scenario: List endpoints return complete result sets

- GIVEN the single-user, loopback-bound API over a small local database
- WHEN any list endpoint is called (`/campaigns`, a campaign's candidates, approved packages, audits for a package, audit results)
- THEN it returns the complete result set
- AND no `limit`, `offset`, `page`, or cursor parameter is accepted or required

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
