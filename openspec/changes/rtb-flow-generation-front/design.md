# Design — RTB-Flow generation front, Slice 1 (contract + audited kernel)

> Scope: Slice 1 ONLY (see proposal.md). Fully deterministic: typed contract,
> pure validator, audited MQL5 kernel interfaces. NO LLM codegen, no compile
> loop, no MCP tools, no DB migration, no candidate-machine change.

## Technical Approach

Add a new pure Python package `rtb.flow` (pydantic v2 models + a pure,
no-IO contract validator with a typed error hierarchy mirroring
`rtb.campaign.errors`) and an audited MQL5 kernel under `backend/mql5/kernel/`
— deliberately OUTSIDE `backend/src/rtb/` because the kernel legitimately
contains trade symbols (`trade.Buy(` …) that the structural source-scan in
`backend/tests/test_permissions.py` forbids anywhere under `src/rtb`. Slice 2
stitches generated logic onto this kernel; Slice 1 freezes the contracts both
sides rely on.

## File Layout

| File | Action | Description |
|------|--------|-------------|
| `backend/src/rtb/flow/__init__.py` | Create | Public re-exports (`StrategyRequest`, `StrategyDesign`, `validate_strategy_design`, errors) |
| `backend/src/rtb/flow/models.py` | Create | All pydantic v2 models (below) |
| `backend/src/rtb/flow/validator.py` | Create | `validate_strategy_design(design) -> None` — pure, deterministic |
| `backend/src/rtb/flow/errors.py` | Create | Typed error hierarchy |
| `backend/mql5/kernel/StrategyContext.mqh` | Create (apply task) | Context struct, init, new-bar gate, kernel version |
| `backend/mql5/kernel/PositionOwnership.mqh` | Create (apply task) | Own-magic + own-symbol position filtering |
| `backend/mql5/kernel/RiskSizing.mqh` | Create (apply task) | fixed-cash-risk → normalized/clamped lot |
| `backend/mql5/kernel/TradeManagement.mqh` | Create (apply task) | Magic-enforced open/close wrappers (trade symbols live HERE, outside src/rtb) |
| `backend/mql5/kernel/SignalLogger.mqh` | Create (apply task) | Diagnostic-mode structured logging (Slice-3 semantic evidence) |
| `backend/tests/test_flow_models.py` | Create | Model acceptance/rejection tests |
| `backend/tests/test_flow_validator.py` | Create | Validator rule + error-type tests |
| `backend/tests/test_flow_kernel_layout.py` | Create | Kernel-placement + trade-free-`rtb.flow` structural tests |

No file under `backend/src/rtb/campaign/`, `rtb/storage/` (migrations 001-014),
`rtb/permissions/`, or `rtb/mcp/` is touched.

## Models (`models.py`)

All models: `model_config = ConfigDict(extra="forbid", frozen=True)`,
`allow_inf_nan=False` (non-finite floats rejected — matches
`CampaignLimits.from_mapping()`'s finite-number discipline). Enums are
`StrEnum` (matches `Mode`, `CandidateState`).

- **Enums**: `Direction {long, short}`, `ParameterType {int, double}`,
  `PositionSizingMode {fixed_lot, fixed_cash_risk}`,
  `EvaluationTiming {closed_bar, tick}`, `CapabilityTier {audited, native,
  custom, sensitive}`.
- **`PositionSizing`**: `mode: PositionSizingMode`,
  `risk_per_trade: float | None` (cash), `fixed_lot: float | None`,
  `min_lot: float | None`, `max_lot: float | None`. Cross-field validator:
  `fixed_cash_risk` ⇒ `risk_per_trade > 0` required AND `fixed_lot is None`;
  `fixed_lot` ⇒ `fixed_lot > 0` required AND `risk_per_trade is None`;
  `min_lot <= max_lot` when both present (bounds are always allowed — they
  are clamps, not a second primary method).
- **`ExecutionSettings`**: `evaluate_on: EvaluationTiming`,
  `max_positions: int` (`ge=1`).
- **`StrategyRequest`**: `symbol: str` (nonempty), `timeframe: str`
  (validated against the MT5 timeframe token set `M1…MN1`),
  `directions: frozenset[Direction]` (nonempty), `reference_capital: float`
  (`gt=0`), `position_sizing: PositionSizing`, `execution: ExecutionSettings`,
  `logic: str` (nonempty free-form prose).
- **`ParameterDefinition`**: `name: str` (regex
  `^[A-Za-z_][A-Za-z0-9_]{0,62}$` — a legal MQL5 `input` identifier, because
  these names become MQL5 inputs AND `params_json` keys consumed by
  `rtb.optimization.grid` / the sensitivity gate), `type: ParameterType`,
  `default/minimum/maximum: int|float`, `step: int|float`, `optimizable: bool`.
  Field validator: `int`-typed ⇒ all four numbers integral.
- **`CapabilityDefinition`**: `name: str`, `tier: CapabilityTier`,
  `rationale: str`.
- **`AcceptanceExample`**: `example_id: str`, `given: str`, `expect: str`
  (prose in Slice 1; Slice 3 machine-checks them).
- **`TraceabilityEntry`**: `requirement: str`, `code_ref: str`,
  `evidence: str` (schema only in Slice 1; populated by Slice 3).
- **`StrategyDesign`**: `schema_version: Literal[1]`, `strategy_id: str`
  (slug regex `^[a-z0-9][a-z0-9_-]{2,63}$`), `market` (symbol+timeframe),
  `behavior: str`, `signals: SignalSpec {entry_description, exit_description}`,
  `risk: PositionSizing`, `execution: ExecutionSettings`,
  `required_capabilities: tuple[CapabilityDefinition, ...]`,
  `parameters: tuple[ParameterDefinition, ...]`,
  `assumptions: tuple[str, ...]`,
  `acceptance_examples: tuple[AcceptanceExample, ...]` (min length 1).

## Validator (`validator.py`) — rules and caps

`validate_strategy_design(design: StrategyDesign) -> None` — pure, no IO, no
clock, deterministic order (first violation wins, like
`first_violated_limit()`). Pydantic already guarantees shape; the validator
enforces SEMANTIC policy:

1. **Contradictions** (`ContradictionError`): sizing-mode contradiction is
   re-checked at design level (defense-in-depth over the model validator);
   `evaluate_on == tick` with prose examples referencing closed bars is NOT
   detected in Slice 1 (needs Slice 3 semantics) — documented non-goal.
2. **Bounds** (`ParameterBoundsError`): per parameter, `step > 0`,
   `minimum < maximum`, `minimum <= default <= maximum`, all finite.
3. **Redundancy** (`ParameterPolicyError`): duplicate names — compared
   case-insensitively (MQL5 is case-sensitive, but case-colliding inputs are
   a review hazard and forbidden); names colliding with kernel-reserved
   inputs (`InpMagicNumber`, `InpMaxPositions`, `InpRiskPerTrade`,
   `InpFixedLot`, `InpDiagnosticMode`); an `optimizable` parameter whose
   range yields exactly 1 value (unoptimizable range = redundant declaration).
4. **Caps** (`ParameterPolicyError`), module constants:
   - `MAX_PARAMETERS = 16` (total; generous but bounded — mirrors campaign
     `max_parameter_count` discipline without a DB read).
   - `MAX_OPTIMIZABLE_PARAMETERS = 8` — sensitivity (OAT) and walk-forward
     re-optimization cost grow with axis count; 8 keeps downstream Phase-5/9b
     engines tractable.
   - `MAX_TOTAL_GRID_COMBINATIONS = 10_000` — product over optimizable
     params of per-axis value counts (`floor((max-min)/step) + 1`, computed
     with `fractions.Fraction(str(x))` so float-step drift can't change the
     count nondeterministically). AgentQuant lesson: an unbounded search
     space is overfitting fuel. 10k = 100× `rtb.optimization.config.
     MAX_GRID_POINTS` (100), leaving headroom for MT5's own genetic
     optimizer while staying finite. Overflow-safe: counts multiplied as
     exact ints, short-circuit once the cap is exceeded.
5. **Capabilities** (`CapabilityPolicyError`): `tier == sensitive` rejected
   fail-closed (DLLs/WebRequest/external processes — security invariant);
   duplicate capability names rejected.

**Error taxonomy** (`errors.py`, mirrors `rtb.campaign.errors`): base
`FlowError(Exception)` → `DesignValidationError(FlowError)` →
`ContradictionError`, `ParameterBoundsError`, `ParameterPolicyError`,
`CapabilityPolicyError`. Pydantic `ValidationError` remains the
shape/type-layer error; the validator never raises it.

## Kernel public interface contract (authored at apply; interface frozen here)

Every generated EA (Slice 2) `#include`s all five kernel files and declares
exactly these reserved inputs plus one `input` per `ParameterDefinition`
(same names, `int`/`double` per `type`, defaults from `default`):

```
input long   InpMagicNumber;      // required, no default — minted per candidate
input int    InpMaxPositions;     // from ExecutionSettings.max_positions
input double InpRiskPerTrade;     // 0.0 unless mode == fixed_cash_risk
input double InpFixedLot;         // 0.0 unless mode == fixed_lot
input bool   InpDiagnosticMode;   // SignalLogger gate, default false
```

- `StrategyContext.mqh`: `#define RTB_KERNEL_VERSION "1.0.0"`;
  `struct SStrategyContext { long magic; string symbol; ENUM_TIMEFRAMES tf;
  int max_positions; bool diagnostic; }`;
  `bool Context_Init(SStrategyContext &ctx, ...)` (fail-closed: false on any
  invalid input); `bool Context_IsNewBar(SStrategyContext &ctx)` — closed-bar
  gate used when `evaluate_on == closed_bar`.
- `PositionOwnership.mqh`: `bool Ownership_IsOwn(const SStrategyContext &ctx,
  ulong ticket)` and `int Ownership_CountOwn(const SStrategyContext &ctx)` —
  a position is "own" iff `POSITION_MAGIC == ctx.magic` AND
  `POSITION_SYMBOL == ctx.symbol`. Generated logic MUST count/inspect
  positions only through these.
- `RiskSizing.mqh`: `double Risk_LotForCashRisk(const SStrategyContext &ctx,
  double cash_risk, double sl_distance_points, double design_min_lot = 0.0,
  double design_max_lot = 0.0)` — converts cash risk to volume via tick
  value, normalizes to `SYMBOL_VOLUME_STEP`, clamps to broker min/max AND
  the caller-supplied `design_min_lot`/`design_max_lot` (0.0 for either
  disables that particular design-level clamp; broker limits always
  apply); returns `0.0` fail-closed on any invalid/degenerate input, on a
  cash-risk-derived volume below the effective minimum, or when no
  step-aligned volume exists inside the effective bounds after clamping
  down to the effective maximum (caller must treat 0.0 as "do not
  trade").
- `TradeManagement.mqh`: `bool Trade_OpenLong/Trade_OpenShort(const
  SStrategyContext &ctx, double lot, double sl, double tp)`,
  `bool Trade_CloseOwn(const SStrategyContext &ctx, ulong ticket)` — the
  ONLY functions that touch `CTrade`; they set the magic from `ctx`
  unconditionally and refuse when `Ownership_CountOwn >= ctx.max_positions`.
- `SignalLogger.mqh`: `void Signal_Log(const SStrategyContext &ctx,
  string event, string payload)` — no-op unless `ctx.diagnostic`; emits one
  parseable `RTB|<version>|<event>|<payload>` line (Slice-3 evidence format).

Magic-number contract: minted per candidate by the (Slice-4) sanctioned
writer; Slice 1 only fixes that it is a caller-supplied `long` input the
kernel never defaults.

## Architecture Decisions

| Decision | Alternatives | Rationale |
|---|---|---|
| Kernel under `backend/mql5/kernel/`, not `src/rtb` | inline MQL5 strings in Python; allowlist scan exceptions | Source-scan stays absolute over `src/rtb`; no exception erosion of the safety invariant |
| Pure validator, policy separate from pydantic shape | fat pydantic validators only | Matches `first_violated_limit()` purity; policy caps are testable/ordered; pydantic stays shape-only |
| Caps as module constants (16/8/10k) | per-campaign config | Slice 1 has no DB; constants are overridable later via an explicit config object without schema change |
| `Fraction`-based grid counting | float arithmetic + epsilon | Deterministic count, no platform float drift — same determinism bar as seed-pinned engines |
| Reserved `Inp*` input namespace | free-form kernel inputs | Gives Slice 2's static validator a fixed collision set; validator enforces it today |

## Testing Strategy

| Test file | Proves |
|---|---|
| `test_flow_models.py` | Valid request/design round-trips; `extra="forbid"` rejects unknown fields; inf/NaN rejected; int-param integrality; sizing-mode contradictions rejected at model layer; frozen instances |
| `test_flow_validator.py` | Each rule fires with its exact typed error, first-violation-wins order; boundary cases (`default==min`, `default==max`, count exactly at each cap passes / cap+1 fails); Fraction counting vs float-drift case (e.g. min=0, max=0.3, step=0.1 → 4 values) |
| `test_flow_kernel_layout.py` | The five `.mqh` files exist under `backend/mql5/kernel/`; NO `.mq5`/`.mqh` exists anywhere under `backend/src/rtb/`; each kernel file contains `RTB_KERNEL_VERSION` |
| existing `test_permissions.py` | Whole-tree scan automatically covers `rtb/flow` (it walks all of `backend/src/rtb`) — no edit needed; run proves `rtb.flow` is trade-symbol-free |

Kernel functional verification (compile, behavior) is structurally impossible
under pytest; it lands in Slice 2 via the MetaEditor compile boundary
(`rtb.tester.compile`, reused unchanged).

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file
classification, or process-integration boundary in Slice 1. The validator is
pure (no IO); kernel files are static checked-in text; no process is spawned.

## Migration / Rollout

No migration. No DB change; migrations 001-014 stay byte-identical (asserted
by their existing golden-hash tests, which this slice must leave green).

## Definition of Green

- `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q`
  fully green, zero regressions (including migration golden hashes and the
  whole-tree source-scan now also covering `rtb.flow`).
- `ruff check` clean under `target-version = "py314"`.
- All five kernel `.mqh` files exist under `backend/mql5/kernel/` and nothing
  MQL5 exists under `backend/src/rtb/`.

## Open Questions

- [ ] Exact cash-risk→lot formula inputs (tick value vs. tick size per symbol
      class) — finalize during kernel authoring at apply; interface above is
      stable regardless.
- [ ] Whether `MAX_TOTAL_GRID_COMBINATIONS` should later read the campaign's
      own limits row (Slice 4 decision; constant is sufficient for Slice 1).
