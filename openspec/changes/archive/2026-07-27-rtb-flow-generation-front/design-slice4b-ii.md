# Design — RTB-Flow generation front, Slice 4b-ii (verify/mint MCP surface — the FINAL 5 tools)

> Scope: **Slice 4b-ii ONLY** — the five terminal-backed / mint MCP tools that close
> `IDEA → GENERATED` end-to-end: `compile_project`, `run_static_checks`, `run_smoke`,
> `run_semantic`, and `freeze_and_mint`. Builds on shipped Slices 1–4b-i
> (`rtb.flow.{models,validator,generation,staticcheck,diagnostics,semantics,minting,authoring}`,
> `rtb.storage.strategy_designs`, migration 015, the `AUTHOR_STRATEGY` authoring surface, the
> hardened permission core, and the `authoring_context` server seam). **Codegen Model A:** the
> tools + handlers are the SERVER SIDE, unit-tested with fakes; the operator (Claude Code)
> driving them is manual. Terminal-backed steps (`compile_project`/`run_smoke`/`run_semantic`,
> and `freeze_and_mint`'s authoritative semantic re-run) are INJECTED effects — faked in
> default pytest, exercised only by one gated `@pytest.mark.real_terminal` e2e that stays
> SKIPPED. **NO schema/migration/candidate-enum change** — reuses 4a's `strategy_designs` +
> `mint_generated_candidate` + migration 015 verbatim.

## Locked decisions this design implements

1. **Codegen Model A — 4b-ii builds the SERVER SIDE.** Every tool is a `_ToolDefinition`
   (schema + handler closure) registered ONLY via `build_toolset`'s per-server factory seam.
   The terminal-backed effects are `Callable` fields on an injected `VerificationDeps`
   (mirroring `rtb.flow.deps.GenerationDeps`); default tests inject fakes, the real adapters
   (`rtb.flow.adapters.make_real_*`, UNCHANGED) are constructed only by the one gated e2e.
2. **The FINAL 5 tools close `IDEA → GENERATED`.** 4b-i shipped authoring
   (register/list/read/write, `AUTHOR_STRATEGY`); 4b-ii adds verify (compile/static/smoke/
   semantic) + mint (`freeze_and_mint`). After 4b-ii an operator can go from a registered
   design to a minted `GENERATED` candidate entirely through MCP tools.
3. **`freeze_and_mint` re-runs static + semantic AUTHORITATIVELY.** It never trusts a prior
   `run_static_checks`/`run_semantic` tool call — it re-reads the current authored source and
   re-derives both verdicts itself, then mints via 4a's `mint_generated_candidate` (the sole
   sanctioned candidate writer) in that writer's own atomic transaction. Any authoritative
   FAIL, a missing `.ex5`, a missing source, or a non-`DRAFTED` design → structured failure,
   **mint nothing**. Fail-closed.
4. **Single-factory + no-trade-cap invariants preserved.** Every tool is registered
   exclusively through `permissions.factory.build_toolset(cfg)`'s output; no trade
   `Capability` member is added; the whole-tree source-scan and the `rtb.mcp`
   no-generic-dispatch scan stay green over the new modules.

## Architecture approach — pure domain in `rtb.flow.verification`, thin adapter in `rtb.mcp.verification`

Identical layering to 4b-i (`rtb.flow.authoring` + `rtb.mcp.authoring`): the *verify/mint
logic* is domain behaviour that must be independently unit-testable without the `mcp` SDK, so
it lives in `rtb.flow.verification` next to the generation/staticcheck/semantics/minting it
composes and is covered by the whole-tree source-scan. The *tool schemas + handler wrapping*
are `mcp.types` code, so they live in `rtb.mcp.verification`, subject to the
no-generic-dispatch scan. `rtb.flow` never imports `rtb.mcp` (the pure layer stays SDK-free);
`rtb.mcp.verification` imports `rtb.flow.verification` (adapter → domain) — no cycle.

| Layer | New module | Depends on | Contains |
|---|---|---|---|
| Pure domain | `rtb.flow.verification` | `rtb.flow.{generation,staticcheck,diagnostics,semantics,minting,models,errors}`, `rtb.storage.strategy_designs`, `rtb.storage.campaigns`, `rtb.campaign.manifest` | `VerificationWorkspace` (conn+roots), `VerificationDeps` (injected compile/smoke/diagnostic fns), `verify_compile`/`verify_static`/`verify_smoke`/`verify_semantic`, `freeze_and_mint`, the `.ex5` streamed hash, typed errors — **no `mcp` import, no clock, no randomness** |
| MCP adapter | `rtb.mcp.verification` | `rtb.flow.verification`, `mcp.types`, `rtb.storage.campaigns` | `VerificationContext` (workspace + deps + injected clock + usage seam), `build_verify_tool_definitions(ctx)` → 4 defs, `build_mint_tool_definitions(ctx)` → 1 def; `FlowError`/`ValidationError`→`TextContent` mapping |
| Permission model | `rtb.permissions.capabilities` (modify) | — | two new non-trade `Capability` members + `MODE_CAPABILITIES[RESEARCH]` grant |
| Server seam | `rtb.mcp.server` (modify) | `rtb.mcp.verification` | optional `verification_context` injection; routes `VERIFY_STRATEGY`/`MINT_CANDIDATE` to the per-server factory; fail-closed if granted-but-missing |

`rtb.flow.verification` already-legal edges: `rtb.flow` may depend on `rtb.campaign`/
`rtb.storage` (downstream); `rtb.flow.minting` already imports both, so composing
`mint_generated_candidate` + `CampaignRepository.get` introduces no new cycle. The
terminal-backed adapters (`rtb.flow.adapters`) are NOT imported by `rtb.flow.verification`
itself — they arrive as injected `Callable`s, exactly as `run_generation_loop` receives them
through `GenerationDeps`.

## Permission-model extension — two non-trade capabilities: `VERIFY_STRATEGY` + `MINT_CANDIDATE`

**Decision:** add two new research-only capabilities and LEAVE the existing
`COMPILE`/`BACKTEST`/`OPTIMIZE` placeholders untouched.

```python
class Capability(StrEnum):
    ...
    OPTIMIZE = "optimize"
    AUTHOR_STRATEGY = "author_strategy"           # 4b-i
    # Research-side generation VERIFICATION (change rtb-flow-generation-front, Slice 4b-ii) —
    # permission for the four verify tools (compile_project/run_static_checks/run_smoke/
    # run_semantic) over one design's already-authored workspace. NON-TRADE: compile/backtest
    # research computation on a research-mode terminal only; produces feedback data, never an
    # order/position surface.
    VERIFY_STRATEGY = "verify_strategy"
    # Research-side candidate MINTING (Slice 4b-ii) — permission for the single freeze_and_mint
    # tool, which re-validates authoritatively then calls 4a's sanctioned mint writer to create
    # a GENERATED candidate. NON-TRADE: writes a candidates row via the golden-hardened state
    # machine; never a terminal/order surface.
    MINT_CANDIDATE = "mint_candidate"

_GENERATION_VERIFICATION_CAPABILITIES = frozenset({Capability.VERIFY_STRATEGY, Capability.MINT_CANDIDATE})

MODE_CAPABILITIES = MappingProxyType({
    Mode.RESEARCH: (
        _RESEARCH_ANALYSIS_CAPABILITIES | _READ_CAPABILITIES
        | _GENERATION_AUTHORING_CAPABILITIES | _GENERATION_VERIFICATION_CAPABILITIES
    ),
    Mode.AUDIT_READONLY: _READ_CAPABILITIES,   # UNCHANGED — stays read-only
})
```

### Why two capabilities, and why not reuse the `COMPILE`/`BACKTEST`/`OPTIMIZE` placeholders

**Verify is one cohesive capability, mirroring 4b-i's `AUTHOR_STRATEGY` reasoning.** The four
verify tools are one indivisible verification workflow over a single design's authored
workspace: `run_smoke`/`run_semantic` consume the `.ex5` that `compile_project` produces;
`run_static_checks` reads the same authored source. There is no safe, meaningful subset to
grant independently — you cannot smoke-test without a compiled artifact, and you cannot verify
without the design's own scaffolded workspace. Like `READ_MARKET` (symbols+positions+orders
bundled into one read cap), verify's four tools are one grantable unit, not four.

**Mint is a distinct trust tier, so it is a separate capability.** `freeze_and_mint` is the
only tool in this surface that WRITES durable authoritative state — it mints a row into the
golden-hardened `candidates` chain via 4a's sanctioned writer. The four verify tools are
read/compute/compile only; they produce feedback data and never mutate the candidate chain.
This is exactly the "independently meaningful, distinct cost/risk profile" distinction 4b-i
cited to justify keeping `COMPILE`/`BACKTEST`/`OPTIMIZE` separate. The split is genuinely
grantable both ways: verify-without-mint is the common interactive state (iterate authoring +
verification, mint once green), and `freeze_and_mint` re-validates authoritatively so it does
not depend on the verify tools having been called first — mint-without-prior-verify is
well-defined. Two capabilities, not one, and not five.

**Why NOT wire the existing placeholders (`COMPILE`→compile_project, `BACKTEST`→smoke/semantic):**
- The generation-front verify surface is design-workspace-bound and routes **one capability →
  many tools** through the per-server factory seam (exactly like `AUTHOR_STRATEGY` → four
  tools). The `COMPILE`/`BACKTEST`/`OPTIMIZE` placeholders are free-standing, general research
  activities that map **one capability → one static tool** in `_CAPABILITY_TOOL_DEFINITIONS`.
  Overloading a placeholder to ALSO route through the factory would conflate two different
  registration paths under one member.
- No 1:1 fit exists: `run_static_checks` is pure (no compile/backtest/optimize semantics), and
  `run_smoke` + `run_semantic` are two distinct backtest-flavoured tools — `BACKTEST` would
  have to fan out to two tools. `OPTIMIZE` maps to nothing here.
- Leaving the placeholders byte-stable keeps their `not_implemented` contract, their
  `compile`/`backtest`/`optimize` tool names, and the `terminal-permissions` spec requirement
  "research Mode Declares Compile/Backtest/Optimize, No Execution" literally true and
  unmodified — no scope creep into that spec or its tests. 4b-i explicitly left this choice
  open ("a separate VERIFY/MINT capability or a reuse/expansion of the placeholders"); this
  design takes the separate-capability branch and preserves the placeholders.

**Name-scan safety.** `"verify_strategy"`/`VERIFY_STRATEGY` and `"mint_candidate"`/
`MINT_CANDIDATE` match none of the standing `_FORBIDDEN_NAME_PATTERN` alternatives
(`order|trade|position_*|*_position|execute|buy|sell`), so `TestNoTradeCapabilityExists` (which
iterates all members) stays green automatically. `AUDIT_READONLY` is untouched; `build_toolset`/
`ToolSet` need no change — the integrity check re-derives from `MODE_CAPABILITIES[mode]`.

## The context-injection seam — DB + workspace + injected terminal effects, disjoint from the MT5 proxy

Same clean seam as 4b-i's `AuthoringContext`: the verify/mint handlers ignore the MT5
`connection` (like the placeholder handlers do) and close over a separately-injected
`VerificationContext`. The MT5 proxy and the verification context are two disjoint,
non-crossing capability paths; `ReadOnlyMT5Proxy` is not weakened.

```python
# rtb.flow.verification — pure, no mcp, no clock
@dataclass(frozen=True, slots=True)
class VerificationWorkspace:
    conn: sqlite3.Connection
    workspace_root: Path           # DEFAULT_WORKSPACE_ROOT (backend/var/generation)
    kernel_root: Path              # DEFAULT_KERNEL_ROOT (backend/mql5/kernel)

@dataclass(frozen=True, slots=True)
class VerificationDeps:
    # The terminal-backed effects, INJECTED (fakes in tests; rtb.flow.adapters.make_real_*
    # in the one gated e2e). Same three Callables GenerationDeps carries, minus generate_mq5_fn
    # (no codegen in verify): compile_fn(mq5)->ex5, smoke_fn(ex5)->SmokeReport,
    # diagnostic_backtest_fn(ex5)->raw log text. No defaults — caller supplies all three.
    compile_fn: CompileProjectFn
    smoke_fn: SmokeBacktestFn
    diagnostic_backtest_fn: DiagnosticBacktestFn

# rtb.mcp.verification — adapter boundary; the ONLY place a wall clock enters
@dataclass(frozen=True, slots=True)
class VerificationContext:
    workspace: VerificationWorkspace
    deps: VerificationDeps
    now_fn: Callable[[], str]                       # ISO-8601 UTC; a fixed fake in tests
    usage_fn: Callable[[Campaign, StrategyDesign], CampaignUsage]  # freeze-only; see below
```

**Determinism.** Every `rtb.flow.verification` function is clock-free and randomness-free —
`now_utc`, `candidate_id`, `generation`, `complexity_score` are explicit arguments; the
diagnostic-log text arrives from the injected `diagnostic_backtest_fn`; the `.ex5` hash is a
pure function of the file bytes. The wall clock is confined to `VerificationContext.now_fn` at
the MCP composition root, called once per freeze to fill `now_utc` — the same boundary
`AuthoringContext.now_fn` and 4a's caller-supplied `now_utc` already establish.

**`usage_fn` (the freeze-only usage/campaign seam).** `mint_generated_candidate` requires a
`Campaign` snapshot and a `CampaignUsage`. The handler resolves the campaign with
`CampaignRepository(ctx.workspace.conn).get(campaign_id)` and builds `CampaignUsage` via the
injected `usage_fn` (deterministic, fakeable) rather than pushing usage-counter arithmetic onto
the operator. `generation`/`complexity_score`/`candidate_id` remain caller-supplied tool
arguments (4a keeps them caller-supplied). See Open Questions for the operator-supplied-counters
alternative.

**Fail-closed injection** (mirroring `AuthoringContextMissingError`): `RtbMcpServer.__init__`
gains keyword-only `verification_context: VerificationContext | None = None`. If a server's
granted capabilities include `VERIFY_STRATEGY` or `MINT_CANDIDATE` but no
`verification_context` was supplied → raise `VerificationContextMissingError` at construction,
rather than silently dropping the tools. Routing in the per-server tool loop:
- `VERIFY_STRATEGY` → `build_verify_tool_definitions(verification_context)` (4 defs);
- `MINT_CANDIDATE` → `build_mint_tool_definitions(verification_context)` (1 def);
- all other capabilities → the static `_CAPABILITY_TOOL_DEFINITIONS` (unchanged).
Handlers use explicit attribute access only (`ctx.workspace.conn`, `ctx.deps.compile_fn`,
`ctx.now_fn()`, `ctx.usage_fn(...)`) — no `getattr`/`operator`/`__getattribute__` — so the
no-generic-dispatch scan stays green.

## The five tools — schemas, handler logic, fail-closed errors

Every tool takes `design_id` (the 4a public slug + workspace segment, re-checked against the
same safe-slug shape `^[a-z0-9][a-z0-9_-]{2,63}$`). Each verify/mint domain function first
loads the design's frozen row (`StrategyDesignRepository(conn).get(design_id)`), reconstructs
the `StrategyDesign` from `design_json` (`StrategyDesign.model_validate_json`) — the
authoritative frozen design — and derives `strategy_id` from it to resolve the workspace
artifact paths `design_root/Experts/<strategy_id>.{mq5,ex5}`, where
`design_root = workspace_root/<design_id>` (same slug + `os.path.realpath` + `is_relative_to`
containment discipline `rtb.flow.authoring` uses). A missing row → `DesignNotFoundError`.

### 1. `compile_project(design_id) -> {status, ex5_path|None, ok, diagnostics}`

Terminal-backed (gated real; faked). Reads the authored `Experts/<strategy_id>.mq5` (missing →
`SourceArtifactMissingError`), re-verifies the copied kernel hash pins
(`generation._verify_kernel_integrity`, reused), then calls
`ctx.deps.compile_fn(mq5_path)` → the produced `.ex5` (the real adapter stages under the
research tree, compiles via `rtb.tester.compile.compile_ea` UNCHANGED, copies the `.ex5` back,
and always cleans staging). On `CompileError` → `{status:"ok_false", ok:false, diagnostics:[...]}`
(findings as data — feedback for the operator). `CompileLaunchError` (environment/infrastructure fault) is RE-RAISED unchanged by the
pure verification flow, exactly as `run_generation_loop` treats it — it is not a candidate
defect. The MCP adapter, not this pure layer, converts it to the standard structured error
envelope. On success → `{status:"ok", ok:true, ex5_path:<path>, diagnostics:[]}`; the
`.ex5` now sits in the workspace for `run_smoke`/`run_semantic`/`freeze_and_mint`.

### 2. `run_static_checks(design_id) -> {status, passed, findings}`

Pure, always-testable (no `VerificationDeps` effect). Reads the authored source and runs the
Slice-2 `rtb.flow.staticcheck.run_static_checks(source, design)` (the module function; the
domain wrapper is named `verify_static` to avoid shadowing). Returns the `StaticCheckReport` as
data: `{passed, findings:[{code,severity,message,line}, ...]}`. Never raises for "the source
failed" — findings are feedback.

### 3. `run_smoke(design_id) -> {status, passed, trades, messages}`

Terminal-backed (gated real; faked). Requires the compiled `.ex5` present (`compile_project`
must have run) — missing → `CompiledArtifactMissingError`. Calls
`ctx.deps.smoke_fn(ex5_path)` → `SmokeReport`; returns `{passed, trades, messages}` (a short
sanity backtest; `passed` iff at least the required minimum trades). Feedback data.

### 4. `run_semantic(design_id) -> {status, outcome, example_verdicts, structural_violations, records_observed}`

Terminal-backed (gated real; faked). Requires the `.ex5` present. Runs a diagnostic-mode
backtest via `ctx.deps.diagnostic_backtest_fn(ex5_path)` → raw log text, then the Slice-3
pipeline: `parse_diagnostic_log(raw, expected_kernel_version=<from the workspace's copied
StrategyContext.mqh>)` → `extract_signal_evals` → `evaluate_semantics(design, signal_evals)`.
Returns the `SemanticEvaluation` verdict as data: overall `outcome`
(`VERIFIED`/`REFUTED`/`INCONCLUSIVE`/`NOT_APPLICABLE`), per-example verdicts, structural
violations, records observed. A `DiagnosticParseError` (a candidate defect — the generated code
emitted malformed `Signal_Log` evidence) is mapped by the adapter to a structured error result,
never crossing the boundary raw.

### 5. `freeze_and_mint(design_id, campaign_id, candidate_id, generation, complexity_score) -> {status, ...}` — the closing tool

Terminal-backed (its semantic re-run uses `diagnostic_backtest_fn`; faked in tests). THE gate.
Exact sequence — every branch before the mint is fail-closed, and the mint is 4a's sole
sanctioned atomic writer:

1. **Load + bind the frozen design.** `record = StrategyDesignRepository(conn).get(design_id)`;
   require it exists and `record.status == 'DRAFTED'` — else `DesignNotDraftedError` (absent,
   `GENERATED`, or `GENERATION_FAILED`), **mint nothing**. Reconstruct
   `design = StrategyDesign.model_validate_json(record.design_json)` — the exact frozen design
   `mint_generated_candidate` will re-bind against (`design_json == design.model_dump_json()`).
2. **Require the authored source + compiled artifact.** Resolve
   `mq5_path = design_root/Experts/<strategy_id>.mq5` (missing → `SourceArtifactMissingError`)
   and `ex5_path = mq5_path.with_suffix(".ex5")` (missing → `CompiledArtifactMissingError`).
   `freeze_and_mint` does NOT re-compile — the `.ex5`'s presence is the compile evidence, and
   re-compiling would re-enter the research terminal tree needlessly (compile stays a separate,
   operator-driven step). It also re-verifies the kernel hash pins over the workspace copy
   before hashing (`_verify_kernel_integrity`) — a drifted/tampered kernel copy fails closed.
3. **Authoritative static re-run.** `report = run_static_checks(source, design)`. If
   `not report.passed` → **mint nothing**; return `{status:"rejected", stage:"static",
   findings:[...]}`. Never trusts a prior `run_static_checks` tool call — re-reads the CURRENT
   authored source and re-derives the verdict.
4. **Authoritative semantic re-run.** `raw = ctx.deps.diagnostic_backtest_fn(ex5_path)`;
   `records = parse_diagnostic_log(raw, expected_kernel_version=...)`;
   `evaluation = evaluate_semantics(design, extract_signal_evals(records))`. If
   `evaluation.outcome in {REFUTED, INCONCLUSIVE}` → **mint nothing**; return
   `{status:"rejected", stage:"semantic", outcome, example_verdicts, structural_violations}`.
   A `DiagnosticParseError` propagates (adapter → error result); **mint nothing**. Only
   `VERIFIED`/`NOT_APPLICABLE` proceed. (Per the locked decision the authoritative re-run is
   static + semantic; smoke stays advisory triage — see Open Questions.)
5. **Hash the `.ex5` (streamed, bounded).** Compute `code_sha256` over the `.ex5` bytes with
   the freeze gate's discipline — stat-before-open, streamed 64 KiB chunks, size-bounded with a
   cumulative-byte TOCTOU guard, reusing/mirroring `rtb.campaign.manifest.hash_ea_source` +
   `validate_code_sha256` (64-char lowercase hex). The whole binary is never held in memory.
6. **Build a minimal `GENERATED` `GenerationResult`.** `mint_generated_candidate` consumes only
   `generation_result.kind`, so synthesize
   `GenerationResult(kind=GENERATED, project_dir=design_root, attempts=1, repairs={}, ex5_path=ex5_path, failed_stage=None, feedback_history=())`.
7. **Resolve campaign + usage.** `campaign = CampaignRepository(conn).get(campaign_id)`;
   `usage = ctx.usage_fn(campaign, design)`.
8. **Mint via the sanctioned writer (atomic).**
   `mint_generated_candidate(conn, campaign=campaign, design=design, design_id=design_id,
   candidate_id=candidate_id, generation=generation, complexity_score=complexity_score,
   code_sha256=code_sha256, usage=usage, now_utc=ctx.now_fn(), generation_result=result,
   reason="generation:minted")`. 4a guarantees ONE atomic transaction (candidate create +
   `IDEA→GENERATED` CAS + `transition_log` append + `strategy_designs` finalize). On success →
   `{status:"minted", design_id, candidate_id, code_sha256, candidate_state:"GENERATED"}`.
   `StrategyDesignBindingError`/`CampaignClosedError`/`CampaignLimitExceededError`/
   `StaleCandidateStateError`/`OOSWriteOnceViolationError`/`InvalidCandidateStateError`
   propagate unchanged from the writer — each rolls back the whole unit; **mint nothing**.

**Every mint-nothing branch leaves the design `DRAFTED`** so the operator can fix the source
(via 4b-i `write_project_file`, still allowed while `DRAFTED`) and re-freeze. `freeze_and_mint`
does NOT auto-finalize `GENERATION_FAILED` on a rejection — that keeps the interactive-authoring
lifecycle open. `record_generation_failure` is available as an explicit, separate abandon action
(see Open Questions), never fired implicitly by a rejection.

**No second candidate-write path.** `freeze_and_mint` composes 4a's `mint_generated_candidate`
verbatim — it issues no `candidates`/`transition_log`/`strategy_designs` SQL of its own. The
mint remains the single sanctioned writer; 4b-ii only orchestrates the authoritative
pre-checks + hash in front of it.

## Typed errors — new `rtb.flow.errors` additions (verification branch)

A fifth sibling branch off `FlowError`, alongside `DesignValidationError`,
`GenerationError`/`DiagnosticParseError`, `MintingError`, and `AuthoringError`:

- `VerificationError(FlowError)` — base.
- `DesignNotFoundError(VerificationError)` — no `strategy_designs` row for `design_id` (verify
  tools + freeze).
- `DesignNotDraftedError(VerificationError)` — `freeze_and_mint` against a non-`DRAFTED`
  (absent/`GENERATED`/`GENERATION_FAILED`) design.
- `SourceArtifactMissingError(VerificationError)` — the authored `Experts/<strategy_id>.mq5` is
  absent (compile/static/freeze).
- `CompiledArtifactMissingError(VerificationError)` — the `.ex5` is absent (smoke/semantic/freeze).

`StaticCheckReport`/`SemanticEvaluation`/`SmokeReport`/`CompileError` diagnostics are DATA, not
exceptions (verify tools return them). `WorkspacePathError` (a slug/containment escape) reuses
4b-i's `rtb.flow.errors.WorkspacePathError`. `DiagnosticParseError`,
`KernelIntegrityError`, and every `MintingError`/`rtb.campaign.errors`/`rtb.storage.errors`
type propagate unchanged from the composed calls. The MCP adapter maps every
`FlowError`/`pydantic.ValidationError`/`KeyError`(missing arg)/`OSError`/`ValueError` to a
structured `{"status":"error","error":"<Type>","message":"..."}` result — no raw exception ever
crosses the tool boundary, no partial success is ever returned (identical discipline to
`rtb.mcp.authoring`).

## File / module layout

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/permissions/capabilities.py` | Modify | `VERIFY_STRATEGY` + `MINT_CANDIDATE`; `_GENERATION_VERIFICATION_CAPABILITIES`; `MODE_CAPABILITIES[RESEARCH]` grant. AUDIT_READONLY untouched |
| `backend/src/rtb/flow/verification.py` | Create | `VerificationWorkspace`, `VerificationDeps`, `verify_compile`/`verify_static`/`verify_smoke`/`verify_semantic`, `freeze_and_mint`, `.ex5` streamed hash, path resolution — pure, no `mcp`, no clock |
| `backend/src/rtb/flow/errors.py` | Modify | `VerificationError` + `DesignNotFoundError`/`DesignNotDraftedError`/`SourceArtifactMissingError`/`CompiledArtifactMissingError` |
| `backend/src/rtb/flow/__init__.py` | Modify | Re-export the new verification public names |
| `backend/src/rtb/mcp/verification.py` | Create | `VerificationContext`, `build_verify_tool_definitions`/`build_mint_tool_definitions`, five schemas + handler closures, FlowError→TextContent mapping |
| `backend/src/rtb/mcp/server.py` | Modify | `verification_context` param; route `VERIFY_STRATEGY`/`MINT_CANDIDATE`; fail-closed `VerificationContextMissingError` |
| `backend/tests/test_flow_verification.py` | Create | Pure verify functions + freeze success/fail paths + authoritative-revalidation + determinism (always runs; no `mcp`) |
| `backend/tests/test_permissions.py` | Modify | New-caps research-only + audit_readonly-excluded; scan-stays-green over the new modules |
| `backend/tests/test_mcp_verification.py` | Create | MCP wiring: registration, injection fail-closed, dispatch routing, MT5-proxy-untouched (gated like `test_mcp_server.py`) |
| `backend/tests/test_mcp_server.py` | Modify | Extend `known_tool_names`; no-generic-dispatch scan stays green over `rtb.mcp.verification` |
| `backend/tests/test_flow_verification_live.py` | Create | ONE `@pytest.mark.real_terminal` e2e (present, SKIPPED) driving compile→static→smoke→semantic→freeze against a real research terminal |

**No `rtb.storage.schema` edit. No migration. No candidate-state enum change.** 4b-ii reuses
4a's `strategy_designs` + `mint_generated_candidate` + migration 015 verbatim.

## The gated `@real_terminal` e2e (present, skipped)

`test_flow_verification_live.py` mirrors `test_flow_generation_live.py`'s discipline EXACTLY:
`@pytest.mark.real_terminal` (deselected by `addopts = "-m 'not mt5live and not real_terminal'"`)
PLUS a runtime `RTB_FLOW_E2E_OPT_IN=1` gate — every guard degrades to a clean `pytest.skip()`,
never a spurious failure. When actually run it `approve()`s the real `research_01` target,
constructs `VerificationDeps` from `make_real_compile_fn`/`make_real_smoke_fn`/
`make_real_diagnostic_fn` (UNCHANGED adapters), registers a minimal known-good design (4a
`draft` + `scaffold_project`), writes a fixed known-good `.mq5`, then drives
`compile_project → run_static_checks → run_smoke → run_semantic → freeze_and_mint` and asserts a
`GENERATED` candidate is minted and the `strategy_designs` row is `GENERATED` + `candidate_id`
bound. It stays SKIPPED on an ordinary `pytest` run.

## Sub-slicing (>800 lines — split along the verify/mint seam)

Anticipated size (five tools' domain + adapter + a large freeze fail-path matrix + gated e2e)
exceeds ~800 authored src+test lines. Split along the existing capability seam:

- **4b-ii-a (verify surface, self-contained):** `VERIFY_STRATEGY` capability, `rtb.flow.verification`'s
  `VerificationWorkspace`/`VerificationDeps`/`verify_compile`/`verify_static`/`verify_smoke`/
  `verify_semantic` + the verify typed errors, `rtb.mcp.verification`'s
  `VerificationContext` + `build_verify_tool_definitions` + `verification_context` server seam
  for `VERIFY_STRATEGY`, `test_flow_verification.py` (verify half) + `test_mcp_verification.py`
  (verify half) + `test_permissions.py` (VERIFY_STRATEGY).
- **4b-ii-b (freeze/mint, depends on 4b-ii-a):** `MINT_CANDIDATE` capability, `freeze_and_mint`
  + its `.ex5` hash + `usage_fn` seam, `build_mint_tool_definitions` + the `MINT_CANDIDATE`
  server-seam route, the freeze success/fail-path tests, `test_permissions.py`
  (MINT_CANDIDATE), and the gated e2e.

## Threat matrix (verify/mint surface only)

| Boundary | Threat | Control |
|---|---|---|
| `design_id` → workspace | Path traversal / escape | safe-slug re-check + `os.path.realpath` + `is_relative_to(workspace_root)`, reusing 4b-i's discipline |
| `compile_project`/smoke/semantic | Generated code runs on a live/audit terminal | injected `VerificationDeps` fns; real adapters bind an `approve()`d research-only `ApprovedTarget`; staging confined + `_safe_rmtree`-guarded (adapters UNCHANGED); `CompileLaunchError` re-raised, never a candidate defect |
| `.ex5` hashing | Unbounded read / TOCTOU growth | stat-before-open, streamed 64 KiB chunks, size bound + cumulative-byte guard (`hash_ea_source` discipline) |
| `freeze_and_mint` | Minting on unverified/tampered code | authoritative static + semantic re-run (never trusts prior calls); kernel-hash re-verify; require `.ex5`; DRAFTED-only; `mint_generated_candidate` re-binds `design_json` exactly |
| `freeze_and_mint` | Second candidate-write path | composes 4a's sole sanctioned writer verbatim; issues no candidate SQL of its own; mint is one atomic transaction |
| Capability grant | Verify/mint on a read-only terminal | `VERIFY_STRATEGY`/`MINT_CANDIDATE` in `MODE_CAPABILITIES[RESEARCH]` only; single-factory `build_toolset`; `ToolSet` integrity check; fail-closed `VerificationContextMissingError` |
| MCP dispatch | Generic passthrough to `connection.api` | closed dict dispatch unchanged; handlers ignore the MT5 connection; explicit attribute access only |

`rtb.flow.verification` and `rtb.mcp.verification` contain zero forbidden trade literals — they
parse/compute/compile only; docstrings and tool descriptions describe "entry/exit logic" and
"research compile/backtest computation", never a literal trade call shape, so the whole-tree
source-scan stays green.

## Test plan

**Permission model** (`test_permissions.py`):
- `VERIFY_STRATEGY` + `MINT_CANDIDATE` present; `_FORBIDDEN_NAME_PATTERN` matches neither name
  nor value (`TestNoTradeCapabilityExists` is automatic).
- both in `MODE_CAPABILITIES[RESEARCH]`; neither in `MODE_CAPABILITIES[AUDIT_READONLY]`;
  audit_readonly stays exactly the three reads.
- `build_toolset(research).has(...)` True for both; `build_toolset(audit_readonly)` False.
- whole-tree scan green over `rtb.flow.verification` + `rtb.mcp.verification` (explicit
  no-forbidden-symbol assertion mirroring `TestApiModuleCoveredByStructuralScan`).

**Pure verify functions** (`test_flow_verification.py`, always runs; fake `VerificationDeps`):
- `verify_compile`: fake `compile_fn` writes a fake `.ex5` → `{ok:true, ex5_path}`; a fake
  raising `CompileError` → `{ok:false, diagnostics}`; `CompileLaunchError` re-raised.
- `verify_static`: authored green source → `passed:true`; a source with a `TRADE_BYPASS`/missing
  reserved input → `passed:false` + the expected findings (data, no raise).
- `verify_smoke`: `.ex5` present + fake smoke → `{passed, trades, messages}`; missing `.ex5` →
  `CompiledArtifactMissingError`.
- `verify_semantic`: `.ex5` present + fake diagnostic log → `evaluate_semantics` verdict;
  malformed log → `DiagnosticParseError`; missing `.ex5` → `CompiledArtifactMissingError`.
- missing design row → `DesignNotFoundError`; missing source → `SourceArtifactMissingError`.

**Freeze success** (`test_flow_verification.py`): DRAFTED design + green authored source +
present `.ex5` + fake diagnostic log yielding `VERIFIED`/`NOT_APPLICABLE` → `freeze_and_mint`
mints a `GENERATED` candidate bound to the design; `strategy_designs` row → `GENERATED` +
`candidate_id` + `code_sha256`; one `transition_log` `IDEA→GENERATED` row.

**Freeze fail-paths mint nothing** (each: assert no `candidates` row created, design stays
`DRAFTED`): static FAIL; semantic `REFUTED`; semantic `INCONCLUSIVE`; `DiagnosticParseError`;
missing `.ex5`; missing source; non-`DRAFTED`/absent design; campaign not `ACTIVE`
(`CampaignClosedError` from the writer); limit exceeded (`CampaignLimitExceededError`).

**Authoritative-revalidation proven** (`test_flow_verification.py`): after a `verify_static`
tool call reports `passed:true`, mutate the authored source to a failing one (via the workspace,
as `write_project_file` would), then `freeze_and_mint` → re-runs static, catches the failure,
mints nothing. Symmetric proof for semantic (swap the fake diagnostic log to a `REFUTED`-shaped
one between `run_semantic` and freeze). Proves freeze never trusts a prior tool call.

**Determinism** (`test_flow_verification.py`): fixed `now_fn` + fixed ids + fixed `.ex5` bytes →
identical `strategy_designs`/`candidates`/`transition_log` rows and identical `code_sha256`
across repeated runs.

**MCP wiring** (`test_mcp_verification.py`, gated like `test_mcp_server.py`):
- research server WITH `verification_context` registers exactly `{read_account, read_history,
  read_market, compile, backtest, optimize, register_strategy_design, list_project_files,
  read_project_file, write_project_file, compile_project, run_static_checks, run_smoke,
  run_semantic, freeze_and_mint}`.
- research server granting `VERIFY_STRATEGY`/`MINT_CANDIDATE` but constructed WITHOUT
  `verification_context` → fail-closed `VerificationContextMissingError` at construction.
- audit_readonly server registers no verify/mint tool.
- `dispatch("freeze_and_mint", {...})` routes to the flow function; a rejection yields the
  structured `{status:"rejected"|"error", ...}` result, never a raw exception.
- verify/mint handlers make ZERO calls on the MT5 connection (`_CallCountingMT5Spy`), proving
  they never touch `ReadOnlyMT5Proxy`.
- `TestNoGenericDispatchEntryPoint` updated to include the five names; the no-getattr scan over
  `rtb.mcp` stays green over `rtb.mcp.verification`.

### Definition of Green

- `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` fully
  green (all 4b-ii pure + permission tests, zero regressions across Slices 1–4b-i and the
  candidate/campaign suites); AND the full suite green with `mcp` present (`test_mcp_server.py`
  + `test_mcp_verification.py` included).
- **Migrations untouched**: `rtb.storage.schema` unchanged; all 001–015 golden hashes intact;
  `user_version` unchanged; no new migration.
- `ruff check` clean under `target-version = "py314"`.
- Whole-tree source-scan (`test_permissions.py`) green over `rtb.flow.verification` +
  `rtb.mcp.verification`; **no-trade-`Capability` gate green** (`TestNoTradeCapabilityExists`).
- `rtb.mcp` no-generic-dispatch scan green over the new adapter module.

## Open Questions

- [ ] **Two capabilities vs one `VERIFY_STRATEGY`.** This design splits verify (4 tools) from
      mint (1 tool) on the read/compute-vs-candidate-write trust boundary. Confirm two
      capabilities (recommendation: yes — mint is a distinct trust tier, consistent with the
      COMPILE/BACKTEST/OPTIMIZE separation principle) vs. one cohesive cap covering all five.
- [ ] **`usage_fn` seam vs operator-supplied counters.** `freeze_and_mint` builds
      `CampaignUsage` via an injected `usage_fn` (deterministic, fakeable) rather than making
      the operator hand-craft six usage counters. Confirm (recommendation: injected seam) vs.
      pushing the counters onto the tool arguments (more operator surface, duplicates driver
      logic).
- [ ] **Rejection lifecycle: stay `DRAFTED` vs auto-finalize `GENERATION_FAILED`.** This design
      leaves a rejected design `DRAFTED` (re-authorable), and never fires
      `record_generation_failure` implicitly. Confirm (recommendation: keep it re-authorable;
      offer an explicit separate abandon action) vs. auto-finalizing FAILED on first rejection
      (harsh — a FAILED row is terminal/write-once, forcing a new `design_id` to retry).
- [ ] **Re-gate smoke at freeze?** The locked decision restricts the authoritative re-run to
      static + semantic; `run_smoke` stays advisory triage. Confirm smoke is NOT a freeze gate
      (recommendation: honour the locked decision — smoke is triage, static+semantic are the
      GENERATED-worthiness gate) vs. also requiring a green smoke at freeze.
- [ ] **Re-compile at freeze?** `freeze_and_mint` requires the `.ex5` present (compile
      evidence) and does not re-compile. Confirm (recommendation: no re-compile — the `.ex5`
      binding + `code_sha256` freeze the artifact; re-entering the terminal tree is
      unnecessary) vs. an authoritative re-compile (would make freeze terminal-write-heavy).
- [ ] **`.ex5` hash: reuse `hash_ea_source` vs a dedicated `_hash_ex5`.** `hash_ea_source` is
      source-named and bounded at 10 MiB. Confirm reusing it on the `.ex5` bytes vs. a dedicated
      sibling with a binary-appropriate bound (recommendation: a thin `_hash_ex5` mirroring its
      streaming+bound discipline, so the source-file-size semantics don't leak onto a binary).
- [ ] **Verify tools on a finalized design.** Verify tools require the row to exist but not to
      be `DRAFTED`, allowing forensic re-verification of a `GENERATED` design. Confirm
      (recommendation: allow — they are non-mutating) vs. coupling them to `DRAFTED` like the
      authoring writes.
- [ ] **`expected_kernel_version` source at freeze/semantic.** Read from the workspace's copied
      `Include/RTB/StrategyContext.mqh` (what the `.ex5` embeds) vs. `kernel_root` (source of
      truth). They are hash-pinned equal; recommendation: read the workspace copy (what was
      actually compiled), with the kernel-hash re-verify guaranteeing equality.
