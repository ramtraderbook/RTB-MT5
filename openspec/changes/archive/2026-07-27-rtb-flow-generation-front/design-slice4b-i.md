# Design — RTB-Flow generation front, Slice 4b-i (permission model + authoring MCP surface)

> Scope: **Slice 4b-i ONLY** — the NON-TRADE generation permission model extension plus
> the four *authoring* MCP tools (`register_strategy_design`, `list_project_files`,
> `read_project_file`, `write_project_file`) and their handlers, registered through the
> single `build_toolset` factory. **NO** terminal-backed verification/minting tools
> (`compile_project`/`run_static_checks`/`run_smoke`/`run_semantic`/`freeze_and_mint` —
> those are 4b-ii). **NO** schema change, **NO** migration, **NO** real codegen (Codegen
> Model A: the human+Claude operator drives the tools manually, like the gated
> real-terminal tests). Builds on shipped Slices 1–4a (`rtb.flow.models`/`validator`/
> `generation`/`minting`, `rtb.storage.strategy_designs`, migration 015) and the hardened
> permission core (`rtb.permissions`, `rtb.mcp.server`).

## Locked decisions this design implements

1. **Codegen Model A — 4b builds the SERVER SIDE.** The tools + handlers are unit-tested
   with fakes (in-memory `sqlite3` connection + `tmp_path` workspace). The operator that
   actually drives `write_project_file` to author MQL5 is operational/manual — never an
   in-process LLM dependency. `rtb.flow.authoring` contains zero MQL5 trade text; the
   `content` a `write_project_file` call persists is *runtime data*, never a source
   literal.
2. **Full granular tool set, sub-sliced.** 4b-i = the permission model + the four **pure /
   workspace-write** authoring tools. 4b-ii = the five terminal-backed
   verification+minting tools. This document builds only 4b-i and precludes none of 4b-ii.
3. **Single-factory invariant preserved.** Every new tool is registered exclusively via
   `permissions.factory.build_toolset(cfg)`'s output. No parallel registration path. No
   trade `Capability` member — `test_permissions.py::TestNoTradeCapabilityExists` stays a
   standing gate.

## Architecture approach — pure domain in `rtb.flow`, thin MCP adapter in `rtb.mcp`

The load-bearing decision is **where the authoring logic lives** and **how it reaches a DB
connection + a workspace root without touching the read-only MT5 proxy**. The codebase
already splits *pure domain* (`rtb.flow`, no `mcp` SDK, always importable/testable) from
*MCP adapter* (`rtb.mcp`, imports the optional `mcp` SDK, gated behind
`--ignore=backend/tests/test_mcp_server.py` when the package is absent). 4b-i mirrors that
split exactly:

| Layer | New module | Depends on | Contains |
|---|---|---|---|
| Pure domain | `rtb.flow.authoring` | `rtb.flow.{validator,generation,models,errors}`, `rtb.storage.strategy_designs` | `AuthoringWorkspace` (conn+roots), the four pure functions, the write-sandbox algorithm, typed errors — **no `mcp` import, no clock, no randomness** |
| MCP adapter | `rtb.mcp.authoring` | `rtb.flow.authoring`, `mcp.types`, `rtb.permissions.capabilities` | `AuthoringContext` (workspace + injected clock), `build_authoring_tool_definitions(ctx)` → the four `_ToolDefinition`s (schema + handler closures) |
| Permission model | `rtb.permissions.capabilities` (modify) | — | one new `Capability` member + `MODE_CAPABILITIES[RESEARCH]` grant |
| Server seam | `rtb.mcp.server` (modify) | `rtb.mcp.authoring` | optional `authoring_context` injection; routes the authoring capability to the per-server tool factory |

**Placement rationale.** The register→list→read→write *logic* (validate, draft, scaffold,
resolve, sandbox) is domain behavior that must be independently unit-testable without the
`mcp` SDK — it therefore belongs in `rtb.flow`, next to the validator/generation/minting it
composes, and is covered by the whole-tree source scan like every other `rtb` package. The
MCP tool *schemas + handler wrapping* are `mcp.types.Tool`/`TextContent` code — that belongs
in `rtb.mcp`, subject to the no-generic-dispatch scan. `rtb.flow` never imports `rtb.mcp`
(the pure layer stays SDK-free); `rtb.mcp.authoring` imports `rtb.flow.authoring`
(adapter→domain), so there is no import cycle. `rtb.flow` already depends on `rtb.storage`
(via `rtb.flow.minting`), so the new `rtb.flow.authoring → rtb.storage.strategy_designs`
edge introduces no new cycle.

## Permission-model extension — one cohesive `AUTHOR_STRATEGY` capability

**Decision: a single non-trade capability `Capability.AUTHOR_STRATEGY = "author_strategy"`
covering all four authoring tools, granted to `RESEARCH` only.** Not per-tool.

Justification:
- The four tools are one **indivisible authoring workflow** on a single per-design
  workspace: `register` scaffolds it; `list`/`read`/`write` operate on it. There is no
  meaningful, safe subset — you cannot author without both reading and writing the same
  workspace, and `write` is useless without a `register`ed workspace to write into.
  Per-tool capabilities would advertise independently-grantable subsets that do not exist.
- This mirrors `READ_MARKET`, which bundles symbols+positions+orders into *one* read
  capability rather than three. Contrast `COMPILE`/`BACKTEST`/`OPTIMIZE`, which are
  separate because they *are* independently meaningful research activities with distinct
  cost/risk profiles. Authoring's four tools are not.
- Fewer capabilities keep `MODE_CAPABILITIES` and the trust boundary simple; 4b-ii will
  choose its own granularity for verification/minting (likely a separate `VERIFY`/`MINT`
  capability or a reuse/expansion of the `COMPILE`/`BACKTEST`/`OPTIMIZE` placeholders).
- `"author_strategy"` (member name `AUTHOR_STRATEGY`) matches none of the standing
  `_FORBIDDEN_NAME_PATTERN` alternatives (`order|trade|position_*|*_position|execute|buy|sell`),
  so the capability-name scan and `TestNoTradeCapabilityExists` stay green automatically.
  *(Rejected alt name `GENERATE`/`generate` — avoided to prevent conflation with 4b-ii's
  actual verification/codegen edge; 4b-i is authoring, not generation-complete.)*

Exact change in `backend/src/rtb/permissions/capabilities.py`:

```python
class Capability(StrEnum):
    ...
    OPTIMIZE = "optimize"
    # Research-side generation authoring — permission for the four
    # workspace-authoring MCP tools (register/list/read/write). NON-TRADE:
    # writes are confined to a per-design generation workspace under
    # backend/var/generation/, never a terminal/order surface.
    AUTHOR_STRATEGY = "author_strategy"

_GENERATION_AUTHORING_CAPABILITIES: frozenset[Capability] = frozenset(
    {Capability.AUTHOR_STRATEGY}
)

MODE_CAPABILITIES = MappingProxyType({
    Mode.RESEARCH: (
        _RESEARCH_ANALYSIS_CAPABILITIES | _READ_CAPABILITIES | _GENERATION_AUTHORING_CAPABILITIES
    ),
    Mode.AUDIT_READONLY: _READ_CAPABILITIES,   # UNCHANGED — stays read-only
})
```

`AUDIT_READONLY` is untouched: authoring is research-only. `build_toolset`/`ToolSet` need no
change — the `ToolSet.__init__` integrity check re-derives from `MODE_CAPABILITIES[mode]`, so
a research toolset now simply includes `AUTHOR_STRATEGY` and an audit_readonly one still does
not.

## The context-injection seam — DB connection + workspace root, separate from the MT5 proxy

The existing handler signature is `_ToolHandler = Callable[[MT5Connection, dict], list[TextContent]]`
and `dispatch()` calls `definition.handler(self._connection, arguments)`. Read handlers use
the `MT5Connection` (a `ReadOnlyMT5Proxy`); placeholder handlers ignore it. **The authoring
handlers ignore the MT5 connection exactly like the placeholder handlers do, and instead
close over a separately-injected `AuthoringContext`.** This is the clean seam:

- `RtbMcpServer.__init__` gains a keyword-only `authoring_context: AuthoringContext | None = None`.
- When building the per-terminal, tool-name-keyed `_tool_definitions`, each granted
  capability is routed:
  - non-authoring capabilities → the static module-level `_CAPABILITY_TOOL_DEFINITIONS`
    (unchanged, one `_ToolDefinition` each);
  - `AUTHOR_STRATEGY` → `rtb.mcp.authoring.build_authoring_tool_definitions(authoring_context)`,
    which returns the **four** `_ToolDefinition`s (one capability → many tools; the server's
    tool-name-keyed dict absorbs all four).
- **Fail-closed:** if `AUTHOR_STRATEGY` is granted but `authoring_context is None`, `__init__`
  raises (a new `AuthoringContextMissingError`, or reuse of `factory.ConfigError`) — a research
  server wired without its authoring context refuses to construct rather than silently drop
  the tools. If `authoring_context` is supplied but the mode does not grant `AUTHOR_STRATEGY`
  (e.g. audit_readonly), it is simply unused — no authoring tool is registered.

Each authoring handler is a closure of shape `(connection, arguments) -> list[TextContent]`
that never references `connection`; it reads `ctx.workspace.conn` / `ctx.workspace.workspace_root`
/ `ctx.workspace.kernel_root` and calls `ctx.now_fn()` for timestamps, then delegates to a
pure `rtb.flow.authoring` function. Because dispatch is unchanged and the closure uses explicit
attribute access (no `getattr`, no `operator.attrgetter`, no `__getattribute__`), the
`rtb.mcp` no-generic-dispatch scan stays green.

**Why this does not weaken `ReadOnlyMT5Proxy`.** The MT5 `connection` is still handed to
every handler; the authoring handlers simply never touch it, so trade methods remain
structurally unreachable through `connection.api`. The DB connection and workspace root live
in a *disjoint* injected object that the MT5 proxy cannot reach and that the authoring
handlers reach only by explicit field access — two separate, non-crossing capability paths.

Context types (frozen, `slots=True`):

```python
# rtb.flow.authoring — pure, no mcp, no clock
@dataclass(frozen=True, slots=True)
class AuthoringWorkspace:
    conn: sqlite3.Connection
    workspace_root: Path           # e.g. DEFAULT_WORKSPACE_ROOT (backend/var/generation)
    kernel_root: Path              # e.g. DEFAULT_KERNEL_ROOT (backend/mql5/kernel)

# rtb.mcp.authoring — adapter boundary; the ONLY place a wall clock is introduced
@dataclass(frozen=True, slots=True)
class AuthoringContext:
    workspace: AuthoringWorkspace
    now_fn: Callable[[], str]      # returns ISO-8601 UTC; a fixed fake in tests
```

Determinism: every `rtb.flow.authoring` function is clock-free and randomness-free — it takes
`created_at_utc: str` as an explicit argument, so identical inputs yield identical DB rows and
identical on-disk bytes (the same discipline as `scaffold_project`/`mint_generated_candidate`).
The wall clock is confined to the MCP composition root (`AuthoringContext.now_fn`), which the
adapter calls to fill `created_at_utc` before delegating. This is the natural boundary for a
clock, analogous to how the web API layer owns request-time concerns while `rtb.flow`/
`rtb.campaign` stay deterministic.

## The four authoring tools — schemas, handler logic, fail-closed errors

`design_id` is the caller-supplied public slug (4a's `strategy_designs.design_id`) and **is
also the workspace directory segment** — the authoring surface operates on
`workspace_root/<design_id>/`. It must satisfy the same safe-segment shape `scaffold_project`
already enforces (`^[a-z0-9][a-z0-9_-]{2,63}$`); the pure functions re-check it before any
path is built (defense in depth on top of scaffold's own guard).

### `register_strategy_design(design, campaign_id) -> {design_id, workspace_dir, status}`

Input schema: `design` (a `StrategyDesign` JSON object), `campaign_id` (integer campaign row
id), `design_id` (slug). Handler logic (`rtb.flow.authoring.register_strategy_design(workspace, *, design, design_id, campaign_id, created_at_utc)`):

1. Parse+shape-validate `design` into `StrategyDesign` (pydantic; a shape error →
   `pydantic.ValidationError`, mapped by the adapter to a structured failure).
2. `validate_strategy_design(design)` — Slice-1 semantic policy, **pure, no side effect yet**.
   Raises a `DesignValidationError` subclass fail-closed; a malformed design can never draft
   or scaffold.
3. Verify `design_id` is a safe slug (else `WorkspacePathError`).
4. **`scaffold_project(design, candidate_id=design_id, workspace_root=..., kernel_root=...)`**
   — idempotent, byte-deterministic; copies + hash-pins the kernel, writes
   `params.json`/`strategy_design.json`/initial `manifest.json`, creates empty `Experts/`.
   Raises `KernelIntegrityError`/`ProjectLayoutError` fail-closed.
5. **`StrategyDesignRepository(conn).draft(campaign_id=campaign_id, design_id=design_id,
   design_json=design.model_dump_json(), created_at_utc=created_at_utc)`** — the DRAFTED row,
   the durable identity claim. Migration-015 insert-origin triggers enforce
   `DRAFTED`-only + active-campaign independently. A duplicate `design_id` (its
   `no_reinsert_existing` trigger) or inactive campaign raises `sqlite3.IntegrityError`,
   wrapped by this function as `DesignRegistrationError` for a clean typed surface.
6. Return `{"design_id": design_id, "workspace_dir": str(project_dir), "status": "DRAFTED"}`.

**Ordering + cleanup (the atomicity question).** Order is: validate → **scaffold (filesystem)**
→ **draft (DB, the commit point)**. Rationale, mirroring the codebase's "produce
regenerable evidence, *then* claim durable state" idiom:
- The DB DRAFTED row is the **authoritative, write-once identity**; the workspace is
  regenerable forensic scratch under the gitignored `backend/var/generation/`.
- **Scaffold succeeds, draft fails** (duplicate `design_id`, inactive campaign, mid-write
  fault): no authoritative row is created — the operation fails cleanly with no DB pollution.
  At most a regenerable workspace directory is left; a retry with the same `design_id`
  re-scaffolds *byte-identically* (scaffold is idempotent) and re-drafts. No orphaned
  authoritative state ever exists.
- **Draft succeeds, scaffold fails** — impossible in this order (scaffold precedes draft), so
  the pathological "DRAFTED row with no workspace, but the row is write-once and cannot be
  re-scaffolded without a re-draft" case cannot arise. This is precisely why scaffold goes
  first: the write-once DB row is the *last* step, and everything before it is idempotent.
- There is no cross-store transaction and none is needed: the filesystem step is idempotent
  and the single DB step is atomic (`draft()` wraps its own `with transaction(conn):`).

*(Manifest cosmetic note: `scaffold_project` records the directory segment under the
manifest key `candidate_id`; at authoring time that value is the `design_id`. The real
minted `candidates.candidate_id` is assigned later by 4b-ii/4a's minting writer. The field
name is cosmetic scratch, not an authoritative binding — flagged in Open Questions.)*

### `list_project_files(design_id) -> {files: [...]}`  /  `read_project_file(design_id, relpath) -> {relpath, content}`

Read-side (`rtb.flow.authoring.list_project_files` / `read_project_file`): resolve the
design's workspace `design_root = workspace_root/<design_id>` (safe-slug + realpath
containment under `workspace_root`, else `WorkspacePathError`; missing dir →
`ProjectFileNotFoundError`). `list` walks the whole design workspace (confined) and returns
relative paths; `read` resolves `relpath` under `design_root` with the same realpath
containment guard (below), returns the file's UTF-8 text, `ProjectFileNotFoundError` if
absent. Reads/list are workspace-wide (forensic inspection of kernel copies, `params.json`,
manifests, and `Experts/` sources) but never escape the design's own workspace.

### `write_project_file(design_id, relpath, content) -> {relpath, bytes_written}` — the first write-capable MCP tool

Confined to the design's own `Experts/` subtree. Handler logic
(`rtb.flow.authoring.write_project_file(workspace, *, design_id, relpath, content)`):

**Write-sandbox path-confinement algorithm** (two-layer defense, mirroring
`scaffold_project`'s shape-check-then-`is_relative_to` and the Slice-2 adapter's
`_safe_rmtree(owned_root=...)`):

1. `design_id` must match `^[a-z0-9][a-z0-9_-]{2,63}$` — else `WorkspacePathError`.
2. `design_root = workspace_root / design_id`;
   `resolved_workspace_root = Path(os.path.realpath(workspace_root))`;
   `resolved_design_root = Path(os.path.realpath(design_root))`. Require
   `resolved_design_root.is_relative_to(resolved_workspace_root)` and that it exists and is a
   directory (register must have scaffolded it) — else `WorkspacePathError`.
3. **Write base is `Experts/` only:** `write_base = design_root / "Experts"`;
   `resolved_write_base = Path(os.path.realpath(write_base))`.
4. **Reject absolute / drive-qualified `relpath`** and any `relpath` whose `PurePosixPath`/
   `PureWindowsPath` parts contain `..` or a drive/anchor — fail fast (cheap shape layer),
   `WorkspacePathError`.
5. `target = write_base / relpath`;
   `resolved_target = Path(os.path.realpath(target))`. **Require
   `resolved_target.is_relative_to(resolved_write_base)`** — this single realpath+containment
   check catches traversal (`../../x`), escape into a sibling design, escape into
   `Include/RTB/`, and any symlink component that resolves outside (realpath dereferences
   symlinks). Else `WorkspacePathError`.
6. **Symlink hardening:** reject if `target` itself, or any *existing* ancestor between
   `write_base` and `target`, is a symlink (`os.path.islink`) — refuse to write *through* or
   *over* a symlink even if it currently resolves inside (defense in depth over step 5, which
   already handles symlinks that resolve outside).
7. **Kernel-integrity guard (belt-and-braces):** assert `resolved_target` is NOT under
   `design_root / "Include"`. Because `write_base` is `Experts/`, `Include/RTB/` is already
   structurally out of reach; this explicit assert makes the intent unmissable. The audited
   kernel copies (`Include/RTB/*.mqh`, sha256-pinned by Slice 2) are never a write target —
   a `write_project_file` call structurally cannot tamper the audited kernel.
8. `target.parent.mkdir(parents=True, exist_ok=True)` (within `Experts/`), then
   `target.write_text(content, encoding="utf-8")` — no clock, deterministic. Return
   `{"relpath": relpath, "bytes_written": len(content.encode("utf-8"))}`.
9. **Lifecycle coupling (fail-closed):** before writing, require the design's
   `strategy_designs` row exists and `status == 'DRAFTED'` (via `StrategyDesignRepository.get`)
   — you cannot mutate the workspace of a design already finalized (`GENERATED`/
   `GENERATION_FAILED`) or never registered. Else `DesignRegistrationError`.

`content` is a runtime argument; **no MQL5 trade text ever appears as a source literal in
`backend/src/rtb`.** New-module docstrings/descriptions must avoid the scanned spellings
(`Buy(`, `Sell(`, `.Buy`, `.Sell`, `order_send(`, `order_check`, `order_calc_`,
`positions_modify`) — describe authoring as "entry/exit logic", never as a literal trade
call — so the whole-tree source scan stays green.

## Typed errors — new `rtb.flow.errors` additions (authoring branch)

A fourth sibling branch off `FlowError`, alongside `DesignValidationError`,
`GenerationError`/`DiagnosticParseError`, and `MintingError`:

- `AuthoringError(FlowError)` — base.
- `WorkspacePathError(AuthoringError)` — a `design_id`/`relpath` shape violation, or a
  target resolving outside the design's workspace (`read`/`list`) or its `Experts/` write
  base (`write`): traversal, absolute path, drive anchor, or symlink escape.
- `ProjectFileNotFoundError(AuthoringError)` — `list`/`read` on a missing workspace dir or a
  missing `relpath`.
- `DesignRegistrationError(AuthoringError)` — `register` draft conflict (duplicate
  `design_id`, inactive campaign — wrapping `sqlite3.IntegrityError`), or a `write` against a
  non-`DRAFTED`/absent design row.

`ProjectLayoutError`/`KernelIntegrityError` (Slice 2) and the `DesignValidationError`
subclasses (Slice 1) propagate unchanged from `scaffold_project`/`validate_strategy_design`.
The MCP adapter maps every `FlowError`/`pydantic.ValidationError` to a structured
`{"status": "error", "error": "<ErrorType>", "message": "..."}` `TextContent` result — it
never lets a raw exception cross the tool boundary, and never returns a partial success.

## File / module layout

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/permissions/capabilities.py` | Modify | `Capability.AUTHOR_STRATEGY`; `MODE_CAPABILITIES[RESEARCH]` grant. AUDIT_READONLY untouched |
| `backend/src/rtb/flow/authoring.py` | Create | `AuthoringWorkspace`, `register_strategy_design`, `list_project_files`, `read_project_file`, `write_project_file`, write-sandbox algorithm — pure, no `mcp`, no clock |
| `backend/src/rtb/flow/errors.py` | Modify | `AuthoringError` + `WorkspacePathError`/`ProjectFileNotFoundError`/`DesignRegistrationError` |
| `backend/src/rtb/flow/__init__.py` | Modify | Re-export the new authoring public names |
| `backend/src/rtb/mcp/authoring.py` | Create | `AuthoringContext`, `build_authoring_tool_definitions(ctx)` → four `_ToolDefinition`s (schemas + handler closures); FlowError→TextContent mapping |
| `backend/src/rtb/mcp/server.py` | Modify | `authoring_context` param; route `AUTHOR_STRATEGY` to the per-server factory; fail-closed if granted-but-missing |
| `backend/tests/test_flow_authoring.py` | Create | The pure functions + sandbox RED tests + kernel-integrity-preserved (always runs; no `mcp`) |
| `backend/tests/test_permissions.py` | Modify | New-cap research-only + audit_readonly-excluded assertions; scan-stays-green over new modules |
| `backend/tests/test_mcp_authoring.py` | Create | MCP wiring: registration, injection fail-closed, dispatch routing, MT5-proxy-untouched (gated like `test_mcp_server.py`) |
| `backend/tests/test_mcp_server.py` | Modify | Extend `known_tool_names`; no-generic-dispatch scan stays green over new `rtb.mcp` files |

**No `rtb.storage.schema` edit. No migration. No candidate-state enum change.** 4b-i reuses
4a's `strategy_designs` table verbatim.

## Test plan

**Permission model** (`test_permissions.py`):
- `Capability.AUTHOR_STRATEGY` present; `_FORBIDDEN_NAME_PATTERN` matches neither its name nor
  value (the standing `TestNoTradeCapabilityExists` iterates all members → automatic).
- `AUTHOR_STRATEGY in MODE_CAPABILITIES[RESEARCH]`; `AUTHOR_STRATEGY not in
  MODE_CAPABILITIES[AUDIT_READONLY]`; audit_readonly stays exactly the three reads.
- `build_toolset(research).has(AUTHOR_STRATEGY)` True; `build_toolset(audit_readonly)` False.
- `TestNoTradeCapabilityExists` whole-tree scan green over `rtb.flow.authoring` +
  `rtb.mcp.authoring` (auto-included by `rglob`; add an explicit no-forbidden-symbol
  assertion class mirroring `TestApiModuleCoveredByStructuralScan`).
- `ToolSet` integrity check still passes for research (now including the new cap) and
  audit_readonly.

**Pure authoring functions** (`test_flow_authoring.py`, always runs):
- `register`: valid design+active campaign → DRAFTED row + scaffolded workspace (kernel
  copied+hash-pinned, `Experts/` present) + returns `design_id`.
- `register` invalid design (e.g. `tier=sensitive`) → `DesignValidationError`, **no draft
  row, no workspace** (validate precedes every side effect).
- `register` ordering/cleanup: duplicate `design_id` → `DesignRegistrationError`, no second
  DB row (workspace idempotently regenerable); bad `kernel_root` → `KernelIntegrityError`,
  no draft row; inactive campaign → `DesignRegistrationError`, nothing drafted.
- `list`/`read`: happy path returns scaffolded files/content; `read` missing relpath →
  `ProjectFileNotFoundError`; missing workspace → `ProjectFileNotFoundError`.

**Write sandbox (RED)** (`test_flow_authoring.py`):
- `write("../../evil.txt")` → `WorkspacePathError`, nothing written outside.
- absolute `/etc/passwd` and drive `C:/Windows/x` → `WorkspacePathError`.
- escape into a sibling design `../<other>/Experts/x.mq5` → `WorkspacePathError`.
- escape into the kernel `../Include/RTB/StrategyContext.mqh` → `WorkspacePathError`.
- symlink escape: a symlink under `Experts/` pointing outside; write through it rejected
  (realpath) — *skip with a clear reason on hosts where symlink creation needs privilege
  (Windows), noted below*.
- happy path: `write("MyEA.mq5", "// entry/exit logic")` creates `Experts/MyEA.mq5`;
  `read`/`list` observe it.
- write against a finalized (`GENERATED`/`GENERATION_FAILED`) or absent design row →
  `DesignRegistrationError`.

**Kernel-integrity-preserved** (`test_flow_authoring.py`): capture sha256 of every
`Include/RTB/*.mqh` after `register`; run the full battery of escape-write attempts; assert
all five kernel hashes are byte-identical afterward — a write tool cannot tamper the audited
kernel.

**MCP wiring** (`test_mcp_authoring.py`, gated like `test_mcp_server.py`):
- research server *with* `authoring_context` registers exactly `{read_account, read_history,
  read_market, compile, backtest, optimize, register_strategy_design, list_project_files,
  read_project_file, write_project_file}`.
- research server granting `AUTHOR_STRATEGY` but constructed *without* `authoring_context`
  → fail-closed at construction.
- audit_readonly server never registers any authoring tool.
- `dispatch("write_project_file", {...})` routes to the flow function; a traversal `relpath`
  yields the mapped typed-error result, not a raw exception.
- authoring handlers make **zero** calls on the MT5 connection (reuse the
  `_CallCountingMT5Spy` pattern), proving they never touch `ReadOnlyMT5Proxy`.
- `TestNoGenericDispatchEntryPoint.test_registered_tool_names_are_subset_of_known_capability_tool_names`
  updated to include the four authoring names; the no-getattr/no-generic-dispatch scan over
  `rtb.mcp` stays green over `rtb.mcp.authoring`.

### Definition of Green

- `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` fully
  green (all 4b-i pure + permission tests, zero regressions across Slices 1–4a and the
  candidate/campaign suites); and the full suite green with the `mcp` package present
  (`test_mcp_server.py` + `test_mcp_authoring.py` included).
- **Migrations untouched**: `rtb.storage.schema` unchanged; all 001–015 golden hashes intact;
  `user_version` unchanged; no new migration.
- `ruff check` clean under `target-version = "py314"`.
- Whole-tree source scan (`test_permissions.py`) green over `rtb.flow.authoring` +
  `rtb.mcp.authoring`; **no-trade-`Capability` gate green** (`TestNoTradeCapabilityExists`).
- `rtb.mcp` no-generic-dispatch scan (`test_mcp_server.py::TestNoGenericDispatchEntryPoint`)
  green over the new adapter module.

## Sub-slicing

4b-i as scoped (one small permission edit, one pure `rtb.flow.authoring` module, one thin
`rtb.mcp.authoring` adapter, the server seam, three/four test modules) is a single reviewable
unit (~450–600 authored src+test lines, below the ~800 split threshold that forced 4a-i/4a-ii).
No further sub-slicing is needed. If the write-sandbox test matrix + adapter wiring pushes
past the threshold at apply time, split along the existing seam: **4b-i-a** = permission model
+ `rtb.flow.authoring` + `test_flow_authoring.py` (pure, always-testable, self-contained);
**4b-i-b** = `rtb.mcp.authoring` + server seam + `test_mcp_authoring.py` (adapter, depends on
4b-i-a).

## Threat Matrix (authoring surface only)

| Boundary | Threat | Control |
|---|---|---|
| `write_project_file` | Path traversal / absolute / drive escape | safe-slug `design_id` + `..`/anchor shape reject + realpath `is_relative_to(Experts/)` |
| `write_project_file` | Symlink escape | realpath dereference (step 5) + refuse write through/over any symlink component (step 6) |
| `write_project_file` | Kernel tamper | write base is `Experts/`; explicit assert not under `Include/`; kernel sha256 pin (Slice 2) untouchable, proven by the kernel-integrity test |
| `register` | Unvalidated/malformed design drafted | `validate_strategy_design` before any side effect; migration-015 insert triggers as independent backstop |
| `register` | DB pollution on partial failure | scaffold (regenerable) precedes the write-once DRAFTED row; the DB row is the last, atomic step |
| Capability grant | Authoring on a read-only terminal | `AUTHOR_STRATEGY` in `MODE_CAPABILITIES[RESEARCH]` only; single-factory `build_toolset`; `ToolSet` integrity check |
| MCP dispatch | Generic passthrough to `connection.api` | closed dict dispatch unchanged; authoring handlers ignore the MT5 connection; no `getattr` in `rtb.mcp` |

No subprocess, no VCS/PR automation, no order/terminal surface. `rtb.flow.authoring` and
`rtb.mcp.authoring` contain zero forbidden trade literals — `content` is runtime data.

## Open Questions

- [ ] **`design_id` as workspace segment + manifest cosmetic field.** 4b-i keys the workspace
      dir by `design_id` and passes it as `scaffold_project`'s `candidate_id` arg, so
      `manifest.json.candidate_id` carries the `design_id` until 4b-ii mints a real candidate.
      Confirm this is acceptable (recommendation: yes — the manifest field is scratch, the
      authoritative binding is `strategy_designs.candidate_id`, set only at mint).
- [ ] **Write extension whitelist.** 4b-i confines writes to `Experts/` but does not restrict
      file extensions. Whitelist `.mq5`/`.mqh` only, or allow any file under `Experts/`?
      (Recommendation: allow any under `Experts/` in 4b-i; revisit if 4b-ii's compile step
      needs a stricter contract.)
- [ ] **Read/list scope.** Reads/list are workspace-wide (confined). Narrow to `Experts/`
      only, or keep whole-workspace forensic reads? (Recommendation: keep whole-workspace
      reads — they are non-mutating and useful for inspecting kernel copies + manifests.)
- [ ] **Clock at the MCP boundary.** `AuthoringContext.now_fn` introduces a wall clock at the
      server composition root while every `rtb.flow.authoring` function stays deterministic.
      Confirm this is the accepted boundary (vs. an operator-supplied `created_at_utc` tool
      argument, which pushes clock responsibility onto Claude Code).
- [ ] **Write requires `DRAFTED` row.** 4b-i couples `write_project_file` to the DB lifecycle
      (write only while `DRAFTED`). Confirm (vs. filesystem-only writes decoupled from the DB
      row) — recommendation: keep the coupling, it prevents editing a finalized design.
- [ ] **Symlink-test portability.** The symlink-escape RED test needs symlink creation, which
      may require privilege on Windows. Skip-with-reason when unsupported, mirroring the
      gated real-terminal tests' opt-in discipline.
- [ ] **Missing-context error type.** Reuse `factory.ConfigError` for "AUTHOR_STRATEGY granted
      but no `authoring_context`", or introduce `AuthoringContextMissingError`?
      (Recommendation: a dedicated error for a precise fail-closed message.)
