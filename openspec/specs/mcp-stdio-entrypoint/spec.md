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
- WHEN the launcher builds its `TerminalConnectionConfig`, and something later attaches the session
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

### Requirement: A `research` Launch Is Bound to Exactly One Campaign

`--campaign-id` MUST follow the same mode-conditional discipline as every
other research-only flag: REQUIRED for a `research` launch, and REFUSED
(never silently ignored) for an `audit_readonly` one. The launcher MUST
resolve it to a `campaigns` row over a READ-ONLY connection to `--db`,
before any filesystem or database side effect, and MUST refuse an unknown
campaign with an operator-facing message naming the flag and the value.

The resolved campaign's two IMMUTABLE identity values — its integer row
id and its public text id — MUST be carried into both the authoring and
verification contexts, and `register_strategy_design` and
`freeze_and_mint` MUST refuse any `campaign_id` argument that does not
name that same campaign, before the delegated call runs. The `Campaign`
row itself MUST NOT be carried, so no handler can read a `state` that has
changed under the running server.

Every tool keyed by `design_id` alone — `write_project_file`,
`list_project_files`, `read_project_file`, `compile_project`,
`run_static_checks`, `run_smoke`, `run_semantic`, and `freeze_and_mint` —
MUST additionally refuse a design whose own `strategy_designs.campaign_id`
is not the bound campaign's row id, before it reads that design's
workspace or spends a compile or a backtest. The design's campaign MUST be
resolved SERVER-SIDE from its stored row: no tool's input contract may be
widened with a `campaign_id` argument for this, because the row already
carries it. `freeze_and_mint` MUST apply this check in addition to its
`campaign_id`-argument check, since that argument can name the bound
campaign honestly while `design_id` names a design belonging elsewhere.

A `design_id` with no `strategy_designs` row MUST keep producing the
tool's own pre-existing not-found refusal, never a campaign-binding one.
`check_prior_attempts` is OUT of scope: it is keyed by a design's
structural fingerprint rather than a `design_id`, reaches no workspace,
and is deliberately global anti-repetition memory across every campaign.

This is an AGREEMENT check — between the launcher's flag and the tool's
argument, and between the launcher's flag and the design's stored
campaign. It asserts nothing about whether the bound campaign is `ACTIVE`,
within its limits, or otherwise mintable — those checks already live
downstream and are not duplicated here.

#### Scenario: research launch without `--campaign-id` is refused

- GIVEN `--terminal-id` names a `research`-mode terminal
- WHEN the launcher validates cross-flag rules and `--campaign-id` was not supplied
- THEN it exits with usage text naming `--campaign-id` among the missing required flags

#### Scenario: audit_readonly launch carrying `--campaign-id` is refused

- GIVEN `--terminal-id` names an `audit_readonly`-mode terminal
- WHEN the launcher validates cross-flag rules and `--campaign-id` was supplied
- THEN it exits with usage text naming `--campaign-id` as a research-only flag
- AND the flag is not ignored, because an ignored flag would let an operator believe an audit server is bound to a campaign

#### Scenario: unknown campaign is refused without mutating the database

- GIVEN `--campaign-id` names no row in `--db`'s `campaigns` table
- WHEN the launcher resolves the campaign
- THEN it exits with a message naming `--campaign-id` and the rejected value
- AND the database file is left byte-identical, because the resolution runs read-only and before the migrating open
- AND `workspace_root` has not been created

#### Scenario: register_strategy_design refuses another campaign

- GIVEN a `research` server launched with `--campaign-id`
- WHEN a client calls `register_strategy_design` with a `campaign_id` that is not the bound campaign's integer row id
- THEN the call is refused before the delegated call runs
- AND no `strategy_designs` row and no design workspace are created

#### Scenario: freeze_and_mint refuses another campaign

- GIVEN the same `research` server
- WHEN a client calls `freeze_and_mint` with a `campaign_id` that is not the bound campaign's public text id
- THEN the call is refused before any diagnostic backtest is spent
- AND no `candidates` row is minted

#### Scenario: a design-keyed tool refuses another campaign's design

- GIVEN a `research` server bound to campaign A, and a design registered under campaign B in the same database
- WHEN a client calls `write_project_file`, `list_project_files`, `read_project_file`, `compile_project`, `run_static_checks`, `run_smoke`, or `run_semantic` naming that design
- THEN the call is refused with the same campaign-binding error the argument checks raise
- AND no compile runs, no backtest is spent, and the design's workspace is left byte-identical

#### Scenario: freeze_and_mint refuses another campaign's design under an honest campaign_id

- GIVEN the same server, and `campaign_id` correctly naming campaign A
- WHEN a client calls `freeze_and_mint` with a `design_id` registered under campaign B
- THEN the call is refused before the fresh diagnostic backtest runs, rather than after it by the minting writer's own check

#### Scenario: an unregistered design still reports not-found

- GIVEN a `design_id` with no `strategy_designs` row
- WHEN a client calls any design-keyed tool
- THEN the tool's own pre-existing not-found refusal is returned, not a campaign-binding refusal

### Requirement: The Evidence Window May Not Overlap the Bound Campaign's Out-of-Sample Period

`--from-date`/`--to-date` are bound into the smoke and diagnostic adapters
at bootstrap and are therefore the window EVERY `run_smoke` /
`run_semantic` / `freeze_and_mint` backtest runs over. The launcher MUST
refuse to serve when that window intersects the bound campaign's
`[oos_start_utc, oos_end_utc]` period, with BOTH intervals read as CLOSED
(`--to-date` inclusive, `oos_end_utc` inclusive — the fail-closed reading
for an overlap test, since a wider interval means more refusals).

Disjointness is the entire rule. The launcher MUST NOT additionally
require the window to sit inside the campaign's in-sample period: a window
entirely before `train_start_utc`, or entirely after `oos_end_utc`, cannot
show the author any bar the campaign's out-of-sample evaluation will score,
so it MUST be allowed and merely announced. An inverted window
(`--from-date` after `--to-date`) MUST be refused before the overlap test
runs, since the test would otherwise answer "no overlap" for a pair of
dates describing no interval at all. A campaign timestamp that cannot be
read as UTC MUST be refused rather than skipped.

What this guard does NOT claim: it does not confine evidence to the
in-sample period, and it makes no claim of statistical similarity between
a post-out-of-sample window and the out-of-sample period itself. It
answers one question only — can this window show the author a bar the
campaign's out-of-sample evaluation will also score.

#### Scenario: window overlapping the out-of-sample period is refused at startup

- GIVEN a `research` launch whose `--from-date`/`--to-date` window intersects the bound campaign's `[oos_start_utc, oos_end_utc]`
- WHEN the launcher validates the window
- THEN it exits with a message naming the campaign and its out-of-sample period
- AND no MT5 API is constructed and no `workspace_root` is created

#### Scenario: a window touching either out-of-sample boundary is refused

- GIVEN a window that ends exactly on `oos_start_utc`, or one that starts exactly on `oos_end_utc`
- WHEN the launcher validates the window
- THEN both are refused, because `oos_start_utc` is the first out-of-sample day and `oos_end_utc` is read as inclusive

#### Scenario: window disjoint from the out-of-sample period is served

- GIVEN a window ending the day before `oos_start_utc`, or starting the day after `oos_end_utc`
- WHEN the launcher validates the window
- THEN it serves normally with the full research tool surface registered

#### Scenario: window outside the in-sample period is announced, not refused

- GIVEN a window that lies partly or wholly outside `[train_start_utc, oos_start_utc)` while still not touching the out-of-sample period
- WHEN the launcher validates the window
- THEN it serves, and announces on stderr that the evidence is not drawn from the period the campaign declared it would train on
- AND no warning-level record is emitted, because this is allowed behavior rather than a degraded one

#### Scenario: inverted window is refused

- GIVEN `--from-date` is after `--to-date`
- WHEN the launcher validates the window
- THEN it exits with a message naming `--from-date` and `--to-date`, before any overlap test is attempted

#### Scenario: a campaign timestamp that cannot be read as UTC is refused

- GIVEN a bound campaign whose `oos_start_utc` carries a non-UTC offset (reachable only by a write that bypasses `CampaignRepository.create()`, which refuses one)
- WHEN the launcher validates an otherwise-disjoint evidence window
- THEN it exits with a message naming the campaign, rather than skipping the overlap test
- AND no `workspace_root` is created

### Requirement: The Campaign-Usage Seam Supplies Real Computed Usage

The launcher MUST supply `freeze_and_mint`'s `usage_fn` with the real,
database-derived implementation from the `campaign-usage-computation`
capability. The 5 authoring tools and 4 verify tools MUST remain fully
operational, unaffected by this seam's behavior.

#### Scenario: freeze_and_mint computes real usage instead of refusing

- GIVEN a `research` server launched by this entry point
- WHEN a client calls `freeze_and_mint` on an otherwise-mintable candidate
- THEN the call proceeds using real computed usage
- AND it does not raise `CampaignUsageUnavailableError`
- AND the mint either succeeds or is rejected via a typed `CampaignLimitExceededError`, never an operator-facing "seam unavailable" refusal

#### Scenario: authoring and verify tools are unaffected

- GIVEN the same `research` server
- WHEN a client calls any of the 5 authoring tools or 4 verify tools
- THEN each completes normally, independent of the `usage_fn` seam's behavior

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

### Requirement: Research Startup Preflights Terminal Usability Safely

Research startup MUST prove the terminal initializes. Failure MUST be actionable. Every path MUST release the session and any process it started before lazy serving; cleanup failure MUST fail closed.

#### Scenario: Installed but broken terminal is refused

- GIVEN an installed terminal that cannot initialize
- WHEN startup preflights it
- THEN serving stops with an initialization error

#### Scenario: Successful preflight leaves no collision

- GIVEN a usable terminal
- WHEN preflight completes
- THEN it leaves no session or process and serving stays lazy
