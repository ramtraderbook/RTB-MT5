# mcp-stdio-entrypoint Specification

## Purpose

Provide the production process entry point (`python -m rtb.mcp`) that
constructs `RtbMcpServer` for one registered terminal and serves it over
MCP stdio transport. The entry point is a pure composition root: it adds
no capability, no mode, and no toolset behavior beyond what
`permissions.factory.build_toolset()` already derives — it only makes the
existing, already-hardened tool surface reachable in production.

## Requirements

### Requirement: Registered Tools Exactly Match the Terminal's Derived Toolset

The launcher MUST construct `RtbMcpServer` from the terminal's `TerminalConfig`
exactly as loaded from the registry, without adding, filtering, or
overriding any tool. The registered tool set MUST equal
`build_toolset(cfg).capabilities`, mapped through `RtbMcpServer`'s own
existing capability-to-tool table. The launcher MUST NOT introduce a new
`Capability` member and MUST NOT modify `MODE_CAPABILITIES`.

#### Scenario: audit_readonly terminal serves only the read surface

- GIVEN a registered terminal whose mode is `audit_readonly`
- WHEN the launcher constructs and serves its MCP server
- THEN exactly the three read tools (`read_account`, `read_history`, `read_market`) are reachable
- AND no authoring, verify, or mint tool is registered

#### Scenario: research terminal serves the full generation surface

- GIVEN a registered terminal whose mode is `research`
- WHEN the launcher constructs and serves its MCP server
- THEN the 5 authoring tools, the 4 verify tools, and `freeze_and_mint` are all reachable
- AND the declaration-only `compile`/`backtest`/`optimize` tools remain registered and inert

#### Scenario: No capability or mode mapping is altered

- GIVEN the launcher module is imported and used to serve either mode
- WHEN `Capability` and `MODE_CAPABILITIES` are inspected afterward
- THEN both are byte-identical to their pre-import definitions

### Requirement: Contexts Are Supplied Per Mode

The launcher MUST supply both an authoring context and a verification
context when constructing a `research` server, and MUST supply neither
context when constructing an `audit_readonly` server, relying on
`RtbMcpServer.__init__`'s own existing fail-closed checks
(`AuthoringContextMissingError`, `VerificationContextMissingError`) as a
backstop rather than a substitute for correct provisioning.

#### Scenario: research terminal receives both contexts

- GIVEN a `research`-mode terminal is being launched
- WHEN `RtbMcpServer` is constructed
- THEN an authoring context and a verification context are both supplied
- AND construction does not raise either missing-context error

#### Scenario: audit_readonly terminal receives no generation context

- GIVEN an `audit_readonly`-mode terminal is being launched
- WHEN `RtbMcpServer` is constructed
- THEN neither an authoring context nor a verification context is supplied
- AND construction succeeds because no granted capability requires one

### Requirement: `portable` Connection Flag Is Derived From Terminal Mode

The launcher MUST derive the MT5 connection's `portable` flag from the
terminal's declared mode, never from a hardcoded constant or CLI flag:
`research` connects with `portable=True`; `audit_readonly` connects with
`portable=False`.

#### Scenario: research terminal connects portable

- GIVEN a `research`-mode terminal is being launched
- WHEN the launcher builds its `TerminalConnectionConfig` and connects
- THEN `portable` is `True`

#### Scenario: audit_readonly terminal connects non-portable

- GIVEN an `audit_readonly`-mode terminal is being launched
- WHEN the launcher builds its `TerminalConnectionConfig` and connects
- THEN `portable` is `False`

### Requirement: Only the JSON-RPC Protocol Reaches Stdout

The launcher MUST ensure stdout carries exclusively the MCP JSON-RPC
stream. No log record, print, or startup message MAY be written to
stdout at any point in the process lifetime. All diagnostic and
startup/shutdown messaging MUST go to stderr.

#### Scenario: logging is configured stderr-only before serving starts

- GIVEN the launcher is starting up
- WHEN logging is configured
- THEN the configured handler writes to stderr, not stdout

#### Scenario: a full session emits no stray stdout bytes

- GIVEN a launched server exchanges one or more JSON-RPC requests over stdio
- WHEN stdout is captured for the whole session
- THEN every byte on stdout parses as part of the JSON-RPC stream

### Requirement: Operator Errors Exit With an Actionable Message, Never a Traceback

Each of the following operator mistakes MUST produce a `SystemExit`
naming the offending flag and value, not a raw traceback: an unknown
`--terminal-id` (the registry's bare `KeyError` MUST be caught and
converted), an invalid `--db` path, an unloadable `--registry` file, and
a `research` terminal that `rtb.tester.guard.approve()` refuses.

#### Scenario: unknown terminal id

- GIVEN `--terminal-id` names an id absent from the loaded registry
- WHEN the launcher resolves the terminal
- THEN it exits with an operator-facing message listing known ids
- AND no `KeyError` traceback is shown

#### Scenario: invalid --db path

- GIVEN `--db` points at a path that fails validation
- WHEN the launcher validates paths before constructing anything
- THEN it exits with a message naming `--db` and the rejected path
- AND no database file is created as a side effect of the refusal

#### Scenario: unloadable --registry

- GIVEN `--registry` points at a file that fails to load or validate
- WHEN the launcher loads the registry
- THEN it exits with a message naming `--registry` and the failure

#### Scenario: research terminal refused by the launch guard

- GIVEN a `research`-mode terminal that `tester.guard.approve()` refuses (wrong mode or path-prefix mismatch)
- WHEN the launcher attempts to authorize research-only adapter wiring
- THEN it exits with a message naming the refusal reason
- AND no MT5 connection or server construction is attempted

### Requirement: The Campaign-Usage Seam Refuses Rather Than Fabricates

The launcher MUST supply `freeze_and_mint`'s `usage_fn` with an
implementation that raises a dedicated, typed, operator-facing error
naming the missing campaign-usage seam whenever it is invoked, because no
production `CampaignUsage`-computing implementation exists. It MUST NOT
supply a stub that fabricates usage numbers, since a fabricated usage
value would silently make `enforce_campaign_limits` vacuous. The 5
authoring tools and 4 verify tools MUST remain fully operational
regardless of this refusal.

#### Scenario: freeze_and_mint refuses honestly

- GIVEN a `research` server launched by this entry point
- WHEN a client calls `freeze_and_mint` on an otherwise-mintable candidate
- THEN the call refuses through the established structured error envelope
- AND the message names the missing campaign-usage seam
- AND no candidate row is written

#### Scenario: authoring and verify tools are unaffected by the refusal

- GIVEN the same `research` server
- WHEN a client calls any of the 5 authoring tools or 4 verify tools
- THEN each completes normally, independent of the `usage_fn` refusal

### Requirement: The MT5 Connection Is Released on Every Exit Path

The launcher MUST call `connection.disconnect()` on every exit path,
including a normal shutdown, an interrupt, and an unhandled exception
while serving. A failure during teardown MUST NOT suppress or replace
the original error that caused the exit.

#### Scenario: normal shutdown disconnects

- GIVEN a server is serving over stdio
- WHEN the stdio session ends normally
- THEN `connection.disconnect()` has been called before process exit

#### Scenario: interrupt still disconnects

- GIVEN a server is serving over stdio
- WHEN the process receives an interrupt
- THEN `connection.disconnect()` has been called before process exit

#### Scenario: a teardown failure does not mask the original error

- GIVEN serving raised an exception
- WHEN `connection.disconnect()` itself also fails during cleanup
- THEN the original exception remains the one reported, not the teardown failure
