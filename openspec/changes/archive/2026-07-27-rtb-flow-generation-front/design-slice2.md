# Design — RTB-Flow generation front, Slice 2 (open MQL5 generation + repair loop)

> Scope: Slice 2 ONLY (see proposal.md). Builds on the shipped Slice 1 contract
> (`rtb.flow` models/validator/errors) and the audited kernel under
> `backend/mql5/kernel/`. The codegen function is an INJECTED seam (the real
> Claude-Code generator is Slice 4). Semantic verification is Slice 3. No MCP
> tools, no `strategy_designs` table, no candidate-machine change; migrations
> 001-014 stay byte-identical.

## Technical Approach

Three deterministic, offline-testable pieces under `rtb.flow`:

1. **Scaffolding** (`generation.py`): a validated `StrategyDesign` + caller-
   supplied candidate id → a byte-deterministic, self-contained MQL5 project
   under the gitignored workspace `backend/var/generation/<candidate>/`.
2. **Bounded loop** (`generation.py` + `deps.py`): structural → compile →
   static → smoke, driven through a `GenerationDeps` injectable seam mirroring
   `TesterDeps` (`rtb.orchestrator.models`). Every external effect (codegen,
   MetaEditor compile, smoke backtest) is a `Callable` field; default pytest
   injects fakes; the two real adapters wrap `rtb.tester.compile.compile_ea`
   and `rtb.tester.backtest.run_backtest` unchanged and are exercised only by
   one gated `@real_terminal` test (unexecuted here).
3. **Static validator, validation B** (`staticcheck.py`): a PURE, no-IO
   analyzer of generated MQL5 TEXT returning a typed `StaticCheckReport` —
   findings are DATA (feedback for the repair loop), not exceptions.

## File Layout

| File | Action | Description |
|------|--------|-------------|
| `backend/src/rtb/flow/deps.py` | Create | `GenerationDeps` seam, fn type aliases, `GenerationLimits` |
| `backend/src/rtb/flow/generation.py` | Create | `scaffold_project()`, `run_generation_loop()`, result/stage/feedback types |
| `backend/src/rtb/flow/staticcheck.py` | Create | `run_static_checks()`, `StaticCheckReport`/`StaticFinding`/`StaticCheckCode` |
| `backend/src/rtb/flow/adapters.py` | Create | Real compile/smoke adapter factories (stage-into-terminal-tree + `compile_ea` / `run_backtest`+`parse_report`) |
| `backend/src/rtb/flow/errors.py` | Modify | Add `GenerationError` branch (below) |
| `backend/src/rtb/flow/__init__.py` | Modify | Re-export new public names |
| `backend/tests/fixtures/mql5/*.mq5` | Create | 1 good + ~9 deliberately-bad samples (outside the `src/rtb` scan root — safe to contain trade literals) |
| `backend/tests/test_flow_generation.py` | Create | Scaffolding determinism + loop tests (all fakes) |
| `backend/tests/test_flow_staticcheck.py` | Create | Fixture-driven validation-B tests + pattern-assembly self-test |
| `backend/tests/test_flow_generation_live.py` | Create | ONE gated `@pytest.mark.real_terminal` compile+smoke E2E, skip-guarded, unexecuted |

`.gitignore`: NO edit needed — `backend/var/` (line 51) already covers
`backend/var/generation/`. A test asserts the workspace root is under
`backend/var/` so the ignore keeps holding.

## Workspace Layout (deterministic)

```
backend/var/generation/<candidate>/
├── Experts/<strategy_id>.mq5        # generated source (quoted relative includes)
├── Include/RTB/*.mqh                # byte-identical COPIES of backend/mql5/kernel/*
├── params.json                      # {name: default} — the future candidate params_json
├── strategy_design.json             # canonical JSON dump of the StrategyDesign
└── manifest.json                    # ids, kernel version, per-file sha256, stage evidence, status
```

Decisions: kernel files are **copied** (self-contained project; staging into
the terminal tree is a plain directory copy; frozen evidence) and
**hash-pinned** — scaffold + every loop iteration re-verify each
`Include/RTB/*.mqh` sha256 against `backend/mql5/kernel/` and raise
`KernelIntegrityError` on drift, so the static validator may skip kernel files
entirely (their `CTrade` use is audited, never re-scanned). The generated
`.mq5` uses `#include "../Include/RTB/X.mqh"` (relative → resolves identically
in the workspace and after staging). No wall clock anywhere: same design +
candidate id ⇒ byte-identical workspace (manifest has hashes and counters,
never timestamps — matches the codebase's `now_fn`-is-caller-supplied rule by
needing no clock at all).

## Interfaces

```python
# deps.py
GenerateMq5Fn   = Callable[[StrategyDesign, tuple[StageFeedback, ...]], str]  # full .mq5 text
CompileProjectFn = Callable[[Path], Path]              # mq5 -> ex5; raises CompileError | CompileLaunchError
SmokeBacktestFn = Callable[[Path], SmokeReport]        # ex5 -> SmokeReport(passed, trades, messages)

@dataclass(frozen=True, slots=True)
class GenerationDeps:      # NO defaults — deliberate deviation from TesterDeps:
    generate_mq5_fn: GenerateMq5Fn      # nothing real exists until Slice 4
    compile_fn: CompileProjectFn        # real one needs an ApprovedTarget — cannot be a zero-arg default
    smoke_fn: SmokeBacktestFn

@dataclass(frozen=True, slots=True)
class GenerationLimits:    # ALL required, no silent defaults (SmokeConfig discipline)
    max_code_attempts: int      # global cap on codegen invocations, int >= 1
    max_compile_repairs: int    # int >= 0 (0 = first compile failure is terminal)
    max_static_repairs: int     # int >= 0
    max_smoke_repairs: int      # int >= 0
    # __post_init__ fail-closed: real int (never bool), NaN-proof — mirrors
    # RetryPolicy/SmokeConfig exactly.
```

```python
# generation.py
class GenerationStage(StrEnum): STRUCTURAL; COMPILE; STATIC; SMOKE
@dataclass(frozen=True, slots=True)
class StageFeedback: stage: GenerationStage; attempt: int; messages: tuple[str, ...]
class GenerationOutcomeKind(StrEnum): GENERATED = "GENERATED"; GENERATION_FAILED = "GENERATION_FAILED"
@dataclass(frozen=True, slots=True)
class GenerationResult:
    kind: GenerationOutcomeKind
    project_dir: Path
    attempts: int                              # codegen invocations consumed
    repairs: Mapping[GenerationStage, int]
    ex5_path: Path | None                      # non-None iff kind == GENERATED
    failed_stage: GenerationStage | None       # non-None iff GENERATION_FAILED
    feedback_history: tuple[StageFeedback, ...]

def scaffold_project(design, candidate_id, *, workspace_root, kernel_root) -> Path
def run_generation_loop(design, candidate_id, deps, limits, *, workspace_root, kernel_root) -> GenerationResult
```

## Loop State Machine

```
attempt = 0; feedback = ()
while attempt < max_code_attempts:
    source = deps.generate_mq5_fn(design, feedback); attempt += 1
    STRUCTURAL: non-str/empty source, missing kernel includes, missing reserved-
        input declarations -> StageFeedback; continue (consumes global budget only)
    write Experts/<id>.mq5; re-verify kernel hashes
    COMPILE: deps.compile_fn
        CompileError        -> repair (cap max_compile_repairs) -> feedback; continue
        CompileLaunchError  -> RE-RAISED unchanged: environment fault, never a
                               candidate defect (compile.py taxonomy) — consumes
                               NO budget, never GENERATION_FAILED
    STATIC: run_static_checks(source, design)
        any fail-severity finding -> repair (cap max_static_repairs) -> feedback
                                     built from findings; continue
    SMOKE: deps.smoke_fn(ex5)
        not passed -> repair (cap max_smoke_repairs) -> feedback; continue
    SUCCESS: manifest status="generated" (+ ex5 sha256) -> GenerationResult(GENERATED)
any exhausted cap -> manifest status="failed" -> GenerationResult(GENERATION_FAILED,
    failed_stage=...)   # workspace kept for forensics; result object is the ONLY
                        # success signal — a failed workspace is never consumable
```

Stage order (structural→compile→static→smoke) follows the proposal; static
runs after compile because its text heuristics assume syntactically valid
code and MetaEditor is the authoritative syntax gate.

Errors (`errors.py`, new branch): `GenerationError(FlowError)` →
`GenerationConfigError` (bad limits/deps contract), `ProjectLayoutError`
(scaffold invariant broken), `KernelIntegrityError` (hash drift). Loop
exhaustion is a RESULT, never an exception.

## Static Validator (validation B) — check list

Scans ONLY the generated `Experts/<id>.mq5` text (kernel is hash-pinned,
excluded). Comment/string stripping runs first so findings key off code.

| Code | Severity | Check |
|---|---|---|
| `KERNEL_INCLUDE_MISSING` | fail | All five kernel `#include`s present, each at its EXACT canonical path (`../Include/RTB/<Name>.mqh`). A same-named file at any other path is not the audited kernel: MQL5 resolves a quoted include against the including file's own directory first, so a basename match would let a shadow copy satisfy this row while the hash pin (which covers only `Include/RTB/`) saw nothing |
| `RESERVED_INPUT_MISSING` / `INPUT_MISSING` / `INPUT_TYPE_MISMATCH` | fail | The 5 reserved `Inp*` inputs + one `input` per `ParameterDefinition`, exact names, `int`/`double` per `type` |
| `INPUT_EXTRA` | fail | Any `input` not in design ∪ reserved set (an undeclared axis escapes the optimization contract) |
| `TRADE_BYPASS` | fail | Any trade-like call site not in the kernel allowlist (`Trade_OpenLong`/`Trade_OpenShort`/`Trade_CloseOwn`/`Trade_ResultIsSuccess`): CTrade construction/method calls, `OrderSend`-family natives, position-mutation natives |
| `POSITION_BYPASS` | fail | Direct `PositionsTotal`/`PositionSelect*`/`PositionGet*` — own-position handling must use `Ownership_IsOwn`/`Ownership_CountOwn` |
| `NEWBAR_GATE_MISSING` | fail | `Context_IsNewBar` called when `design.execution.evaluate_on == closed_bar` |
| `EXTRA_INCLUDE` | fail | Any `#include` beyond the five kernel paths, quoted or angle-bracket. A generated project is ONE statically-analysed translation unit; a second file would reach the compiler unexamined. Reinforced structurally by `write_project_file`, which authors only `.mq5`. Fix-contract G4.2: the directive's POSITION is now located in `code_view` (string/char-literal content blanked, delimiters kept), not `comment_free_view`, so two ADJACENT string literals whose content merely spells `#include "..."` at the seam (e.g. `Print("#include " "../x.mqh");`) can no longer be mistaken for a real directive |
| `CONDITIONAL_COMPILATION` | fail | Any `#if`/`#ifdef`/`#ifndef`/`#elif`/`#else`/`#endif`. Conditional compilation splits the text this validator reads from the text the compiler builds: kernel `#include`s wrapped in `#if 0` satisfied the include contract while the compiler saw none of them. Resolving it means evaluating preprocessor conditions, so the vector is banned |
| `LINE_CONTINUATION` | fail | A backslash line-splice outside a string/comment. The preprocessor joins the lines before any line-oriented check reads them, which can split a forbidden identifier in half or carry a `#define` replacement onto an unread line. Fix-contract G4.3: the same ban now also catches a splice hiding INSIDE a `//` line comment — the preprocessor still joins the lines before recognising `//` at all, so the tokenizer preserves that one backslash instead of blanking it |
| `MACRO_UNSAFE_REPLACEMENT` | fail | An object-like `#define` whose replacement is not a numeric/string/char constant or a single identifier. A replacement carrying punctuation (`#define LP (`) is pasted back into a call site no call-shape pattern can match |
| `MACRO_FUNCTION_DEFINE` | fail | Any function-like `#define NAME(...)`. A regex cannot soundly expand one, so the vector is banned rather than approximated |
| `HANDLE_NOT_RELEASED` | fail | Indicator-handle creation with zero `IndicatorRelease(`. Keyed on a curated allowlist of handle-RETURNING constructors, not the generic `i[A-Z]\w+(` shape, which false-positived on every series-access native (`iClose`/`iTime`/...). Fix-contract G1.5 added `IndicatorCreate` to the allowlist (there is no MQL5 `...OnArray` variant to add alongside it) |
| `HANDLE_RELEASE_UNMATCHED` | warn | Creation/release COUNTS differ (per-handle pairing is heuristic at text level) |
| `COPYBUFFER_UNCHECKED` | fail | Statement-position bare `CopyBuffer(` (return value unused). Fix-contract G4.4: the argument list may now span multiple physical lines (a scoped `(?s:...)` group lets `.` match a newline only inside the parentheses) |
| `SECRET_LITERAL` | fail | Credential-shaped assignments (password/token/api[_-]?key/secret string literals) |
| `BLOCKED_CAPABILITY` | fail | `#import`, `WebRequest(`, `Socket*`, `File*` I/O, pipe/process natives — sensitive tier, fail-closed (safety invariant) |
| `PARAM_UNREFERENCED` | fail (optimizable) / warn (fixed) | A declared design input never read in the body — a dead optimization axis poisons Phase-5/9b engines |
| `SUSPICIOUS_WHITESPACE` | fail | Fix-contract G1.1, narrowed by F5 (judgment day round 2): `\f`/`\v`/a leading BOM/another Unicode space-or-format character sitting BEFORE, or INSIDE, a `#`-directive's own prefix — all are legal C-family preprocessor whitespace invisible to every `^[ \t]*#`-anchored pattern here. Normalized to a plain space (one-for-one, no offset shift) AFTER tokenizing, restricted to directive-candidate lines only, so a decorative invisible character inside a string literal or a comment (which `_tokenize` already reduces to plain ASCII independent of this pass) is never touched or failed on; the substitution is never silent for the directive case it does cover |
| `UNTERMINATED_LITERAL` | fail | Fix-contract G1.2: the tokenizer ended the file still inside a string/char literal or a block comment — everything from the opening delimiter to EOF was blanked into `code_view`, hiding the whole remainder of the file from every call-shape check |
| `MACRO_INCLUDE` | fail | Fix-contract G1.3: an `#include` operand that is neither a quoted path nor an angle-bracket path (e.g. `#include HELPER` where `HELPER` is `#define`d to a quoted path elsewhere) — a text scanner cannot resolve what the preprocessor will substitute, so the form is banned outright. Judgment day round 2 (F5): this code covers ONLY that "neither shape" case — an operand that DOES start like a quoted or angle-bracket path but never finds its closing delimiter is a different, malformed-operand defect and is never reported under this code (see `MALFORMED_INCLUDE_OPERAND`) |
| `MALFORMED_INCLUDE_OPERAND` | fail | F5 (WARNING, judgment day round 2): an `#include` operand that IS quoted- or angle-bracket-shaped but never finds its closing delimiter. An unterminated QUOTED operand raises no finding under this code at all — `_tokenize` can only fail to close that quote when the file ends still inside it, which `UNTERMINATED_LITERAL` already reports, so a second finding here would just misdescribe the same defect. An unterminated ANGLE-BRACKET operand (`<`/`>` are ordinary code characters to `_tokenize`, never a string-state trigger) is a genuinely distinct defect and IS reported under this code |
| `TELEMETRY_FORGERY` | fail | Fix-contract G2.1, hardened by F1 (CRITICAL, judgment day round 2): the `RTB|<version>|<event>|<payload>` diagnostic marker (`SignalLogger.mqh`'s `Signal_Log`) is produced by the audited kernel alone. The original single-literal-adjacency check was defeated by MQL5's runtime `+` string concatenation (`"RTB" + "|1.2.0|..."`, a multi-piece split, or separate `StringFormat`/`PrintFormat` LITERAL arguments each spelling one fragment) — none of those forms puts the whole `RTB\|` token inside one adjacent literal. Fixed by concatenating every string literal within one ';'-delimited statement (in source order, no separator) and testing the ASSEMBLED text for the marker token once. Schema/minting hardening round, DEFECT 2 (honesty correction): this is a scan over string LITERALS ONLY — it is defeated by a statement-boundary split into separate variables (`string a="RT"; string b="B\|..."; Print(a+b);`) and, by construction, cannot ever see a `%c`/`CharToString()`-style byte assembly, since the marker then never exists as literal text anywhere. `JOURNAL_WRITE_BYPASS` (below) is the actual fix for that class — it closes the CHANNEL rather than chasing the spelling — and is now the PRIMARY defense; this check remains a belt-and-braces literal-marker scan, not a complete guarantee on its own. Neither check makes `Signal_Log`'s own free-text payload VALUES truthful: a candidate calling `Signal_Log()` with fabricated field values is a residual no text-based static analysis can close, by construction |
| `JOURNAL_WRITE_BYPASS` | fail | Schema/minting hardening round, DEFECT 1: generated code has exactly one sanctioned diagnostic path, `Signal_Log(ctx, event, payload)` (an audited kernel wrapper, never scanned here, which formats the `RTB\|...` prefix itself) — it therefore has no legitimate reason to reach the MT5 Journal or chart UI by any OTHER path. Bans the CALL SHAPE (not a bare substring) of every direct Journal/chart-UI writer this module could find: `Print`/`PrintFormat`/`ArrayPrint` (Journal), `Alert`/`MessageBox` (modal popup, `Alert` also Journal), `Comment` (chart overlay text). Unconditional FAIL regardless of the call's arguments. This is the PRIMARY defense against `TELEMETRY_FORGERY`'s residual gap: once no direct writer is reachable at all, an assembled marker string — however it was built, including a `%c`/`CharToString()` byte assembly TELEMETRY_FORGERY's literal scan can never see — has nowhere left to go. `StringFormat` itself stays legal (it is how a legitimate `Signal_Log(...)` payload gets built); only the writer natives are banned. `_check_define_alias` denies the same set as a BARE identifier too (`#define SILENT Print` then `SILENT(...)`), for parity with the trade/position/blocked-capability alias checks |

`run_static_checks(source: str, design: StrategyDesign) -> StaticCheckReport`
— pure, deterministic finding order (source order, then code), `passed` iff no
fail-severity finding.

## CRITICAL: forbidden-literal avoidance (source-scan safety)

`test_permissions.py`'s whole-tree scan walks `backend/src/rtb` for the
call-shapes `\bBuy\s*\(`, `\bSell\s*\(`, `\border_send\s*\(`, …, attribute
forms `\.Buy\b`/`\.Sell\b`/…, and getattr-literal forms. `staticcheck.py`
must detect MQL5 trade text WITHOUT ever containing those tokens. Mechanism
(both halves mandatory):

1. **Allowlist inversion first.** The primary `TRADE_BYPASS` rule is
   positive: every trade-management call site must resolve to the four
   `Trade_*` kernel functions. This needs no forbidden literal at all.
2. **Fragment-assembled deny patterns** for the MQL5 natives/CTrade methods
   (defense-in-depth): every pattern is built at import time by concatenating
   fragments none of which is itself a forbidden token — e.g.
   `_B_UY = "B" + "uy"`, `_S_ELL = "S" + "ell"`, `_ORDER_SEND = "Order" + "Send"`,
   then `re.compile("\\.(?:" + _B_UY + "|" + _S_ELL + ")\\s*\\(")`. Fragments
   are never passed to `getattr`/`__import__` (the AST layer of the scan
   constant-folds concatenation ONLY in those positions, but we stay clear of
   it entirely). Docstrings/comments in `rtb.flow` never spell a forbidden
   call shape (the Slice-1 docstring lesson).

**Required regression tests**: (a) the existing whole-tree scan already
covers `rtb/flow` automatically — the full-suite green gate is the proof it
stays green; (b) `test_flow_staticcheck.py` additionally reads
`staticcheck.py`'s own source and asserts none of the scan's call/attribute
shapes match it (local fast-fail, so a future edit can't silently reintroduce
a literal), and (c) asserts the assembled patterns DO match the bad fixtures
(proves fragment assembly is correct, not vacuous).

Bad fixtures containing real trade calls live under
`backend/tests/fixtures/mql5/` — outside the scan root (`_REPO_RTB_SRC`) and
outside Slice 1's no-MQL5-under-`src/rtb` layout test.

## Compile / smoke boundary reuse

`adapters.py` provides `make_real_compile_fn(approved: ApprovedTarget,
staging_root: Path) -> CompileProjectFn`: copies the whole candidate
directory under the research terminal's own tree (staging_root must resolve
under `approved.path`'s parent — checked fail-closed by the adapter AND
independently re-refused by `compile_ea`'s own in-tree `GuardRefusal`),
calls `rtb.tester.compile.compile_ea` UNCHANGED, copies the `.ex5` back into
the workspace. `make_real_smoke_fn(...)` wraps `run_backtest` +
`parse_report` with REQUIRED `from_date`/`to_date`/`min_trades` args (no
silent smoke window — SmokeConfig discipline) and returns `SmokeReport`.
Neither factory is invoked by any default test: default pytest injects plain
fakes; the single `@real_terminal` live test constructs both, mirrors
`test_tester_e2e.py`'s marker + runtime `pytest.skip()` guards (registry
present, research terminal installed, env opt-in), and remains unexecuted in
this change.

## Architecture Decisions

| Decision | Alternatives | Rationale |
|---|---|---|
| `GenerationDeps` with NO defaults | TesterDeps-style real defaults | Real codegen doesn't exist (Slice 4); real compile/smoke need an `ApprovedTarget`; fail-closed beats a silently-real default |
| Static findings as report DATA, not exceptions | raise per finding | The loop threads findings back as repair feedback; exceptions would force catch-and-reformat |
| `CompileLaunchError` re-raised, no budget consumed | count as repair | compile.py's own taxonomy: environment fault ≠ candidate defect; burning repair budget on infra flake corrupts the bound |
| Kernel copied + sha256-pinned | `#include <RTB/…>` shared install | Self-contained frozen evidence; staging = plain copy; validator can skip kernel by identity proof |
| Allowlist inversion + fragment-assembled deny patterns | literal deny regexes | Whole-tree scan stays absolute over `src/rtb`; no exception erosion |
| Static after compile | static before compile (cheaper) | Proposal ordering; text heuristics assume compilable code; offline cost identical (compile is faked) |

## Threat Matrix

| Boundary | Applicable? | Handling |
|---|---|---|
| Process spawn (MetaEditor/tester) | N/A — reused unchanged | `compile_ea`/`run_backtest` guard chains untouched; Slice 2 adds no spawn path |
| File staging into terminal tree | Applicable | Adapter refuses a staging root not under `approved.path`'s parent (realpath, fail-closed); `compile_ea` independently re-refuses out-of-tree sources; RED test with a fake out-of-tree path |
| Generated-file classification | Applicable | Workspace under gitignored `backend/var/`; `.ex5` also globally gitignored; test pins workspace root under `backend/var/` |
| VCS/PR automation, routing | N/A | None in this slice |

## Sub-slicing & review

Expected total exceeds 800 lines → deliver BOTH parts in this branch but as
two commit-bounded units for review sanity: **2a** `staticcheck.py` +
`errors.py` + fixtures + `test_flow_staticcheck.py` (pure, self-contained);
**2b** `deps.py` + `generation.py` + `adapters.py` + loop/live tests
(depends on 2a). Chained-PR split remains available if review budget demands.

## Testing Strategy / Definition of Green

| Test | Proves |
|---|---|
| `test_flow_generation.py` | Byte-identical re-scaffold; loop success path; each budget exhausts to `GENERATION_FAILED` with correct `failed_stage`/counters; feedback threading (fake codegen records received feedback); `CompileLaunchError` propagates; `GenerationLimits` fail-closed (bool/NaN/negative); kernel-hash drift → `KernelIntegrityError` |
| `test_flow_staticcheck.py` | Good fixture passes; each bad fixture fires its exact `StaticCheckCode`; staticcheck source is scan-clean; assembled patterns match fixtures |
| `test_flow_generation_live.py` | Gated real compile+smoke of a scaffolded minimal design (present, skipped) |

Green = full `./.venv/Scripts/python.exe -m pytest
--ignore=backend/tests/test_mcp_server.py -q` (zero regressions; migration
001-014 golden hashes intact; whole-tree source-scan green over the new
modules), `ruff check` clean, live test collected-and-skipped by default.

## Open Questions

- [ ] Should `INPUT_EXTRA` allow a documented escape (helper `input`s the
      design didn't declare)? Current stance: fail — every axis must be in the
      contract. Revisit if Slice 4's generator needs scratch inputs.
- [ ] Relative-include resolution (`../Include/RTB/`) after staging is
      asserted only by the gated live compile; if a real MetaEditor rejects
      it, fall back to staging `Include/RTB` into the terminal's own
      `MQL5/Include/` (adapter-local change, no contract impact).
