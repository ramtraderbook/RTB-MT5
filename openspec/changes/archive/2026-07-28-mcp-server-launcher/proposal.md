# Proposal: MCP Server Stdio Launcher

## Intent

`RtbMcpServer` (`backend/src/rtb/mcp/server.py`) has no process entry
point. It is constructed only in tests; the ONLY CLI entrypoint under
`backend/src/rtb` is `backend/src/rtb/api/__main__.py` (its own
docstring says so, `phase-8-round2` C3). Consequence: the entire MCP
tool surface that is already built, hardened through two Judgment Day
rounds, and unit-tested — 3 read tools for `audit_readonly`, plus the
`AUTHOR_STRATEGY` (5 authoring tools), `VERIFY_STRATEGY` (4 verify
tools) and `MINT_CANDIDATE` (`freeze_and_mint`) surfaces for `research`
— is unreachable in production. Nothing has ever run `Server.run()`
over stdio. RTB-Flow's Model A ("Claude Code drives the MCP tools")
cannot actually be driven.

Add `backend/src/rtb/mcp/__main__.py`:

```
python -m rtb.mcp --terminal-id <id> --db <path> --registry <path>
    [--workspace-root <path>] [--kernel-root <path>] [...]
```

## Proposal question round — resolved assumptions

Executed non-interactively; the change request pre-resolved most
product questions. Locked assumptions, with the one decision made here
that most needs user review marked (*):

1. The launcher exposes only what `permissions.factory.build_toolset()`
   already derives per mode. No capability, mode, or toolset change.
2. `usage_fn` never fabricates usage numbers (Decision 1).
3. (*) The three real verify adapters ARE wired, behind
   research-required CLI flags (Decision 2) — the change request left
   this open ("wire behind flags, or leave unwired").
4. Real campaign usage computation from the DB is a follow-up, not part
   of this change.
5. System B's MCP audit tool (item P2) is deliberately excluded.

## Decisions

### Decision 1 — `usage_fn` raises a typed error; it never fabricates usage

`VerificationContext.usage_fn: Callable[[Campaign, StrategyDesign],
CampaignUsage]` has NO production implementation anywhere in
`backend/src/`. Every `CampaignUsage(...)` construction in the repo
lives in `backend/tests/` and returns hardcoded 1s, and
`rtb/campaign/limits.py:164-168` states usage is CALLER-supplied —
computing it was "the (PR3/PR4 service and integration layer's)
responsibility", and that layer was never built. `usage_fn` feeds
`enforce_campaign_limits`, the campaign safety ceiling, on the one path
(`freeze_and_mint`) that writes durable candidate state.

The launcher therefore supplies a `usage_fn` that RAISES a dedicated,
typed, operator-facing error naming the missing seam. A stub returning
1s would make `enforce_campaign_limits` vacuous SILENTLY — the limit
would appear enforced and not be, the exact "comment claims a
protection the code does not provide" defect class this repo keeps
finding. Precedent in this same module: `_declaration_only_handler`
(`server.py:233-296`) keeps COMPILE/BACKTEST/OPTIMIZE registered and
inert with an honest "not implemented by design" message rather than
wiring or deleting them. Consequence: 5 authoring + 4 verify tools
fully operational; `freeze_and_mint` refuses honestly until the usage
seam exists.

### Decision 2 — verify deps get the real adapters, behind research-required flags

`VerificationDeps` has no defaults (`flow/verification.py:149-159`) —
`compile_fn`/`smoke_fn`/`diagnostic_backtest_fn` must be supplied to
construct a research server at all. Unlike `usage_fn`, production
implementations EXIST: `make_real_compile_fn`/`make_real_smoke_fn`/
`make_real_diagnostic_fn` (`flow/adapters.py`), unit-tested and built
for exactly this composition root. Refusing stubs here would leave
`compile_project`/`run_smoke`/`run_semantic` reachable-but-refusing and
the research launcher pointless. Wiring is composition, not fabrication
— the asymmetry with Decision 1 is deliberate: there, no implementation
exists and a stub silently vacates a safety limit; here, the
implementation exists and only needs its inputs. Those inputs
(`ApprovedTarget` via `rtb.tester.guard.approve()`, plus
symbol/period/dates for the backtest-backed adapters) come from
research-mode-required CLI flags; a research invocation missing them
fails closed at startup with an operator-facing message.

### Decision 3 — `portable=` derives from mode, pinned by test

`mt5client/connection.py:19-25` records a CONFIRMED-SEVERE bug:
`connect()` once hardcoded `portable=True` unconditionally, forcing
non-portable installs into the wrong data directory. The launcher must
not repeat it in either direction: research terminals connect with
`portable=True` (the `TerminalConnectionConfig` default and the tester
runner's `/portable` convention), audit terminals with
`portable=False` (the `run_audit()` convention — not copied blindly; a
test pins the mode→portable mapping).

## Scope

### In Scope

- `backend/src/rtb/mcp/__main__.py`, mirroring `rtb/api/__main__.py`
  conventions: `prog` string matching the invocation,
  `parser.error()` for cross-flag validation, every refusal an
  operator-facing `SystemExit` (never a traceback), paths interpolated
  with `str()` not `!r` (Windows repr double-escapes separators).
- Validate `--db` and `--registry` BEFORE building anything — the
  fail-OPEN hazard `api/__main__.py` documents: `sqlite3.connect()`
  CREATES a missing file.
- Resolve the terminal via `rtb.registry.loader.load_registry()`;
  `TerminalRegistry.get()` raises a BARE `KeyError`
  (`loader.py:176-178`) — caught and converted to `SystemExit` listing
  known terminal ids.
- Build contexts BY MODE, because `RtbMcpServer.__init__` fails closed:
  `audit_readonly` → no contexts (3 read tools); `research` → both
  `AuthoringContext` and `VerificationContext` (research is granted all
  of AUTHOR_STRATEGY/VERIFY_STRATEGY/MINT_CANDIDATE unconditionally,
  `permissions/capabilities.py`).
- Create `workspace_root` explicitly at startup (`parents=True`) in
  research mode — `backend/var/generation` does not exist and
  `flow/verification.py:319` only ever does `mkdir(exist_ok=True)`
  without `parents=True`.
- Run over stdio: `mcp.server.stdio.stdio_server()` +
  `server.mcp_server.run(read, write, create_initialization_options())`.
- Logging asserted to stderr explicitly — stdout is the JSON-RPC
  channel; one stray log line corrupts the protocol. Not inherited by
  luck from `basicConfig()` defaults.
- `connection.disconnect()` guaranteed on every exit path.
- Unit tests with fakes: arg validation, mode→context matrix,
  mode→portable mapping, usage_fn refusal, stderr-only logging.

### Out of Scope

- **Computing real campaign usage from the DB.** The PR3/PR4 service
  layer `limits.py` names was never built; building it here would bury
  a safety-relevant design under a launcher change. Follow-up.
- **The gated live E2E.** First real stdio session against a real
  terminal remains the program's gated real-terminal work; this change
  ships unit-tested composition only.
- **Fixing sync-in-async handlers.** `_register_handlers` wraps fully
  synchronous blocking work in `async def` (`server.py:490-496`);
  under stdio these block the event loop. Flagged as a risk, not
  repaired here.
- **No new `Capability` member, no `MODE_CAPABILITIES` change.** The
  safety invariant is untouched — the launcher exposes only what the
  permission factory already derives.
- **No MCP audit tool for System B** (item P2) and no change to
  `run_audit()` or the web API.

## Capabilities

### New Capabilities

- `mcp-stdio-entrypoint`: the production composition root — argument
  validation, mode-derived context construction, mode-derived
  `portable`, stdio serving, stderr-only logging, typed `usage_fn`
  refusal, guaranteed disconnect.

### Modified Capabilities

None. `rtb-mcp`, `terminal-permissions`, and `mcp-boundary-contract`
requirements are unchanged — this change adds a caller, not behavior.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/mcp/__main__.py` | New | The launcher |
| `backend/src/rtb/mcp/verification.py` or a small new module | Modified/New | The typed usage-seam refusal error (exact home decided in design) |
| `backend/tests/` | New | Launcher unit tests (fakes; no live terminal) |
| `openspec/specs/mcp-stdio-entrypoint/` | New | Capability spec |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| `make_real_diagnostic_fn` is GATED, UNEXECUTED, with a GUESSED log location (`adapters.py:426-434`) | High | First live `run_semantic` may fail; failure surfaces through the existing MCP error envelope, not silently. Disclosed, not solved. |
| Sync handlers block the stdio event loop under real load | Med | Single-operator tool; flagged for follow-up, envelope unchanged |
| Startup `workspace_root` creation masks a mistyped path | Low | Creation is announced on stderr with the exact resolved path |
| Exceeds 400-line budget at house test density | High | Auto-chain (below) |

## Rollback Plan

Code-only revert. The launcher adds no migration, no schema change, and
no capability. Whether it writes anything durable depends on mode
(follow-up round, W1/W3): an `audit_readonly` launch opens `--db` only
through the read-only preflight and never migrates it, leaving the file
byte-identical (measured: same sha256 and size across a full stdio
session); that open does still create the usual `-shm`/`-wal` sidecars
beside a WAL-mode database, as any SQLite open of one does. A `research`
launch legitimately
runs `rtb.storage.db.connect()`'s idempotent migrations, because
`AuthoringWorkspace`/`VerificationWorkspace` need a live connection to
serve the 5 authoring + 4 verify + mint tools -- that mutation is
intentional, shared with every other production entrypoint that opens
the same database, and not something a code revert needs to undo (schema
migrations are additive and idempotent by this codebase's own migration
contract). Deleting `rtb/mcp/__main__.py` and its tests restores today's
CODE exactly; it does not, and does not need to, revert any database a
prior `research` launch already migrated.

## Dependencies

- `mcp>=1.28.1` (pinned; 1.28.1 installed in `./.venv`).
- Existing seams only: `build_toolset`, `AuthoringContext`,
  `VerificationContext`, `make_real_*` adapters,
  `rtb.tester.guard.approve()`, `load_registry()`.

## Delivery Forecast

- Estimated ~500–700 changed lines at house test density — does NOT
  fit one 400-line PR.
- Chain: PR1 = entrypoint core (parse/validate/resolve/connect/stdio,
  `audit_readonly` fully served); PR2 = research contexts, adapter
  wiring behind flags, typed `usage_fn` refusal.
- Decision needed before apply: No (delivery strategy is `auto-chain`)
- Chained PRs recommended: Yes
- 400-line budget risk: High

**As delivered:** the change landed as ONE staged unit, not two PRs —
`git status` shows a single addition, no separate PR1 commit. The
PR1/PR2 chain above is the pre-apply forecast only; the per-PR "Revert
PR 2's diff on top of PR 1" rollback boundary is NOT available as a
real operation, since there is no PR1 commit to revert onto. Rollback
is the single whole-unit revert already described above.

## Success Criteria

- [ ] `python -m rtb.mcp --terminal-id audit_01 --db X --registry Y`
      serves exactly the 3 read tools over stdio; a mistyped `--db`
      refuses BEFORE any file can be created.
- [ ] A research invocation serves 5 authoring + 4 verify tools +
      `freeze_and_mint`; `freeze_and_mint` refuses with the typed
      usage-seam error, and the refusal names the missing seam.
- [ ] Unknown `--terminal-id` exits with an operator-facing message
      listing known ids — no `KeyError` traceback.
- [ ] Mode→`portable` mapping is pinned by test (research `True`,
      audit `False`).
- [ ] No log output ever reaches stdout; asserted by test.
- [ ] Structural no-trade source scan and all existing suites stay
      green; `Capability` and `MODE_CAPABILITIES` byte-identical.
