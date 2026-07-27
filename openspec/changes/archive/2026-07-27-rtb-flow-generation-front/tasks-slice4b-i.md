# Tasks — Slice 4b-i (permission model + authoring MCP surface)

Branch: `feat/rtb-flow-slice4b-i-mcp-authoring`. Authoritative source:
`design-slice4b-i.md` (+ `proposal.md`). No migration/schema/candidate-enum
change in this slice.

## Open Questions — resolved (per design recommendations)

1. `design_id` is the workspace segment; `manifest.json.candidate_id`
   carries it as cosmetic scratch until 4b-ii mints the real candidate.
2. Write scope: any file under `Experts/` (no extension whitelist yet).
3. Read/list: whole-workspace, confined (not narrowed to `Experts/`).
4. Wall clock lives only at the MCP composition root (`AuthoringContext.now_fn`);
   `rtb.flow.authoring` stays clock-free.
5. `write_project_file` requires the design's `strategy_designs` row to be
   `DRAFTED`.
6. Symlink-escape RED test: skip-with-reason on hosts where symlink
   creation needs privilege (Windows).
7. Missing-context failure gets a dedicated `AuthoringContextMissingError`
   (not a reused `factory.ConfigError`).

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~450–600 (design's own estimate; below the ~800 split threshold) |
| 400-line budget risk | Medium |
| Chained PRs recommended | Yes (pre-split along the design's stated seam) |
| Suggested split | 4b-i-a (permission model + `rtb.flow.authoring` + `test_flow_authoring.py`) -> 4b-i-b (`rtb.mcp.authoring` + server seam + `test_mcp_authoring.py`) |
| Delivery strategy | ask-on-risk |
| Chain strategy | stacked-to-main |

Decision needed before apply: Yes
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: Medium

Rationale: the design already forecasts ~450–600 authored lines, near the
400-line budget. Splitting along the design's own pure/adapter seam keeps
each PR reviewable and self-contained (4b-i-a has zero `mcp` SDK
dependency and is always testable; 4b-i-b is the thin adapter). If actual
diff for 4b-i-a alone stays comfortably under 400 lines, it MAY ship
un-split — but plan and label commits so the split is trivial if needed.

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 4b-i-a | Permission model + `rtb.flow.authoring` (pure) + its RED/GREEN test suite | PR 1 | `./.venv/Scripts/python.exe -m pytest backend/tests/test_flow_authoring.py backend/tests/test_permissions.py -q` | N/A — pure filesystem/sqlite fakes, no live terminal/process required | Revert `capabilities.py` grant, `flow/authoring.py`, `flow/errors.py` additions, `flow/__init__.py` re-exports, `test_flow_authoring.py` as one unit; no other module depends on it yet |
| 4b-i-b | `rtb.mcp.authoring` adapter + `mcp/server.py` seam + wiring tests | PR 2 (base = PR 1 branch) | `./.venv/Scripts/python.exe -m pytest backend/tests/test_mcp_authoring.py backend/tests/test_mcp_server.py backend/tests/test_permissions.py -q` (with `mcp` package present) | N/A — MCP wiring exercised via in-process fakes/spies (`_CallCountingMT5Spy`), no live terminal required | Revert `mcp/authoring.py`, `mcp/server.py`'s `authoring_context` param/routing, `test_mcp_authoring.py`, and the `test_mcp_server.py` known-tool-names edit; PR 1 stays intact and independently mergeable |

## Phase 1 (4b-i-a): Permission model

- [x] 1.1 In `backend/src/rtb/permissions/capabilities.py`, add
  `Capability.AUTHOR_STRATEGY = "author_strategy"` with a docstring
  comment noting it is non-trade and confined to
  `backend/var/generation/`.
- [x] 1.2 Add `_GENERATION_AUTHORING_CAPABILITIES: frozenset[Capability] =
  frozenset({Capability.AUTHOR_STRATEGY})` and update
  `MODE_CAPABILITIES[Mode.RESEARCH]` to include it (via `|`); leave
  `Mode.AUDIT_READONLY` untouched.
- [x] 1.3 (RED, `test_permissions.py`) Add assertions:
  `AUTHOR_STRATEGY in MODE_CAPABILITIES[RESEARCH]`,
  `AUTHOR_STRATEGY not in MODE_CAPABILITIES[AUDIT_READONLY]`, and that
  `AUDIT_READONLY` still equals exactly the three read capabilities.
- [x] 1.4 (RED, `test_permissions.py`) Add
  `build_toolset(research).has(AUTHOR_STRATEGY) is True` and
  `build_toolset(audit_readonly).has(AUTHOR_STRATEGY) is False`; assert
  `ToolSet` integrity check still passes both modes.
- [x] 1.5 (RED, `test_permissions.py`) Confirm
  `TestNoTradeCapabilityExists`'s whole-tree scan picks up
  `rtb.flow.authoring` and `rtb.mcp.authoring` automatically via
  `rglob` (no new file exclusion needed) — add an explicit
  no-forbidden-symbol assertion class over the two new modules mirroring
  `TestApiModuleCoveredByStructuralScan`.

## Phase 2 (4b-i-a): `rtb.flow.errors` — authoring branch

- [x] 2.1 In `backend/src/rtb/flow/errors.py`, add `AuthoringError(FlowError)`
  as a fourth sibling branch (docstring cross-referencing
  `DesignValidationError`/`GenerationError`/`MintingError`).
- [x] 2.2 Add `WorkspacePathError(AuthoringError)` — shape violation or
  target resolving outside the design workspace/`Experts/` write base.
- [x] 2.3 Add `ProjectFileNotFoundError(AuthoringError)` — missing
  workspace dir or missing `relpath` on `list`/`read`.
- [x] 2.4 Add `DesignRegistrationError(AuthoringError)` — draft conflict
  (duplicate `design_id`, inactive campaign wrapping
  `sqlite3.IntegrityError`) or `write` against a non-`DRAFTED`/absent row.
- [x] 2.5 Update `__all__` in `flow/errors.py` to export the four new names.

## Phase 3 (4b-i-a): `rtb.flow.authoring` — pure domain module

- [x] 3.1 Create `backend/src/rtb/flow/authoring.py`; define
  `AuthoringWorkspace` (frozen, `slots=True`: `conn: sqlite3.Connection`,
  `workspace_root: Path`, `kernel_root: Path`) — no `mcp` import, no clock,
  no randomness.
- [x] 3.2 Implement `register_strategy_design(workspace, *, design,
  design_id, campaign_id, created_at_utc) -> dict`: parse+shape-validate
  `design`, call `validate_strategy_design`, verify safe-slug `design_id`
  (`^[a-z0-9][a-z0-9_-]{2,63}$`, else `WorkspacePathError`), call
  `scaffold_project(design, candidate_id=design_id, workspace_root=...,
  kernel_root=...)`, then `StrategyDesignRepository(conn).draft(...)`
  wrapping `sqlite3.IntegrityError` as `DesignRegistrationError`; return
  `{"design_id", "workspace_dir", "status": "DRAFTED"}`. Order strictly:
  validate -> scaffold (filesystem) -> draft (DB, the commit point).
- [x] 3.3 Implement `list_project_files(workspace, *, design_id) -> dict`:
  resolve `design_root` with safe-slug + realpath containment under
  `workspace_root` (else `WorkspacePathError`; missing dir ->
  `ProjectFileNotFoundError`); walk and return relative paths.
- [x] 3.4 Implement `read_project_file(workspace, *, design_id, relpath) ->
  dict`: same `design_root` resolution, resolve `relpath` under
  `design_root` with realpath containment, return UTF-8 text or raise
  `ProjectFileNotFoundError`/`WorkspacePathError`.
- [x] 3.5 Implement `write_project_file(workspace, *, design_id, relpath,
  content) -> dict` per the 9-step write-sandbox algorithm: (1) safe-slug
  `design_id`; (2) resolve+realpath-contain `design_root` under
  `workspace_root`, must exist; (3) `write_base = design_root / "Experts"`,
  realpath it; (4) reject absolute/drive-qualified/`..`-containing
  `relpath` (cheap shape layer); (5) resolve `target`, require
  `resolved_target.is_relative_to(resolved_write_base)`; (6) reject if
  `target` or any existing ancestor between `write_base` and `target` is a
  symlink (`os.path.islink`); (7) explicit assert `resolved_target` is not
  under `design_root / "Include"` (belt-and-braces); (8) `mkdir(parents=True,
  exist_ok=True)` + `write_text(..., encoding="utf-8")`, no clock; (9)
  before writing, require `StrategyDesignRepository(conn).get(design_id)`
  exists and `status == "DRAFTED"`, else `DesignRegistrationError`. Return
  `{"relpath", "bytes_written"}`.
- [x] 3.6 Docstrings/comments in `authoring.py` must describe writes as
  "entry/exit logic" — never literal trade-call spellings (`Buy(`,
  `Sell(`, `order_send(`, `order_check`, `order_calc_`, `positions_modify`)
  — keep the source scan green.

## Phase 4 (4b-i-a): `rtb.flow.__init__` re-exports

- [x] 4.1 In `backend/src/rtb/flow/__init__.py`, import and re-export
  `AuthoringWorkspace`, `register_strategy_design`, `list_project_files`,
  `read_project_file`, `write_project_file` from `rtb.flow.authoring`, and
  `AuthoringError`/`WorkspacePathError`/`ProjectFileNotFoundError`/
  `DesignRegistrationError` from `rtb.flow.errors`; add all names to
  `__all__`.

## Phase 5 (4b-i-a): `test_flow_authoring.py` — pure suite (always runs)

- [x] 5.1 Create `backend/tests/test_flow_authoring.py` with in-memory
  `sqlite3` connection + `tmp_path` workspace fixtures (mirroring
  `test_flow_minting.py`/`test_flow_generation.py` fixture style).
- [x] 5.2 (GREEN) `register` happy path: valid design + active campaign ->
  `DRAFTED` row + scaffolded workspace (kernel copied+hash-pinned,
  `Experts/` present) + returns `design_id`.
- [x] 5.3 (RED) `register` invalid design (e.g. `tier=sensitive`) ->
  `DesignValidationError`, assert no draft row and no workspace directory
  created.
- [x] 5.4 (RED) `register` ordering/cleanup: duplicate `design_id` ->
  `DesignRegistrationError`, no second DB row; bad `kernel_root` ->
  `KernelIntegrityError`, no draft row; inactive campaign ->
  `DesignRegistrationError`, nothing drafted.
- [x] 5.5 (GREEN) `list_project_files`/`read_project_file` happy path:
  returns scaffolded files/content; missing `relpath` ->
  `ProjectFileNotFoundError`; missing workspace ->
  `ProjectFileNotFoundError`.
- [x] 5.6 (RED) Write-sandbox matrix: `write("../../evil.txt")` ->
  `WorkspacePathError`, nothing written outside; absolute `/etc/passwd`
  and drive `C:/Windows/x` -> `WorkspacePathError`; escape into a sibling
  design `../<other>/Experts/x.mq5` -> `WorkspacePathError`; escape into
  kernel `../Include/RTB/StrategyContext.mqh` -> `WorkspacePathError`.
- [x] 5.7 (RED, skip-with-reason on Windows) Symlink escape: create a
  symlink under `Experts/` pointing outside, assert write through it is
  rejected via realpath containment; use `pytest.mark.skipif`/
  `pytest.skip(reason=...)` when symlink creation requires privilege.
- [x] 5.8 (GREEN) Happy write: `write("MyEA.mq5", "// entry/exit logic")`
  creates `Experts/MyEA.mq5`; subsequent `read`/`list` observe it.
- [x] 5.9 (RED) Write against a finalized (`GENERATED`/
  `GENERATION_FAILED`) or absent design row -> `DesignRegistrationError`.
- [x] 5.10 (RED) Kernel-integrity-preserved: capture sha256 of every
  `Include/RTB/*.mqh` after `register`; run the full escape-write attempt
  battery (5.6-5.7); assert all hashes remain byte-identical afterward.

## Phase 6 (4b-i-b): `rtb.mcp.authoring` — adapter module

- [x] 6.1 Create `backend/src/rtb/mcp/authoring.py`; define
  `AuthoringContext` (frozen, `slots=True`: `workspace: AuthoringWorkspace`,
  `now_fn: Callable[[], str]`) — the only place a wall clock is
  introduced in this slice.
- [x] 6.2 Implement `build_authoring_tool_definitions(ctx: AuthoringContext)
  -> tuple[_ToolDefinition, ...]` (or equivalent iterable) returning four
  `_ToolDefinition`s (`register_strategy_design`, `list_project_files`,
  `read_project_file`, `write_project_file`) with `mcp.types.Tool` input
  schemas and handler closures of shape `(connection, arguments) ->
  list[TextContent]` that never reference `connection` — explicit
  attribute access only (`ctx.workspace.conn`, `.workspace_root`,
  `.kernel_root`, `ctx.now_fn()`), no `getattr`/`operator.attrgetter`.
- [x] 6.3 Map every `FlowError`/`pydantic.ValidationError` raised by the
  delegated `rtb.flow.authoring` call to a structured
  `{"status": "error", "error": "<ErrorType>", "message": "..."}`
  `TextContent` result — never let a raw exception cross the tool
  boundary, never return a partial success.
- [x] 6.4 Docstrings/comments in `mcp/authoring.py` must avoid forbidden
  trade literals (same list as 3.6) — keep the source scan green.

## Phase 7 (4b-i-b): `rtb.mcp.server` seam

- [x] 7.1 In `backend/src/rtb/mcp/server.py`, define
  `AuthoringContextMissingError` (new dedicated error type, not a reused
  `factory.ConfigError`).
- [x] 7.2 Add keyword-only `authoring_context: AuthoringContext | None =
  None` to `RtbMcpServer.__init__`.
- [x] 7.3 When building the per-terminal `_tool_definitions` dict, route
  each granted capability: non-authoring capabilities -> the existing
  static `_CAPABILITY_TOOL_DEFINITIONS` lookup (unchanged); `AUTHOR_STRATEGY`
  -> `rtb.mcp.authoring.build_authoring_tool_definitions(authoring_context)`,
  absorbing all four `_ToolDefinition`s into the tool-name-keyed dict.
- [x] 7.4 Fail-closed: if `AUTHOR_STRATEGY` is granted but
  `authoring_context is None`, raise `AuthoringContextMissingError` in
  `__init__`. If `authoring_context` is supplied but the mode does not
  grant `AUTHOR_STRATEGY` (e.g. `audit_readonly`), it is simply unused —
  no authoring tool registered.
- [x] 7.5 Confirm `dispatch()` stays an unchanged closed dict lookup
  (`self._tool_definitions.get(name)`) — no new branch, no generic
  dispatch path introduced.

## Phase 8 (4b-i-b): `test_mcp_authoring.py` + edits to existing gated tests

- [x] 8.1 Create `backend/tests/test_mcp_authoring.py`, gated like
  `test_mcp_server.py` (skip/ignore when the optional `mcp` package is
  absent — same collection guard convention).
- [x] 8.2 (GREEN) Research server *with* `authoring_context` registers
  exactly `{read_account, read_history, read_market, compile, backtest,
  optimize, register_strategy_design, list_project_files,
  read_project_file, write_project_file}`.
- [x] 8.3 (RED) Research server granting `AUTHOR_STRATEGY` but constructed
  *without* `authoring_context` -> `AuthoringContextMissingError` raised
  at construction.
- [x] 8.4 (GREEN) Audit_readonly server never registers any authoring
  tool, regardless of whether `authoring_context` is supplied.
- [x] 8.5 (GREEN) `dispatch("write_project_file", {...})` routes to the
  `rtb.flow.authoring` function; a traversal `relpath` yields the mapped
  typed-error `TextContent` result, not a raw exception.
- [x] 8.6 (GREEN) Authoring handlers make zero calls on the MT5
  connection — reuse the `_CallCountingMT5Spy` pattern from
  `test_mcp_server.py` to prove `ReadOnlyMT5Proxy` is never touched.
- [x] 8.7 Update `test_mcp_server.py::TestNoGenericDispatchEntryPoint
  ::test_registered_tool_names_are_subset_of_known_capability_tool_names`
  (`known_tool_names`) to include the four authoring tool names; confirm
  the no-getattr/no-generic-dispatch scan over `rtb.mcp` stays green over
  `rtb.mcp.authoring`.

## Phase 9: Final verification (both units)

- [x] 9.1 Run `./.venv/Scripts/python.exe -m pytest
  --ignore=backend/tests/test_mcp_server.py -q` fully green — all 4b-i
  pure + permission tests, zero regressions across Slices 1-4a and the
  candidate/campaign suites.
- [x] 9.2 Run the full suite green with the `mcp` package present
  (`test_mcp_server.py` + `test_mcp_authoring.py` included), e.g.
  `./.venv/Scripts/python.exe -m pytest -q`.
- [x] 9.3 Confirm migrations untouched: `rtb.storage.schema` unchanged,
  golden hashes 001-015 intact, `user_version` unchanged, no new
  migration file.
- [x] 9.4 Run `ruff check` (target-version `py314`) clean over the new/
  modified files.
- [x] 9.5 Confirm the whole-tree source scan (`test_permissions.py`)
  green over `rtb.flow.authoring` + `rtb.mcp.authoring`, and
  `TestNoTradeCapabilityExists` (no-trade-`Capability` gate) green.
- [x] 9.6 Confirm `rtb.mcp`'s no-generic-dispatch scan
  (`test_mcp_server.py::TestNoGenericDispatchEntryPoint`) green over the
  new `rtb.mcp.authoring` adapter module.

## Dependencies

Phase 1 -> 2 -> 3 -> 4 -> 5 (4b-i-a, self-contained, no `mcp` import).
Phase 6 -> 7 -> 8 (4b-i-b) depend on 4b-i-a's `rtb.flow.authoring` module
and its errors being merged/available. Phase 9 runs after both units land.
Within Phase 5, tasks 5.6-5.7 must both complete before 5.10 (kernel-
integrity test needs the full escape-attempt battery). Task 5.7's
symlink test is the only test in the RED matrix allowed to skip (with an
explicit reason) — no other RED case may be skipped.
