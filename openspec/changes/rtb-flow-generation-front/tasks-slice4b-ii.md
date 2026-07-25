# Tasks — Slice 4b-ii (verify/mint MCP surface — the FINAL 5 tools)

Branch: `feat/rtb-flow-slice4b-ii-verify-mint`. Authoritative source:
`design-slice4b-ii.md` (+ `proposal.md`). No migration/schema/candidate-enum
change in this slice — reuses 4a's `strategy_designs` +
`mint_generated_candidate` + migration 015 verbatim.

## Open Questions — resolved (per design recommendations)

1. **Two capabilities**, not one: `VERIFY_STRATEGY` (the four verify
   tools, one indivisible read/compute/compile unit) + `MINT_CANDIDATE`
   (the single `freeze_and_mint` tool — a distinct trust tier because it
   is the only tool that writes durable candidate state).
2. **`usage_fn` injected seam** (deterministic, fakeable) builds
   `CampaignUsage` for the mint — not operator-supplied counters.
3. **Rejection lifecycle stays `DRAFTED`** (re-authorable). `freeze_and_mint`
   NEVER auto-finalizes `GENERATION_FAILED` on a rejection;
   `record_generation_failure` remains an explicit, separate, un-wired
   abandon action, not fired implicitly.
4. **Smoke is advisory triage, NOT a freeze gate.** Only static + semantic
   are the authoritative `freeze_and_mint` re-run gates.
5. **No re-compile at freeze.** `freeze_and_mint` requires the `.ex5`
   present (compile evidence) and never re-compiles — the `.ex5` binding +
   `code_sha256` freeze the artifact.
6. **A thin, dedicated `_hash_ex5`** (mirroring `hash_ea_source`'s
   streamed 64 KiB chunk + stat-before-open + cumulative-byte TOCTOU-guard
   discipline, binary-appropriate bound) — not a reuse of
   `hash_ea_source` itself, which is source-file-named and bounded for
   source text.
7. **Verify tools are allowed on a non-`DRAFTED` design** (forensic
   re-verification) — only the row must exist; they are non-mutating and
   are NOT coupled to `DRAFTED` like the authoring writes.
8. **`expected_kernel_version` is read from the workspace's copied
   `Include/RTB/StrategyContext.mqh`** (what the `.ex5` actually embeds),
   not `kernel_root`; the kernel-hash re-verify guarantees the two are
   equal.

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | >800 total (design's own estimate; explicitly split by the design along the verify/mint capability seam) |
| 400-line budget risk | High for the combined surface; each sub-slice individually targets comfortably under ~450 lines |
| Chained PRs recommended | Yes — mandatory per the design's own sub-slicing, not discretionary |
| Suggested split | 4b-ii-a (verify surface: `VERIFY_STRATEGY`, `rtb.flow.verification`'s four `verify_*` fns, `rtb.mcp.verification`'s `VerificationContext`/`build_verify_tool_definitions`, verify-half tests) -> 4b-ii-b (freeze/mint: `MINT_CANDIDATE`, `freeze_and_mint`, `build_mint_tool_definitions`, freeze-half tests + gated e2e) |
| Delivery strategy | ask-on-risk |
| Chain strategy | stacked-to-main (both units land on this one branch, commit-bounded, in order) |

Decision needed before apply: Yes
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High (combined); Medium-to-Low per sub-slice

Rationale: the design explicitly anticipates the five-tool surface (four
verify tools' domain+adapter, plus a large freeze fail-path matrix, plus
the gated e2e) exceeds ~800 authored src+test lines, and pre-splits it
along the existing `VERIFY_STRATEGY`/`MINT_CANDIDATE` capability seam.
4b-ii-a is self-contained and always-testable (no mint semantics); 4b-ii-b
depends on 4b-ii-a's `rtb.flow.verification` module and errors being
present. Both units ship as commit-bounded work within this one branch —
label commits at the `VerificationContextMissingError` fail-closed
checkpoint (end of 4b-ii-a) so the split stays trivial if a real PR
boundary is later required.

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 4b-ii-a | `VERIFY_STRATEGY` capability + `rtb.flow.verification`'s workspace/deps/four `verify_*` fns (pure, fake-injected) + `rtb.mcp.verification`'s verify adapter + server seam + verify-half tests | PR 1 | `./.venv/Scripts/python.exe -m pytest backend/tests/test_flow_verification.py backend/tests/test_permissions.py -q` (pure half); `./.venv/Scripts/python.exe -m pytest backend/tests/test_mcp_verification.py backend/tests/test_mcp_server.py -q` (gated half, `mcp` present) | N/A — pure filesystem/sqlite fakes + fake `VerificationDeps` Callables, no live terminal/process required | Revert `capabilities.py`'s `VERIFY_STRATEGY` grant, `flow/verification.py` (verify functions only), `flow/errors.py`'s verify-branch additions, `flow/__init__.py` re-exports, `mcp/verification.py` (verify adapter only), `mcp/server.py`'s `verification_context` param + `VERIFY_STRATEGY` routing, `test_flow_verification.py` (verify half), `test_mcp_verification.py` (verify half); no other module depends on it yet |
| 4b-ii-b | `MINT_CANDIDATE` capability + `freeze_and_mint` + `_hash_ex5` + `usage_fn` seam + `build_mint_tool_definitions` + server-seam route + freeze-half tests + gated e2e | PR 2 (base = PR 1 / same branch, sequential commit) | `./.venv/Scripts/python.exe -m pytest backend/tests/test_flow_verification.py backend/tests/test_permissions.py -q` (freeze half added); `./.venv/Scripts/python.exe -m pytest backend/tests/test_mcp_verification.py backend/tests/test_mcp_server.py -q` (mint half added, `mcp` present); `./.venv/Scripts/python.exe -m pytest backend/tests/test_flow_verification_live.py -q` (collects, SKIPPED) | N/A by default — the gated `@pytest.mark.real_terminal` e2e stays SKIPPED without `RTB_FLOW_E2E_OPT_IN=1` + a real `research_01` terminal; every other test uses fakes | Revert `capabilities.py`'s `MINT_CANDIDATE` grant, `freeze_and_mint`/`_hash_ex5`/`usage_fn` additions to `flow/verification.py`, `DesignNotDraftedError` in `flow/errors.py`, `mcp/verification.py`'s mint adapter, `mcp/server.py`'s `MINT_CANDIDATE` routing, freeze-half `test_flow_verification.py`/`test_mcp_verification.py` cases, `test_flow_verification_live.py`; 4b-ii-a stays intact and independently functional (verify-only surface) |

## Phase 1 (4b-ii-a): Permission model — `VERIFY_STRATEGY`

- [x] 1.1 In `backend/src/rtb/permissions/capabilities.py`, add
  `Capability.VERIFY_STRATEGY = "verify_strategy"` with a docstring
  comment (per the design's exact wording) noting it is non-trade:
  research compile/backtest computation over an already-authored
  workspace, never an order/position surface.
- [x] 1.2 Add `_GENERATION_VERIFICATION_CAPABILITIES: frozenset[Capability]
  = frozenset({Capability.VERIFY_STRATEGY})` (this set gains
  `MINT_CANDIDATE` in Phase 10) and update `MODE_CAPABILITIES[Mode.RESEARCH]`
  to include it (via `|`); leave `Mode.AUDIT_READONLY` untouched.
- [x] 1.3 (RED, `test_permissions.py`) Add assertions:
  `VERIFY_STRATEGY in MODE_CAPABILITIES[RESEARCH]`,
  `VERIFY_STRATEGY not in MODE_CAPABILITIES[AUDIT_READONLY]`, and that
  `AUDIT_READONLY` still equals exactly the three read capabilities.
- [x] 1.4 (RED, `test_permissions.py`) Add
  `build_toolset(research).has(VERIFY_STRATEGY) is True` and
  `build_toolset(audit_readonly).has(VERIFY_STRATEGY) is False`; assert
  `ToolSet` integrity check still passes both modes.
- [x] 1.5 (RED, `test_permissions.py`) Confirm `TestNoTradeCapabilityExists`'s
  whole-tree scan picks up `rtb.flow.verification` and `rtb.mcp.verification`
  automatically via `rglob` (no new file exclusion needed); add an explicit
  no-forbidden-symbol assertion class over the two new modules mirroring
  `TestApiModuleCoveredByStructuralScan`.

## Phase 2 (4b-ii-a): `rtb.flow.errors` — verification branch (verify half)

- [x] 2.1 In `backend/src/rtb/flow/errors.py`, add `VerificationError(FlowError)`
  as a fifth sibling branch (docstring cross-referencing
  `DesignValidationError`/`GenerationError`/`MintingError`/`AuthoringError`).
- [x] 2.2 Add `DesignNotFoundError(VerificationError)` — no `strategy_designs`
  row for `design_id` (used by every verify tool + freeze).
- [x] 2.3 Add `SourceArtifactMissingError(VerificationError)` — the authored
  `Experts/<strategy_id>.mq5` is absent (compile/static/freeze).
- [x] 2.4 Add `CompiledArtifactMissingError(VerificationError)` — the `.ex5`
  is absent (smoke/semantic/freeze).
- [x] 2.5 Update `__all__` in `flow/errors.py` to export the four new names.
  (`DesignNotDraftedError`, the fifth verification-branch member, is added
  in Phase 11 — freeze-only, not needed by the verify tools.)

## Phase 3 (4b-ii-a): `rtb.flow.verification` — pure domain module, verify half

- [x] 3.1 Create `backend/src/rtb/flow/verification.py`; define
  `VerificationWorkspace` (frozen, `slots=True`: `conn: sqlite3.Connection`,
  `workspace_root: Path`, `kernel_root: Path`) and `VerificationDeps`
  (frozen, `slots=True`: `compile_fn: CompileProjectFn`, `smoke_fn:
  SmokeBacktestFn`, `diagnostic_backtest_fn: DiagnosticBacktestFn`, all
  reused unchanged from `rtb.flow.deps` — no new type aliases) — no `mcp`
  import, no clock, no randomness, no default Callables (caller supplies
  all three).
- [x] 3.2 Implement the private shared path-resolution helper(s):
  `_load_design(conn, design_id) -> tuple[StrategyDesignRecord,
  StrategyDesign]` (raises `DesignNotFoundError` when absent;
  `StrategyDesign.model_validate_json(record.design_json)`) and
  `_resolve_artifact_paths(workspace_root, design_id, strategy_id) ->
  tuple[Path, Path]` (`mq5_path`, `ex5_path` under
  `design_root/Experts/<strategy_id>.{mq5,ex5}`, reusing the safe-slug +
  `os.path.realpath` + `is_relative_to` containment discipline from
  `rtb.flow.authoring`). These are reused unchanged by `freeze_and_mint`
  in Phase 12.
- [x] 3.3 Implement `verify_compile(workspace, deps, *, design_id) -> dict`:
  resolve paths via 3.2; missing `.mq5` -> `SourceArtifactMissingError`;
  re-verify kernel hash pins via `generation._verify_kernel_integrity`
  (reused, not duplicated); call `deps.compile_fn(mq5_path)`; on
  `CompileError` -> `{status:"ok_false", ok:false, diagnostics:[...]}`
  (data, not raised); `CompileLaunchError` re-raised unchanged (an
  infrastructure fault, not a candidate defect); on success ->
  `{status:"ok", ok:true, ex5_path:<path>, diagnostics:[]}`.
- [x] 3.4 Implement `verify_static(workspace, *, design_id) -> dict`: pure,
  no `VerificationDeps` effect; reads the authored source, calls the
  Slice-2 `rtb.flow.staticcheck.run_static_checks(source, design)` module
  function (this domain wrapper is named `verify_static` specifically to
  avoid shadowing that import); returns `{passed, findings:[{code,
  severity, message, line}, ...]}` as data — never raises for "the source
  failed".
- [x] 3.5 Implement `verify_smoke(workspace, deps, *, design_id) -> dict`:
  requires the `.ex5` present (missing -> `CompiledArtifactMissingError`);
  calls `deps.smoke_fn(ex5_path)` -> `SmokeReport`; returns `{passed,
  trades, messages}`.
- [x] 3.6 Implement `verify_semantic(workspace, deps, *, design_id) -> dict`:
  requires the `.ex5` present (missing -> `CompiledArtifactMissingError`);
  reads `expected_kernel_version` from the workspace's copied
  `Include/RTB/StrategyContext.mqh` (not `kernel_root`); calls
  `deps.diagnostic_backtest_fn(ex5_path)` -> raw log text, then
  `parse_diagnostic_log` -> `extract_signal_evals` -> `evaluate_semantics
  (design, signal_evals)`; returns the `SemanticEvaluation` verdict as data
  (`outcome`, `example_verdicts`, `structural_violations`,
  `records_observed`); `DiagnosticParseError` propagates unchanged (mapped
  by the adapter, never raw across the tool boundary).
- [x] 3.7 Docstrings/comments in `verification.py` must describe operations
  as "entry/exit logic" / "research compile/backtest computation" — never
  literal trade-call spellings (`Buy(`, `Sell(`, `order_send(`,
  `order_check`, `order_calc_`, `positions_modify`) — keep the source scan
  green.

## Phase 4 (4b-ii-a): `rtb.flow.__init__` re-exports (verify half)

- [x] 4.1 In `backend/src/rtb/flow/__init__.py`, import and re-export
  `VerificationWorkspace`, `VerificationDeps`, `verify_compile`,
  `verify_static`, `verify_smoke`, `verify_semantic` from
  `rtb.flow.verification`, and `VerificationError`/`DesignNotFoundError`/
  `SourceArtifactMissingError`/`CompiledArtifactMissingError` from
  `rtb.flow.errors`; add all names to `__all__`. (`freeze_and_mint` and
  `DesignNotDraftedError` are added in Phase 13.)

## Phase 5 (4b-ii-a): `test_flow_verification.py` — pure verify suite (always runs)

- [x] 5.1 Create `backend/tests/test_flow_verification.py` with in-memory
  `sqlite3` connection + `tmp_path` workspace fixtures (mirroring
  `test_flow_authoring.py`/`test_flow_generation.py` fixture style) and a
  fake `VerificationDeps` factory (fake `compile_fn`/`smoke_fn`/
  `diagnostic_backtest_fn`, all deterministic Callables).
- [x] 5.2 (GREEN) `verify_compile`: fake `compile_fn` writes a fake `.ex5`
  -> `{ok:true, ex5_path}`.
- [x] 5.3 (RED) `verify_compile`: fake `compile_fn` raising `CompileError`
  -> `{ok:false, diagnostics}` (data, no raise); fake `compile_fn` raising
  `CompileLaunchError` -> re-raised unchanged (assert `pytest.raises`).
- [x] 5.4 (RED) `verify_static`: authored green source -> `passed:true`; a
  source containing a forbidden trade literal (e.g. `TRADE_BYPASS`) or a
  missing reserved input -> `passed:false` + the expected findings (data,
  no raise).
- [x] 5.5 (GREEN/RED) `verify_smoke`: `.ex5` present + fake smoke ->
  `{passed, trades, messages}`; missing `.ex5` ->
  `CompiledArtifactMissingError`.
- [x] 5.6 (GREEN/RED) `verify_semantic`: `.ex5` present + fake diagnostic
  log -> `evaluate_semantics` verdict as data; malformed log ->
  `DiagnosticParseError`; missing `.ex5` -> `CompiledArtifactMissingError`.
- [x] 5.7 (RED) Missing design row -> `DesignNotFoundError` (all four
  verify functions); missing authored source -> `SourceArtifactMissingError`
  (`verify_compile`).
- [x] 5.8 (GREEN) Forensic re-verification: a `GENERATED` (non-`DRAFTED`)
  design row still succeeds through all four verify functions — verify
  tools are NOT coupled to `DRAFTED`.

## Phase 6 (4b-ii-a): `rtb.mcp.verification` — adapter module, verify half

- [x] 6.1 Create `backend/src/rtb/mcp/verification.py`; define
  `VerificationContext` (frozen, `slots=True`: `workspace:
  VerificationWorkspace`, `deps: VerificationDeps`, `now_fn: Callable[[],
  str]`) — the only place a wall clock is introduced in this slice
  (`usage_fn` is added to this dataclass in Phase 15, freeze-only).
- [x] 6.2 Implement `build_verify_tool_definitions(ctx: VerificationContext)
  -> tuple[_ToolDefinition, ...]` returning four `_ToolDefinition`s
  (`compile_project`, `run_static_checks`, `run_smoke`, `run_semantic`)
  with `mcp.types.Tool` input schemas (`design_id`, re-checked against the
  safe-slug shape) and handler closures of shape `(connection, arguments)
  -> list[TextContent]` that never reference `connection` — explicit
  attribute access only (`ctx.workspace.conn`, `ctx.deps.compile_fn`,
  etc.), no `getattr`/`operator.attrgetter`.
- [x] 6.3 Map every `FlowError`/`pydantic.ValidationError`/`KeyError`
  (missing arg)/`OSError`/`ValueError` raised by the delegated
  `rtb.flow.verification` call to a structured `{"status": "error",
  "error": "<ErrorType>", "message": "..."}` `TextContent` result — never
  let a raw exception cross the tool boundary, never return a partial
  success (identical discipline to `rtb.mcp.authoring`).
- [x] 6.4 Docstrings/comments in `mcp/verification.py` must avoid forbidden
  trade literals (same list as 3.7) — keep the source scan green.

## Phase 7 (4b-ii-a): `rtb.mcp.server` seam — `VERIFY_STRATEGY` routing

- [x] 7.1 In `backend/src/rtb/mcp/server.py`, define
  `VerificationContextMissingError` (new dedicated error type, not a
  reused `factory.ConfigError`, mirroring `AuthoringContextMissingError`).
- [x] 7.2 Add keyword-only `verification_context: VerificationContext |
  None = None` to `RtbMcpServer.__init__`.
- [x] 7.3 When building the per-terminal `_tool_definitions` dict, route
  `VERIFY_STRATEGY` -> `rtb.mcp.verification.build_verify_tool_definitions
  (verification_context)`, absorbing all four `_ToolDefinition`s into the
  tool-name-keyed dict; all other (non-authoring, non-verification)
  capabilities keep resolving through the existing static
  `_CAPABILITY_TOOL_DEFINITIONS` lookup, unchanged. (`MINT_CANDIDATE`
  routing is added in Phase 16.)
- [x] 7.4 Fail-closed: if `VERIFY_STRATEGY` is granted but
  `verification_context is None`, raise `VerificationContextMissingError`
  in `__init__`. If `verification_context` is supplied but the mode does
  not grant `VERIFY_STRATEGY` (e.g. `audit_readonly`), it is simply
  unused — no verify tool registered.
- [x] 7.5 Confirm `dispatch()` stays an unchanged closed dict lookup
  (`self._tool_definitions.get(name)`) — no new branch, no generic
  dispatch path introduced.

## Phase 8 (4b-ii-a): `test_mcp_verification.py` — verify half (gated)

- [x] 8.1 Create `backend/tests/test_mcp_verification.py`, gated like
  `test_mcp_server.py`/`test_mcp_authoring.py` (skip/ignore when the
  optional `mcp` package is absent — same collection guard convention).
- [x] 8.2 (GREEN) Research server *with* `verification_context` registers
  the four verify tools (`compile_project`, `run_static_checks`,
  `run_smoke`, `run_semantic`) in addition to the already-known
  read/authoring/placeholder tools. (The full combined set — including
  `freeze_and_mint` — is asserted in Phase 17 once mint lands.)
- [x] 8.3 (RED) Research server granting `VERIFY_STRATEGY` but constructed
  *without* `verification_context` -> `VerificationContextMissingError`
  raised at construction.
- [x] 8.4 (GREEN) Audit_readonly server never registers any verify tool,
  regardless of whether `verification_context` is supplied.
- [x] 8.5 (GREEN) `dispatch("run_static_checks", {...})` routes to the
  `rtb.flow.verification` function; a missing-design `design_id` yields
  the mapped typed-error `TextContent` result, not a raw exception.
- [x] 8.6 (GREEN) Verify handlers make zero calls on the MT5 connection —
  reuse the `_CallCountingMT5Spy` pattern to prove `ReadOnlyMT5Proxy` is
  never touched.
- [x] 8.7 Update `test_mcp_server.py::TestNoGenericDispatchEntryPoint
  ::test_registered_tool_names_are_subset_of_known_capability_tool_names`
  (`known_tool_names`) to include the four verify tool names; confirm the
  no-getattr/no-generic-dispatch scan over `rtb.mcp` stays green over
  `rtb.mcp.verification`.

## Phase 9 (4b-ii-a): checkpoint — end of verify-only surface

- [x] 9.1 Run `./.venv/Scripts/python.exe -m pytest
  --ignore=backend/tests/test_mcp_server.py -q` and confirm all 4b-ii-a
  pure + permission tests are green with zero regressions across Slices
  1-4b-i. (This is the commit-bounded rollback boundary described in the
  Review Workload Forecast table — 4b-ii-a is functionally complete and
  independently mergeable at this point, before any mint code exists.)

---

## Phase 10 (4b-ii-b, depends on 4b-ii-a): Permission model — `MINT_CANDIDATE`

- [x] 10.1 In `backend/src/rtb/permissions/capabilities.py`, add
  `Capability.MINT_CANDIDATE = "mint_candidate"` with a docstring comment
  (per the design's exact wording) noting it is non-trade: writes a
  candidates row via the golden-hardened state machine, never a
  terminal/order surface.
- [x] 10.2 Update `_GENERATION_VERIFICATION_CAPABILITIES` to
  `frozenset({Capability.VERIFY_STRATEGY, Capability.MINT_CANDIDATE})`;
  `MODE_CAPABILITIES[Mode.RESEARCH]` already includes this set via the `|`
  from Phase 1.2, so `MINT_CANDIDATE` is granted automatically. Leave
  `Mode.AUDIT_READONLY` untouched.
- [x] 10.3 (RED, `test_permissions.py`) Add assertions:
  `MINT_CANDIDATE in MODE_CAPABILITIES[RESEARCH]`,
  `MINT_CANDIDATE not in MODE_CAPABILITIES[AUDIT_READONLY]`; re-confirm
  `AUDIT_READONLY` still equals exactly the three read capabilities.
- [x] 10.4 (RED, `test_permissions.py`) Add
  `build_toolset(research).has(MINT_CANDIDATE) is True` and
  `build_toolset(audit_readonly).has(MINT_CANDIDATE) is False`.
- [x] 10.5 (RED, `test_permissions.py`) Confirm `TestNoTradeCapabilityExists`
  stays green (`"mint_candidate"`/`MINT_CANDIDATE` match none of
  `_FORBIDDEN_NAME_PATTERN`'s alternatives) — this is automatic given the
  chosen name, add the explicit assertion anyway.

## Phase 11 (4b-ii-b): `rtb.flow.errors` — verification branch, freeze half

- [x] 11.1 In `backend/src/rtb/flow/errors.py`, add
  `DesignNotDraftedError(VerificationError)` — `freeze_and_mint` against a
  non-`DRAFTED` (absent/`GENERATED`/`GENERATION_FAILED`) design.
- [x] 11.2 Update `__all__` to export `DesignNotDraftedError`.

## Phase 12 (4b-ii-b): `rtb.flow.verification` — `freeze_and_mint`, `_hash_ex5`

- [x] 12.1 Implement the private streamed binary hash `_hash_ex5(path:
  Path) -> str`: stat-before-open, streamed 64 KiB chunks, size-bounded
  with a cumulative-byte TOCTOU guard, mirroring (not calling)
  `rtb.campaign.manifest.hash_ea_source`'s discipline with a
  binary-appropriate bound; return the 64-char lowercase hex digest
  (validated with `rtb.campaign.manifest.validate_code_sha256`, reused
  directly). The whole `.ex5` is never held in memory at once.
- [x] 12.2 Implement `freeze_and_mint(workspace, deps, *, design_id,
  campaign_id, candidate_id, generation, complexity_score, now_utc,
  usage_fn) -> dict` (or the `ctx`-shaped signature the adapter composes
  with) following the exact 8-step sequence from the design:
  1. Load + require `record.status == "DRAFTED"` (else
     `DesignNotDraftedError`, mint nothing); reconstruct
     `StrategyDesign.model_validate_json(record.design_json)` via the
     Phase 3.2 helper.
  2. Resolve `mq5_path`/`ex5_path` via the Phase 3.2 helper (missing
     `.mq5` -> `SourceArtifactMissingError`; missing `.ex5` ->
     `CompiledArtifactMissingError`); NO re-compile. Re-verify kernel hash
     pins over the workspace copy (`_verify_kernel_integrity`, reused)
     before hashing.
  3. Authoritative static re-run: `run_static_checks(source, design)`; if
     `not passed` -> mint nothing, return `{status:"rejected",
     stage:"static", findings:[...]}`.
  4. Authoritative semantic re-run: `deps.diagnostic_backtest_fn(ex5_path)`
     -> `parse_diagnostic_log` -> `extract_signal_evals` ->
     `evaluate_semantics`; `REFUTED`/`INCONCLUSIVE` -> mint nothing,
     return `{status:"rejected", stage:"semantic", outcome,
     example_verdicts, structural_violations}`; `DiagnosticParseError`
     propagates unchanged -> mint nothing. Only `VERIFIED`/
     `NOT_APPLICABLE` proceed.
  5. `code_sha256 = _hash_ex5(ex5_path)`.
  6. Synthesize the minimal `GENERATED` `GenerationResult(kind=GENERATED,
     project_dir=design_root, attempts=1, repairs={}, ex5_path=ex5_path,
     failed_stage=None, feedback_history=())`.
  7. `campaign = CampaignRepository(conn).get(campaign_id)`; `usage =
     usage_fn(campaign, design)`.
  8. Call 4a's `mint_generated_candidate(conn, campaign=campaign,
     design=design, design_id=design_id, candidate_id=candidate_id,
     generation=generation, complexity_score=complexity_score,
     code_sha256=code_sha256, usage=usage, now_utc=now_utc,
     generation_result=result, reason="generation:minted")` verbatim — no
     candidate/`transition_log`/`strategy_designs` SQL of its own; on
     success -> `{status:"minted", design_id, candidate_id, code_sha256,
     candidate_state:"GENERATED"}`. Every writer exception
     (`StrategyDesignBindingError`/`CampaignClosedError`/
     `CampaignLimitExceededError`/`StaleCandidateStateError`/
     `OOSWriteOnceViolationError`/`InvalidCandidateStateError`) propagates
     unchanged — mint nothing.
- [x] 12.3 Docstrings/comments touched in this phase keep the same
  forbidden-trade-literal discipline as Phase 3.7.

## Phase 13 (4b-ii-b): `rtb.flow.__init__` re-exports (freeze half)

- [x] 13.1 In `backend/src/rtb/flow/__init__.py`, import and re-export
  `freeze_and_mint` from `rtb.flow.verification` and
  `DesignNotDraftedError` from `rtb.flow.errors`; add both to `__all__`.

## Phase 14 (4b-ii-b): `test_flow_verification.py` — freeze suite

- [x] 14.1 (GREEN) Freeze success: DRAFTED design + green authored source +
  present `.ex5` + fake diagnostic log yielding `VERIFIED`/
  `NOT_APPLICABLE` -> `freeze_and_mint` mints a `GENERATED` candidate bound
  to the design; `strategy_designs` row -> `GENERATED` + `candidate_id` +
  `code_sha256`; exactly one `transition_log` `IDEA->GENERATED` row.
- [x] 14.2 (RED) Freeze fail-path matrix — for each case, assert no
  `candidates` row is created and the design stays `DRAFTED`: static FAIL;
  semantic `REFUTED`; semantic `INCONCLUSIVE`; `DiagnosticParseError`
  during the authoritative semantic re-run; missing `.ex5`; missing
  authored source; non-`DRAFTED` design (`GENERATED`); non-`DRAFTED`
  design (`GENERATION_FAILED`); absent design row; campaign not `ACTIVE`
  (`CampaignClosedError` propagated from the writer); campaign limit
  exceeded (`CampaignLimitExceededError` propagated from the writer).
- [x] 14.3 (RED) Authoritative-revalidation proven (static): call
  `verify_static` reporting `passed:true`, then mutate the authored source
  to a failing one (via the workspace, as `write_project_file` would),
  then `freeze_and_mint` -> re-runs static itself, catches the failure,
  mints nothing. Proves freeze never trusts a prior tool call.
- [x] 14.4 (RED) Authoritative-revalidation proven (semantic): symmetric
  proof — swap the fake diagnostic log to a `REFUTED`-shaped one between a
  `verify_semantic` call and the `freeze_and_mint` call; freeze re-derives
  the verdict itself and mints nothing.
- [x] 14.5 (GREEN) Determinism: fixed `now_fn` + fixed ids + fixed `.ex5`
  bytes -> identical `strategy_designs`/`candidates`/`transition_log` rows
  and identical `code_sha256` across repeated runs.
- [x] 14.6 (RED) `_hash_ex5` bound/TOCTOU discipline: assert stat-before-open
  behavior and the size-bound guard reject an oversized/growing `.ex5`
  (mirroring `hash_ea_source`'s existing test coverage, adapted for the
  binary path).

## Phase 15 (4b-ii-b): `rtb.mcp.verification` — adapter module, mint half

- [x] 15.1 Modify `VerificationContext` (defined in Phase 6.1) to add
  `usage_fn: Callable[[Campaign, StrategyDesign], CampaignUsage]` —
  freeze-only, deterministic, fakeable; the wall clock (`now_fn`) is
  called once per freeze at this composition root, unchanged from Phase 6.
- [x] 15.2 Implement `build_mint_tool_definitions(ctx: VerificationContext)
  -> tuple[_ToolDefinition, ...]` returning one `_ToolDefinition`
  (`freeze_and_mint`) with an `mcp.types.Tool` input schema (`design_id`,
  `campaign_id`, `candidate_id`, `generation`, `complexity_score`) and a
  handler closure that resolves `campaign =
  CampaignRepository(ctx.workspace.conn).get(campaign_id)`, calls
  `ctx.usage_fn(campaign, design)`, and delegates to
  `rtb.flow.verification.freeze_and_mint`, passing `ctx.now_fn()` for
  `now_utc` — explicit attribute access only, same discipline as Phase 6.2.
- [x] 15.3 Extend the `FlowError`/`pydantic.ValidationError` ->
  `TextContent` mapping (Phase 6.3) to cover freeze's rejection/error
  shapes without ever letting a raw exception cross the boundary.
- [x] 15.4 Docstrings/comments keep the same forbidden-trade-literal
  discipline as Phase 6.4.

## Phase 16 (4b-ii-b): `rtb.mcp.server` seam — `MINT_CANDIDATE` routing

- [x] 16.1 In the per-terminal `_tool_definitions` routing added in Phase
  7.3, add `MINT_CANDIDATE` -> `rtb.mcp.verification.build_mint_tool_definitions
  (verification_context)`, absorbing the single `freeze_and_mint`
  `_ToolDefinition` into the tool-name-keyed dict.
- [x] 16.2 Fail-closed: if `MINT_CANDIDATE` is granted but
  `verification_context is None`, raise `VerificationContextMissingError`
  in `__init__` (the same guard from Phase 7.4, now covering both
  capabilities that depend on `verification_context`).
- [x] 16.3 Re-confirm `dispatch()` stays an unchanged closed dict lookup —
  no new branch, no generic dispatch path introduced.

## Phase 17 (4b-ii-b): `test_mcp_verification.py` — mint half + gated e2e

- [x] 17.1 (GREEN) Research server *with* `verification_context` registers
  exactly `{read_account, read_history, read_market, compile, backtest,
  optimize, register_strategy_design, list_project_files,
  read_project_file, write_project_file, compile_project,
  run_static_checks, run_smoke, run_semantic, freeze_and_mint}` — the full
  combined 4a+4b-i+4b-ii tool set, superseding the partial assertion in
  Phase 8.2.
- [x] 17.2 (RED) Research server granting `MINT_CANDIDATE` but constructed
  *without* `verification_context` -> `VerificationContextMissingError`
  raised at construction.
- [x] 17.3 (GREEN) Audit_readonly server registers no verify/mint tool.
- [x] 17.4 (GREEN) `dispatch("freeze_and_mint", {...})` routes to
  `rtb.flow.verification.freeze_and_mint`; a rejection yields the
  structured `{status:"rejected"|"error", ...}` result, never a raw
  exception.
- [x] 17.5 (GREEN) Mint handler makes zero calls on the MT5 connection
  (`_CallCountingMT5Spy`), proving `ReadOnlyMT5Proxy` is never touched.
- [x] 17.6 Update `TestNoGenericDispatchEntryPoint`'s `known_tool_names` to
  add `freeze_and_mint` (five names total added across Phases 8.7 and this
  task); confirm the no-getattr/no-generic-dispatch scan over `rtb.mcp`
  stays green over the completed `rtb.mcp.verification` module.
- [x] 17.7 Create `backend/tests/test_flow_verification_live.py`: ONE
  `@pytest.mark.real_terminal` test (deselected by default `addopts`) PLUS
  a runtime `RTB_FLOW_E2E_OPT_IN=1` gate — every guard degrades to a clean
  `pytest.skip()`, never a spurious failure. When actually run it
  `approve()`s the real `research_01` target, constructs
  `VerificationDeps` from `make_real_compile_fn`/`make_real_smoke_fn`/
  `make_real_diagnostic_fn` (UNCHANGED adapters), registers a minimal
  known-good design (4a `draft` + `scaffold_project`), writes a fixed
  known-good `.mq5`, drives `compile_project -> run_static_checks ->
  run_smoke -> run_semantic -> freeze_and_mint`, and asserts a `GENERATED`
  candidate is minted and the `strategy_designs` row is `GENERATED` +
  `candidate_id` bound. Confirm it collects and stays SKIPPED on an
  ordinary `pytest` run.

## Phase 18 (4b-ii-b): `test_permissions.py` — `MINT_CANDIDATE` coverage

- [x] 18.1 Confirm the whole-tree source scan over `rtb.flow.verification`
  + `rtb.mcp.verification` (Phase 1.5's assertion class) still passes now
  that `freeze_and_mint`/`_hash_ex5`/mint adapter code exists in those
  modules — no forbidden trade literal introduced by the mint half.

## Phase 19: Final verification (both units)

- [x] 19.1 Run `./.venv/Scripts/python.exe -m pytest
  --ignore=backend/tests/test_mcp_server.py -q` fully green — all 4b-ii
  pure + permission tests (verify half from 4b-ii-a and freeze half from
  4b-ii-b), zero regressions across Slices 1-4b-i and the
  candidate/campaign suites.
- [x] 19.2 Run the full suite green with the `mcp` package present
  (`test_mcp_server.py` + `test_mcp_verification.py` included), e.g.
  `./.venv/Scripts/python.exe -m pytest -q`.
- [x] 19.3 Confirm migrations untouched: `rtb.storage.schema` unchanged,
  golden hashes 001-015 intact, `user_version` unchanged, no new migration
  file, no candidate-state enum change.
- [x] 19.4 Run `ruff check` (target-version `py314`) clean over the
  new/modified files.
- [x] 19.5 Confirm the whole-tree source scan (`test_permissions.py`)
  green over `rtb.flow.verification` + `rtb.mcp.verification`, and
  `TestNoTradeCapabilityExists` (no-trade-`Capability` gate) green.
- [x] 19.6 Confirm `rtb.mcp`'s no-generic-dispatch scan
  (`test_mcp_server.py::TestNoGenericDispatchEntryPoint`) green over the
  completed `rtb.mcp.verification` adapter module.
- [x] 19.7 Confirm `freeze_and_mint` composes 4a's `mint_generated_candidate`
  verbatim and issues no `candidates`/`transition_log`/`strategy_designs`
  SQL of its own — no second candidate-write path introduced anywhere in
  this slice.

## Dependencies

Phase 1 -> 2 -> 3 -> 4 -> 5 -> 6 -> 7 -> 8 -> 9 (4b-ii-a, self-contained,
verify-only, no mint semantics). Phase 10 -> 11 -> 12 -> 13 -> 14 -> 15 ->
16 -> 17 -> 18 (4b-ii-b) depend on 4b-ii-a's `rtb.flow.verification`
module (specifically the Phase 3.2 shared path-resolution helpers and
`_verify_kernel_integrity` reuse), its errors, and its `VerificationContext`
(Phase 6.1, extended in Phase 15.1) being present in this same branch
before freeze work starts. Phase 19 runs after both units land. Within
Phase 14, tasks 14.3-14.4 (authoritative-revalidation) require the verify
functions from Phase 3 already available to construct the "stale prior
call" fixture. Phase 17.7's gated e2e is the only test in this slice
allowed to skip unconditionally (by design, via `addopts` + the
`RTB_FLOW_E2E_OPT_IN` runtime gate) — no other RED case in the matrix may
be skipped.
