# Proposal — RTB-Flow generation front (`IDEA -> GENERATED`)

> Status: DECISIONS LOCKED. Building Slice 1 under SDD.
> Branch: `feat/rtb-flow-generation-front`.
>
> **Resolved decisions (2026-07-24):**
> 1. **State-machine modeling → SEPARATE generation lifecycle.** The
>    generation front gets its own `strategy_designs` table/state machine
>    with its own bounded loop; it mints a candidate that reaches
>    `GENERATED` via a single sanctioned writer. The candidate chain
>    (migrations 001-014) stays byte-identical — NO new candidate states,
>    NO edit to any golden-pinned migration.
> 2. **First build slice → SLICE 1 ONLY** (contract + audited kernel,
>    fully deterministic, NO LLM codegen). Slices 2-5 follow later.

## Why

The research factory (System A) is built and unit-tested from `GENERATED`
onward (Phases 2-9), but the very first edge — turning an idea into a
runnable, parameterised MQL5 strategy — was deliberately deferred. Today a
candidate is born at `IDEA`; the orchestrator driver only accepts entry
from `GENERATED` and requires the caller to hand it a finished `.mq5`.
Nothing produces that `.mq5`. This change designs and builds the missing
front: **structured params + free-form natural-language logic → auditable
design contract → complete MQL5 project → compile + static + semantic +
smoke verification → a frozen `GENERATED` candidate** the existing
pipeline consumes unchanged.

## Source proposal (external) — the good ideas we keep

The user supplied a well-researched proposal ("double representation").
Its load-bearing ideas, which we adopt:

- **Not DSL-vs-free-code, but both.** An open, structured *design
  contract* (intent + parameters + acceptance examples) bound to an
  *open MQL5 project* (full language available), plus independent
  *verification evidence* that the code matches the design.
- **Audited kernel + free logic.** Sensitive, repeated concerns (magic
  number, own-position filtering, risk sizing, lot normalization, error
  handling, logging, bar counting, handle lifecycle, input contract) come
  from an audited MQL5 kernel; only the strategy-specific logic is
  generated freely.
- **Capability registry, not a whitelist.** The registry decides *what
  level of verification* a capability needs (audited / native / custom /
  sensitive), never *whether* it may be used. Sensitive capabilities
  (DLLs, `WebRequest`, external processes, credentials) are blocked by
  default as a *security* policy — this aligns with our safety invariant.
- **Bounded generate-and-repair loop** with hard attempt limits and a
  `GENERATION_FAILED` terminal outcome — never "retry forever".
- **Two separate loops.** A *technical-correction* loop (make the code
  implement the idea) may repair the same candidate; the *research* loop
  (does the idea work statistically) NEVER silently mutates a candidate —
  each variation is a new candidate. This directly protects against
  overfitting-by-editing, and matches our existing write-once evidence
  culture.
- **Semantic acceptance examples + traceability.** `acceptance_examples`
  and a `traceability.json` are the difference between "it compiles" and
  "there is evidence the code implements the request".

## Three hard constraints our codebase imposes (the external proposal is greenfield and omits these)

1. **The structural source-scan.** `test_permissions.py` forbids
   `order_send`, `order_check`, `positions_modify`, `Buy`, `Sell`,
   `order_calc_*` anywhere under `backend/src/rtb`. Generated MQL5 uses
   exactly these (`trade.Buy(`, `OrderSend`, ...). **Therefore the audited
   kernel `.mqh`, the templates, and every generated project MUST live
   OUTSIDE `backend/src/rtb/`** (proposed: `backend/mql5/` for the audited
   kernel/templates checked into the repo, and a gitignored
   `backend/var/generation/` workspace for per-candidate generated
   projects). The Python packages under `rtb` orchestrate, validate, and
   parse — they never contain MQL5 trade text as string literals.

2. **The candidate state machine is fixed and DB-hardened.** 12
   enumerable states, trigger-locked, golden-hash-pinned across migrations
   001-014; `candidates_insert_must_be_initial_state` forces insert at
   `IDEA`. The external proposal inserts seven new pre-`GENERATED` states
   (`REQUEST_NORMALIZED` ... `SEMANTIC_CHECKS_PASSED`) INTO this machine.
   That would be a heavy, risky rewrite of the most safety-critical,
   append-only core. **Recommendation: do NOT inflate the candidate
   machine.** Model the generation front as its OWN lifecycle (a separate
   `strategy_designs` / generation-job table with its own states and its
   own bounded loop) that TERMINATES by minting a candidate which reaches
   `GENERATED` through a single sanctioned writer — mirroring how each
   robustness gate is the sole writer of its own state. The candidate
   chain (001-014) stays byte-identical. The proposal's
   compile/static/semantic/smoke stages become the generation lifecycle's
   internal states, not candidate states; our existing candidate
   `COMPILED`/`SMOKE_TEST_PASSED` states remain the pipeline's own later
   sanity edges, unchanged.

3. **MCP tools are mode-derived and trade-free.** New generation/
   development/verification MCP tools are all research-side and read/
   compute/compile only — none place orders. They must be registered
   through the same `build_toolset(cfg)` factory discipline (research mode
   only) and covered by the whole-tree source-scan, exactly like every
   prior package.

## Recommended adapted architecture

```
[ strategy_request.yaml ]  structured params + free-form `logic:` prose
        │  (Claude Code, via MCP design tools — LLM confined to this edge)
        ▼
[ StrategyDesign ]  typed intent contract: signals, risk, parameters
        │           (optimizable ranges), acceptance_examples, assumptions
        │  validate_strategy_design (deterministic contract validator)
        ▼
[ MQL5 project ]  audited kernel (.mqh, outside src/rtb) + freely
        │          generated logic; inputs match params.json names
        │  bounded generate-and-repair loop:
        │    structural → compile (metaeditor) → static → semantic → smoke
        ▼
[ GENERATED candidate ]  .mq5/.ex5 + params_json + design + traceability
        │                minted via the single sanctioned writer
        ▼
[ existing pipeline, untouched ]  BACKTESTED → ... → APPROVED_FOR_DEMO
```

Key integration invariant we must not break: the design's optimizable
`parameters` become named MQL5 `input`s AND the candidate's `params_json`,
so the existing optimization (9b) and sensitivity (Phase 5) engines can
perturb them. The generator emits `input` declarations whose names match
`params.json` exactly; a static check enforces this.

Determinism boundary: the LLM (Claude Code) operates ONLY on
`request → design` and `design → code/repair`. Everything from
`GENERATED` onward is the existing deterministic, seed-pinned, golden-
hashed evidence chain. The non-deterministic front is fully contained
before the frozen candidate; the research factory stays "unattended and
deterministic" from `GENERATED` on.

## Proposed slicing into SDD sub-changes (this is a program, not one change)

- **Slice 1 — Contract + audited kernel (foundation).** The typed
  schemas (`StrategyRequest`, `StrategyDesign`, `ParameterDefinition`,
  `CapabilityDefinition`, `AcceptanceExample`, `TraceabilityEntry`) as
  pydantic models; the deterministic contract validator (validation A:
  required fields, contradictions e.g. fixed-lot vs fixed-cash-risk,
  bounded/positive parameter ranges, defaults-inside-range); the audited
  MQL5 kernel `.mqh` set under `backend/mql5/` (magic number, own-position
  filtering, risk sizing, lot normalization, error handling, logging, new-
  bar gate, input contract, diagnostic mode). NO LLM codegen yet. This is
  the safe, high-value, fully-deterministic base and the natural first
  build.
- **Slice 2 — Open MQL5 generation + repair loop.** Project scaffolding,
  the bounded generate→compile→static→semantic→smoke loop, the
  MetaEditor compile boundary (reuse `rtb.tester.compile`), the static
  validator (validation B), and the `GENERATION_FAILED` outcome.
- **Slice 3 — Semantic verification + traceability.** Diagnostic-mode log
  parsing, the design↔code comparator against `acceptance_examples`,
  anti-lookahead / own-position / risk semantic tests, `traceability.json`.
- **Slice 4 — MCP tool surface + candidate minting.** The design/dev/
  verify/close MCP tools (research mode only), the sanctioned
  generation-job → `GENERATED` candidate writer, and the parameter-policy
  engine (AgentQuant lesson: bounded canonical ranges, combination cap).
- **Slice 5 — Generation memory.** Tried ideas, used components, rejected
  candidates, explored parameter spaces (dedup / anti-repeat).

Slices 4-5 are later; the first buildable, reviewable unit is Slice 1.

## Open decisions (need the user before design/apply)

1. **State-machine modeling** — separate generation lifecycle that mints a
   `GENERATED` candidate (RECOMMENDED; keeps migrations 001-014 byte-
   identical) vs. inserting the seven new states into the hardened
   candidate machine (heavy migration, touches the safety core).
2. **First build slice scope** — build Slice 1 (contract + audited kernel,
   fully deterministic, no LLM codegen) first (RECOMMENDED) vs. a wider
   first cut.

Assumed (correct if unchallenged): the generation LLM IS Claude Code
driving MCP tools (as the external proposal designs), not a separate
in-process LLM-API service; the repo adds no ambient LLM dependency.

## Open tensions (deferred to the codegen/verification slices, 2-3)

Recorded now so we decide them with eyes open when we reach Slices 2-3.
Neither affects Slice 1 (contract + validator + kernel), which is correct
under either resolution.

1. **"Fully open MQL5" vs. "semantic verifier proves fidelity" —
   inherent tension.** Arbitrary MQL5 cannot be semantically verified in
   general. `acceptance_examples` credibly cover simple closed-bar
   indicator conditions (e.g. `RSI(14) < 30 AND close[1] > EMA(14)[1]`);
   they degrade to spot-checks for stateful/event-driven/multi-symbol/
   `iCustom` logic. Position: treat the open-ended vision as the north
   star, but build v1 semantic verification honestly narrow (the
   verifiable subset) and widen it only as the verifier can back it. The
   external proposal presents semantic verification as closing the
   design↔code gap; it narrows it, never closes it.

2. **"Automatic generation" means Claude-Code-ASSISTED, not lights-out.**
   Generation is an LLM-in-the-loop authoring step (non-deterministic,
   interactive) that PRODUCES a frozen candidate. System A stays
   "unattended and deterministic" only FROM `GENERATED` onward. Set
   expectations accordingly: not a push-button generator that emits
   strategies with no human idea/guidance.
```
