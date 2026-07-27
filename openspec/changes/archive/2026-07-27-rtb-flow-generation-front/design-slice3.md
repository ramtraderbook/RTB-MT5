# Design — RTB-Flow generation front, Slice 3 (semantic verification + traceability)

> Scope: Slice 3 ONLY (see proposal.md). Builds on the shipped Slice 1 contract
> (`rtb.flow.models`/`validator`/`errors`) and the shipped Slice 2 bounded
> generation loop (`rtb.flow.generation`/`deps`/`staticcheck`/`adapters`).
> Adds a fifth, terminal loop stage — SEMANTIC — driven by LOG-REPLAY over
> diagnostic-mode `Signal_Log` evidence (`backend/mql5/kernel/SignalLogger.mqh`,
> unmodified). No MQL5 authored in this slice; no MCP tools; no
> `strategy_designs` table; no candidate-machine change; migrations 001-014
> stay byte-identical.

## Honesty / open tension #1 (proposal.md, "Open tensions") — resolution for this slice

Log-replay semantic verification credibly proves ONE subset: a closed-bar
indicator-condition assertion the diagnostic log genuinely observed during a
concrete backtest window (e.g. "when RSI(14)≈27 and close>EMA(14), the emitted
signal is `long`"). It does **not**, and cannot, prove anything about
stateful/event-driven/multi-timeframe/`iCustom`-composed logic whose behavior
depends on history the log-replay comparator has no model of — those designs
fall back to structural (Slice 2 static) + smoke coverage, and their
`acceptance_examples` surface honestly as `NOT_OBSERVED` (the condition never
occurred in the diagnostic window) or `UNCHECKED` (the example carries no
machine-checkable fields at all — still Slice 1's prose-only shape).

**The verdict lattice below is built so the overall result can never read as
"verified" unless something was actually, positively observed to match.**
Absence of counter-evidence is never treated as evidence. See "Verdict
lattice" below for the exact rule; see "Architecture Decisions" for why
`NOT_APPLICABLE` (a design that supplied zero structured examples) is kept
distinct from `INCONCLUSIVE` (a design that supplied structured examples but
none of them fired in the observed window) — the two look similar but must
never be reported, logged, or gated identically.

## Technical Approach

Four new pure, offline-testable pieces under `rtb.flow`, plus one additive
model extension and one new loop stage:

1. **Diagnostic-log parser** (`diagnostics.py`) — turns the raw text a
   diagnostic-mode backtest printed (via `Signal_Log`) into typed,
   deterministically-ordered `DiagnosticRecord`s, then a narrower typed view,
   `SignalEvalRecord`, for the one event type this slice defines a payload
   contract for (`SIGNAL_EVAL`). Fail-closed on any line that carries the
   `RTB|` marker but does not fully match the 4-field shape, and on any
   kernel-version mismatch — mirrors `rtb.tester.report.parse_report()`'s own
   "never return a partial result" discipline.
2. **Semantic comparator + verdict lattice** (`semantics.py`) — pure
   evaluation of a `StrategyDesign`'s `acceptance_examples` and three
   design-wide structural invariants (anti-lookahead, own-position bound,
   risk-sizing consistency) against the parsed `SignalEvalRecord`s. Returns
   DATA (`SemanticEvaluation`), never raises for a "the design failed
   verification" outcome — mirrors `staticcheck.py`'s own
   findings-are-data discipline.
3. **Traceability** (`traceability.py`) — links every design requirement
   (entry/exit signal description, the risk rule, each `acceptance_example`)
   to its implementation evidence (which `StaticCheckCode`s passed, which
   `ExampleVerdict`/`SemanticOutcome`, which `DiagnosticRecord.sequence`
   numbers back it) and writes `traceability.json` deterministically (no
   clock, no randomness — same discipline as `generation.py`'s
   `manifest.json`).
4. **Model extension** (`models.py`, additive) — `AcceptanceExample` gains
   four optional fields (`conditions`, `expected_long_signal`,
   `expected_short_signal`, and — fix round, audit finding G2.4 —
   `condition_tolerances`, an explicit per-condition-key match-tolerance
   override); `TraceabilityEntry` gains three optional fields
   (`static_check_codes`, `semantic_verdict`, `verification_record_ids`).
   Both extensions are pure-additive: every existing prose-only
   `AcceptanceExample`/schema-only `TraceabilityEntry` construction from
   Slice 1/2 remains valid, unchanged, and green.
5. **Loop wiring** (`generation.py`/`deps.py`, additive) — a fifth stage,
   `GenerationStage.SEMANTIC`, runs after SMOKE, driven through a new
   `diagnostic_backtest_fn` seam on `GenerationDeps` and a new
   `max_semantic_repairs` cap on `GenerationLimits`. `REFUTED`/`INCONCLUSIVE`
   feed repair feedback exactly like a STATIC/SMOKE failure; `VERIFIED`/
   `NOT_APPLICABLE` let the attempt proceed to success. **Amended, audit
   finding F8 (Judgment Day round 2):** `NOT_APPLICABLE` no longer proceeds
   to success here — `freeze_and_mint` (Slice 4b-ii, audit finding G2.3)
   later refuses to mint a `NOT_APPLICABLE` design, and `acceptance_examples`
   is write-once after registration (migration 016), so letting this gate
   report success first was a dead end with no repair path. `NOT_APPLICABLE`
   now feeds repair feedback exactly like `REFUTED`/`INCONCLUSIVE`; only
   `VERIFIED` lets the attempt proceed. See "Loop wiring" below for the
   updated pseudocode.

## File Layout

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/flow/diagnostics.py` | Create | `parse_diagnostic_log()`, `extract_signal_evals()`, `DiagnosticRecord`, `SignalEvalRecord`, `SignalDecision` |
| `backend/src/rtb/flow/semantics.py` | Create | `evaluate_semantics()`, `ExampleVerdict`, `SemanticOutcome`, `SemanticEvaluation`, structural checks |
| `backend/src/rtb/flow/traceability.py` | Create | `build_traceability_entries()`, `write_traceability()` |
| `backend/src/rtb/flow/models.py` | Modify | `AcceptanceExample`/`TraceabilityEntry` additive extensions (below) |
| `backend/src/rtb/flow/errors.py` | Modify | Add `DiagnosticParseError(FlowError)` |
| `backend/src/rtb/flow/deps.py` | Modify | Add `DiagnosticBacktestFn`, `GenerationDeps.diagnostic_backtest_fn`, `GenerationLimits.max_semantic_repairs` |
| `backend/src/rtb/flow/generation.py` | Modify | Add `GenerationStage.SEMANTIC`; wire the stage into `run_generation_loop()` |
| `backend/src/rtb/flow/adapters.py` | Modify | Add `make_real_diagnostic_fn()` (gated, unexecuted; log-location documented as an Open Question) |
| `backend/src/rtb/flow/__init__.py` | Modify | Re-export new public names |
| `backend/tests/test_flow_models.py` | Modify | Additive-extension tests; existing prose-only tests untouched and must stay green |
| `backend/tests/test_flow_diagnostics.py` | Create | Parser contract tests (below) |
| `backend/tests/test_flow_semantics.py` | Create | Verdict-lattice + structural-check tests |
| `backend/tests/test_flow_traceability.py` | Create | Deterministic byte-stable output tests |
| `backend/tests/test_flow_generation.py` | Modify | Update every existing `GenerationDeps`/`GenerationLimits` construction call site (new required fields); add SEMANTIC-stage loop tests |
| `backend/tests/test_flow_generation_live.py` | Modify | Gated live test also constructs `make_real_diagnostic_fn` (still skipped) |
| `backend/tests/fixtures/diagnostics/*.log` | Create | Canned raw diagnostic-log text fixtures (good, version-mismatched, malformed, lookahead-violating, ownership-violating, risk-violating) |

No file under `backend/src/rtb/campaign/`, `rtb/storage/` (migrations
001-014), `rtb/permissions/`, or `rtb/mcp/` is touched. No `.mqh`/`.mq5` is
authored or modified — `SignalLogger.mqh`'s emission contract
(`RTB|<version>|<event>|<payload>` via `PrintFormat`, no-op unless
`ctx.diagnostic`) is consumed exactly as shipped.

## Diagnostic-log parser (`diagnostics.py`)

### Line recognition (tolerant of MT5's own log-line prefix)

A real MT5 Journal/tester log line is not bare — MT5 itself prepends a
timestamp/thread column before any `Print()`/`PrintFormat()` payload, e.g.
`2024.01.02 10:00:05.123   Core 1   RTB|1.0.0|SIGNAL_EVAL|...`. The parser
therefore does not anchor `^RTB\|`; instead, for every line in the raw log
text:

- If the literal substring `"RTB|"` does **not** appear anywhere in the line,
  the line is ordinary Journal noise (compiler banners, tester progress,
  broker messages, …) and is silently skipped — this parser only ever
  interprets lines this codebase's own kernel wrote.
- If `"RTB|"` **does** appear, the remainder of the line from that point
  onward MUST match `RTB\|([^|]*)\|([^|]*)\|(.*)` (version, event, payload —
  `payload` is greedy-to-end-of-line, so a payload value itself containing a
  literal `|` is still captured whole, never truncated). A line that carries
  the marker but does not match — e.g. MT5 wrapped/truncated a very long
  `Print()` line — raises `DiagnosticParseError` immediately. **Fail-closed,
  never silently dropped**: the design's own wording ("fail-closed on
  malformed... lines") is deliberately stronger than "best-effort ignore".
- The matched `version` group is compared against a caller-supplied
  `expected_kernel_version` (the loop passes the same value
  `_read_kernel_version()` already computes for hash-pinning). A mismatch
  raises `DiagnosticParseError` — a stale/tampered kernel copy must never be
  silently treated as evidence, and (Slice 2's `_verify_kernel_integrity()`
  already catches file-content drift, so this is defense-in-depth on the
  narrower "the emitted marker itself disagrees" case).
- Raw log text is split into lines on `\r\n`, lone `\r`, or lone `\n` ONLY —
  **never** `str.splitlines()`, which additionally treats `\v`, `\f`,
  `\x1c`-`\x1e`, `\x85`, U+2028 (LINE SEPARATOR) and U+2029 (PARAGRAPH
  SEPARATOR) as line boundaries. One of those code points appearing inside a
  payload value (e.g. copy-pasted broker/symbol text) would otherwise
  silently split one emitted record into two Python "lines": the first
  half still shape-matches as a plausible-looking truncated record, and the
  second half — carrying no `RTB|` marker — is discarded as ordinary
  Journal noise, with no signal the record's tail was ever lost (audit
  finding G2.2).

### Payload grammar

`key1=value1;key2=value2;...` — segments split on `;`, each split on the
FIRST `=` (`maxsplit=1`, so a value containing `=` is preserved whole). A
segment with no `=` at all, or a key repeated within one payload, raises
`DiagnosticParseError` (ambiguous — never silently keeps the first or last
occurrence).

### Truncation detection — the trailing `end=1` sentinel (audit finding G2.2,
### `RTB_KERNEL_VERSION` 1.1.0 → 1.2.0)

`_RTB_LINE_PATTERN`'s trailing `(.*)` payload capture is greedy-to-end-of-
line by design (so a payload value containing a literal `|` is still
captured whole), but that same greediness means a line truncated ANYWHERE
after the third `|` still matches the 4-field shape — a record with its
tail cut off (log rotation, a wrapped/cut `Print()` line, a partial read)
was previously accepted as complete, silently trusting whatever text
survived the cut.

The fix is a POSITIVE end-of-record signal, not a regex tweak (greediness
is not itself the defect). `SignalLogger.mqh`'s `Signal_Log()` now appends
a fixed terminal payload segment, `end=1`, as the LAST `;`-delimited
segment of every line it emits — for every event type, not only
`SIGNAL_EVAL`, since `Signal_Log` is the one and only legitimate producer
of an `RTB|` line (see finding G2.1). `parse_diagnostic_log()` requires the
LAST segment of every RTB-marked line's payload to equal `end=1` exactly; a
line missing it, or carrying anything else in that position — including a
sentinel corrupted by truncation (e.g. `end=` or `en`) — raises
`DiagnosticParseError` immediately. The sentinel is a transport-layer
artifact, stripped from the returned `fields` mapping before it ever
reaches `extract_signal_evals()`; it never surfaces as a reserved or
`conditions` key.

Because the wire format itself changed (a line that used to shape-match
now requires this trailing segment to parse at all), `RTB_KERNEL_VERSION`
moves from `1.1.0` to `1.2.0` — the same discipline the `1.1.0` bump
already established: a stale kernel copy that never learned to append the
sentinel is refused, not silently trusted.

### Record-injection sanitisation (audit finding G5.3, schema/minting
### hardening round, `RTB_KERNEL_VERSION` 1.2.0 → 1.3.0)

**The defect.** `Signal_Log(ctx, event, payload)` took `event`/`payload`
as caller-supplied free text and passed both through to `PrintFormat()`
verbatim. Nothing stopped a generated EA from embedding a line break plus
a second, fully fabricated `RTB|<version>|<event>|<payload>` substring
inside `payload` — e.g. `Signal_Log(ctx, "SIGNAL_EVAL", "a=1;end=1\n
RTB|1.2.0|SIGNAL_EVAL|<fully fabricated record>")`. `parse_diagnostic_
log()` splits raw text on line boundaries before matching, so BOTH the
genuine and the forged line matched the 4-field shape and parsed as two
complete, independent records from a single `Signal_Log()` call — the
`end=1` sentinel did not help, because the forged text carried its own
copy.

**The fix, kernel side (primary).** `Signal_Log()` now sanitises
`event`/`payload` — replacing `\r`, `\n`, and the `|` field delimiter with
harmless text — BEFORE appending the sentinel and formatting the line
(`Signal_SanitizeField()`, `backend/mql5/kernel/SignalLogger.mqh`).
Characters are REPLACED, never dropped: silently deleting them would
destroy evidence of the attempt, while replacing turns a forged separator
into inert, visible text. This guarantees one `Signal_Log()` call now
emits AT MOST one parseable `RTB|` record — the injection vector above is
closed at the source. `Signal_Log` still stays a no-op when
`ctx.diagnostic` is `false`, and the mandatory trailing `end=1` sentinel
is unchanged (appended from a fixed kernel-owned literal, after
sanitisation, so it can never itself be forged by whatever text
`event`/`payload` originally carried).

**The fix, parser side (defense-in-depth).** `parse_diagnostic_log()`
additionally rejects any line whose matched `event`/`payload` group still
contains `|`, `\r`, or `\n` — the sanitised kernel can never produce one,
so its presence means the line did not come from the audited kernel (a
stale/tampered copy, or content assembled some other way), and is refused
rather than trusted.

**What this does and does not buy.** This closes the STRUCTURAL forgery
vector: one call now provably yields at most one record, and record
boundaries can no longer be manufactured by a caller. It does **not**,
and cannot, make the payload VALUES a candidate emits truthful — a
candidate calling `Signal_Log` with fabricated numbers (e.g. a forged
`rsi=999` that never occurred) is a residual no static or kernel-side
measure can close, because the candidate is the code that runs. This is
stated plainly rather than overclaimed.

Because the wire format changed again (a payload/event containing `|`,
`\r`, or `\n` is no longer accepted verbatim), `RTB_KERNEL_VERSION` moves
from `1.2.0` to `1.3.0` — the same discipline the `1.1.0`/`1.2.0` bumps
already established.

### Reserved sentinel key (audit finding G5.4, schema/minting hardening
### round)

**The defect (confirmed by execution).** A payload ending
`...;rsi=27.4;end=1;end=1` parsed successfully: the LAST `end=1` satisfied
the trailing-sentinel check above, and the FIRST `end=1` was consumed by
`_parse_payload()` as an ordinary field, so `extract_signal_evals()`
returned `conditions={"rsi": 27.4, "end": 1.0}` — a phantom `end`
indicator reading, injected merely by duplicating the sentinel, then fed
into `rtb.flow.semantics`'s condition matching as if it were a real
observed value.

**The fix.** `end` is now a reserved key outright: `_parse_payload()`
rejects ANY `;`-delimited segment whose key is `end` outside its one
legal position, the mandatory final `end=1` segment already required
above — a duplicated or misplaced sentinel is a `DiagnosticParseError`,
never silently kept as an ordinary payload field. A well-formed line
still parses; a line missing the sentinel is still rejected; a line with
the sentinel in a non-final position is still rejected (already worked,
unchanged); `lot=0.0` remains legal.

```python
@dataclass(frozen=True, slots=True)
class DiagnosticRecord:
    sequence: int                  # 1-based order among RTB-marked lines only
    event: str                     # e.g. "SIGNAL_EVAL" — caller-defined, unvalidated here
    fields: Mapping[str, str]      # raw key -> value, insertion order preserved

def parse_diagnostic_log(text: str, *, expected_kernel_version: str) -> tuple[DiagnosticRecord, ...]: ...
```

Pure, no IO, no clock — `parse_diagnostic_log()` takes already-read text
(the caller, e.g. the real adapter, does the actual file/log read).

### `SIGNAL_EVAL` — the one payload contract this slice defines

This is the evidence contract generated logic **must** emit for
log-replay verification to have anything to check — the exact string keys a
future generator (Slice 4) must call `Signal_Log(ctx, "SIGNAL_EVAL", ...)`
with. **Not enforced by a new `staticcheck.py` rule in this slice** (the
proposal explicitly defers that); a candidate that never emits `SIGNAL_EVAL`
lines simply produces zero `SignalEvalRecord`s, and every structured example
degrades to `NOT_OBSERVED` (see "Verdict lattice").

Reserved keys (every `SIGNAL_EVAL` payload MUST carry exactly these, plus
zero or more indicator-reading keys):

| Key | Type | Meaning |
|---|---|---|
| `bar_time` | string | The evaluated bar's `TimeToString`-shaped time (opaque to the parser; carried through as-is) |
| `shift` | int | The buffer shift used to read every indicator value this evaluation reports — the anti-lookahead evidence |
| `signal` | `none`\|`long`\|`short` | The decision this evaluation reached |
| `own_count` | int (`>=0`) | `Ownership_CountOwn()`'s result at evaluation time |
| `max_positions` | int (`>=1`) | The `ctx.max_positions` value actually in effect (cross-checked against `design.execution.max_positions` — see "Structural checks") |
| `lot` | float (`>=0`) | The computed lot for this evaluation (`0.0` is `RiskSizing.mqh`'s own documented "do not trade" sentinel, not necessarily a defect) |

Every OTHER key in the payload (e.g. `rsi=27.4;close=71.20;ema=70.80`) is
read as an indicator/condition reading and parsed as `float` — a non-numeric
extra key is `DiagnosticParseError` (fail-closed: this contract has no
concept of a free-text extra field on a `SIGNAL_EVAL` line).

**Range validation (audit finding G2.6).** The declared ranges above
(`own_count >= 0`, `max_positions >= 1`, `lot >= 0`) are enforced by
`extract_signal_evals()`, not merely implied by the table — a value
outside its range raises `DiagnosticParseError` (`lot == 0.0` stays legal:
it is `RiskSizing.mqh`'s own documented do-not-trade sentinel, never
itself a violation; only a NEGATIVE lot is refused). Reserved integers
(`shift`, `own_count`, `max_positions`) are parsed with a plain-ASCII-
decimal-only pattern rather than bare `int()`, which additionally accepts
`_`-grouped literals (`"1_0"` → `10`, silently changing the value by an
order of magnitude) and non-ASCII decimal-digit scripts (e.g. Arabic-Indic)
— both refused here as malformed.

```python
class SignalDecision(StrEnum):
    NONE = "none"
    LONG = "long"
    SHORT = "short"

@dataclass(frozen=True, slots=True)
class SignalEvalRecord:
    sequence: int
    bar_time: str
    shift: int
    signal: SignalDecision
    own_count: int
    max_positions: int
    lot: float
    conditions: Mapping[str, float]   # every non-reserved key, as float

def extract_signal_evals(records: tuple[DiagnosticRecord, ...]) -> tuple[SignalEvalRecord, ...]: ...
```

`extract_signal_evals()` filters to `event == "SIGNAL_EVAL"`, preserves each
record's original `sequence` (so a `SignalEvalRecord.sequence` still
cross-references the full raw log for forensics/traceability), and raises
`DiagnosticParseError` on any reserved-key missing/malformed or non-numeric
extra key. Non-`SIGNAL_EVAL` events are silently skipped by this function
(they exist in the raw `DiagnosticRecord` stream for future extension, e.g. a
later `POSITION_EVENT`/`ERROR` event type; this slice defines and consumes
only `SIGNAL_EVAL`).

## Verdict lattice (`semantics.py`)

### Per-example verdict

```python
class ExampleVerdict(StrEnum):
    VERIFIED = "VERIFIED"          # every matching bar's signal matched every asserted direction
    REFUTED = "REFUTED"            # at least one matching bar's signal contradicted an asserted direction
    NOT_OBSERVED = "NOT_OBSERVED"  # structured, but its conditions never matched any observed bar
    UNCHECKED = "UNCHECKED"        # prose-only (no conditions/expectation) — Slice 1 shape, not machine-checkable
```

An example is **structured** iff `conditions is not None` (which the new
model cross-validator, below, guarantees implies at least one of
`expected_long_signal`/`expected_short_signal` is also set, and vice versa —
a half-specified example is rejected at the SHAPE layer, never reaches this
evaluator ambiguous). For a structured example: a bar "matches" when every
`conditions` key's value is within tolerance of the bar's own
`SignalEvalRecord.conditions[key]` (see "Condition matching tolerance"); a
key the example declares that no observed bar ever carries at all also
counts as "no match" for that bar (never a crash — `dict.get` with a
sentinel). Verdict: `NOT_OBSERVED` if zero bars match; else `REFUTED` if ANY
matching bar contradicts an asserted direction (`(bar.signal == LONG) !=
expected_long_signal` when `expected_long_signal` is set; symmetrically for
short); else `VERIFIED`. Fail-closed choice: **one** contradicting matching
bar refutes the whole example — a design does not get to explain away a
counter-example by pointing at other bars that happened to agree.

### Structural checks (design-wide, independent of any one example)

Run once over every `SignalEvalRecord`, regardless of whether the design
declared any structured example at all — these use the log's own reserved
keys, not `acceptance_examples`:

1. **Anti-lookahead**: only when `design.execution.evaluate_on ==
   closed_bar`. Any record with `shift < 1` is a violation (the design says
   "evaluate on the closed bar" but the emitted evidence shows a decision
   made off the still-forming bar — the exact lookahead bug this check
   exists to catch). No-op (vacuously fine) when `evaluate_on == tick` —
   documented non-goal, mirrors Slice 1 validator's own tick non-goal.
2. **Own-position bound**: any record with `own_count > max_positions`
   (kernel-reported bound violated) OR `record.max_positions !=
   design.execution.max_positions` (the emitted telemetry disagrees with the
   design's own declared cap — evidence `InpMaxPositions` was not correctly
   wired to `ctx.max_positions`) is a violation.
3. **Risk-sizing consistency**: only evaluated on records with `lot > 0`
   (`lot == 0.0` is `RiskSizing.mqh`'s own fail-closed "do not trade"
   sentinel — never itself a violation). `mode == fixed_lot`: `lot` must
   equal `design.risk.fixed_lot` within tolerance. `mode ==
   fixed_cash_risk`: `lot` must satisfy `design.risk.min_lot <= lot <=
   design.risk.max_lot` wherever those bounds are declared (an undeclared
   bound is not checked — `PositionSizing.min_lot`/`max_lot` are optional
   clamps, not implied values).

Any structural violation produces one human-readable message string; the
messages feed repair feedback exactly like `StaticFinding` messages do.

### Overall verdict — `SemanticOutcome`

```python
class SemanticOutcome(StrEnum):
    VERIFIED = "VERIFIED"                # >=1 example VERIFIED, 0 REFUTED, 0 structural violations
    REFUTED = "REFUTED"                  # >=1 example REFUTED, or any structural violation
    INCONCLUSIVE = "INCONCLUSIVE"        # >=1 structured example exists; none VERIFIED, none REFUTED
                                          #   (every structured example is NOT_OBSERVED)
    NOT_APPLICABLE = "NOT_APPLICABLE"    # zero structured examples anywhere (every example UNCHECKED)
```

Combination order (first match wins — `REFUTED` always dominates, exactly
the fail-closed contract the proposal demands):

1. Any structural violation, OR any example verdict `REFUTED` → `REFUTED`.
2. Else, any example verdict `VERIFIED` → `VERIFIED`.
3. Else, at least one example is structured (i.e. not every example is
   `UNCHECKED`) → `INCONCLUSIVE`.
4. Else (every example `UNCHECKED`) → `NOT_APPLICABLE`.

```python
@dataclass(frozen=True, slots=True)
class SemanticEvaluation:
    outcome: SemanticOutcome
    example_verdicts: Mapping[str, ExampleVerdict]   # example_id -> verdict
    structural_violations: tuple[str, ...]
    records_observed: int

def evaluate_semantics(design: StrategyDesign, records: tuple[SignalEvalRecord, ...]) -> SemanticEvaluation: ...
```

Pure, deterministic, no IO. `example_verdicts` iterates
`design.acceptance_examples` in declared order (dict insertion order is
therefore deterministic too).

### Condition-matching tolerance

Module constants in `semantics.py` (mirrors `validator.py`'s own
"caps as module constants" precedent):

```python
_CONDITION_ABSOLUTE_TOLERANCE = 1e-6
_CONDITION_RELATIVE_TOLERANCE = 0.005  # 0.5% (fix round, audit finding G2.4 -- was 1%)
_CONDITION_MAXIMUM_TOLERANCE  = 1.0    # ceiling on the relative term
```

A condition key matches iff `abs(actual - expected) <= max
(_CONDITION_ABSOLUTE_TOLERANCE, min(_CONDITION_RELATIVE_TOLERANCE *
abs(expected), _CONDITION_MAXIMUM_TOLERANCE))`, UNLESS the example declares an
explicit `condition_tolerances[key]` (below), in which case that value
replaces the whole `min(...)` computation for that key (still floored at
`_CONDITION_ABSOLUTE_TOLERANCE`). `acceptance_examples` are hand-authored
approximate scenario descriptions ("RSI around 27"), not an exact-replay
assertion.

**Audit finding G2.4 — the 1% default matched a plainly wrong price
condition.** A single magnitude-derived percentage cannot distinguish "an FX
price near 1.085" from "an oscillator near 70": both live in the SAME numeric
neighbourhood a magnitude-only heuristic can see, yet the precision a design
actually needs at those two scales differs by orders of magnitude. At the OLD
1% default, an EURUSD condition of `1.085` matched ANY reading within
`0.01085` — a roughly 100-pip window wide enough that a genuinely WRONG price
condition (`1.095`, a full "big figure" away) was still read as a match, which
is exactly what this lattice exists to prevent. The default relative term is
now 0.5%: `0.005 * 1.085 = 0.005425`, comfortably under the 0.01 gap in the
vector above, while `0.005 * 70 = 0.35` still comfortably covers the
oscillator-scale readings ("about one unit") the default was designed around.

**The per-example override (`AcceptanceExample.condition_tolerances`, models.py,
additive).** Because no single default percentage can be provably safe at
every scale a design might declare, a design MAY instead state the precision
its own claim carries explicitly, keyed identically to `conditions` (a subset
of its keys — every `condition_tolerances` key must also be a `conditions`
key). This is the mechanism intended for a design author who needs tighter or
looser precision than the default provides, rather than depending on this
module's own guess being right for their instrument. Every value must be
strictly positive, finite, non-bool; the module still floors the effective
tolerance at `_CONDITION_ABSOLUTE_TOLERANCE`, so a design cannot request a
strictly-zero-width comparison (float non-determinism across a real backtest
run would turn that into a spurious refutation on every replay). Every
pre-existing prose-only/structured `AcceptanceExample` construction from
Slice 1/3 remains valid unchanged — `condition_tolerances` defaults `None`.

**Audit finding F6 (Judgment Day round 2) — the ceiling binds the explicit
override too.** An explicit `condition_tolerances` value is stated by the
SAME design author (an LLM driving the MCP tools, per `CLAUDE.md`) whose
claim it is meant to describe, and a stated precision is exactly as capable
of being wrong — or of being gamed to force a match — as a guessed one. The
explicit branch is therefore bound by `_CONDITION_MAXIMUM_TOLERANCE` (1.0)
just like the default branch: `models.py` rejects an out-of-bounds value at
construction time, and `rtb.flow.semantics._condition_matches()` clamps to
the same ceiling independently (it is a pure function any caller may feed
directly). A design may still TIGHTEN matching below this ceiling to
whatever precision it needs; it may never LOOSEN it beyond what the default
would have granted for the same reading.

**The ceiling is not optional — for either branch.** Without it the relative
term grows without bound with the magnitude of the expected value: 0.5% of a
BTCUSD level (60000) is a 300-dollar match window — wide enough to read a
genuinely WRONG condition as a match, which is exactly what this lattice
exists to prevent. The same is true of an unclamped EXPLICIT value: stating
`condition_tolerances={"rsi": 1000.0}` against an expected RSI reading of
`27.0` used to match literally any observed reading (including `85.0`,
clearly the opposite signal zone) before this fix.

**Where it actually bites.** With the 0.5% default above, the ceiling changes
nothing below `|expected| == 200`, since only there does the relative term
reach 1.0. A quoted FX level is unaffected: 0.5% of 1.0850 is 0.0054, well
under the ceiling. The readings actually clamped are index, metal and
crypto-scale prices, and indicators whose natural range runs into the
hundreds. The ceiling is expressed in the units the tolerance was conceived
for: the bounded oscillators (RSI, Stochastic, MFI, Williams %R) all live on a
0-100 scale, where even the full ceiling (1.0) is "one whole unit". Clamping
can only ever make matching STRICTER — it can never let something match that
would not have matched before. The 0.5% band itself remains flagged in "Open
Questions" as needing real-market validation once the gated live path is ever
exercised.

**AMENDMENT (cross-agent Judgment Day round 1, change
`rtb-flow-verification-hardening-r1`, findings B1+B2) — the "never loosen
beyond the default" clause above is corrected, not merely re-satisfied.**
The paragraph above ("it may never LOOSEN it beyond what the default would
have granted for the same reading") is SUPERSEDED wording, kept here
verbatim per this codebase's ledger convention rather than deleted. It
described a guarantee the F6 fix never actually delivered: `_CONDITION_
MAXIMUM_TOLERANCE` (1.0) is a FLAT ceiling with no relationship to the
reading it bounds, so `condition_tolerances={"close": 1.0}` against an
EURUSD-scale `conditions={"close": 1.085}` matched ANY reading in `[0.085,
2.085]` — nearly two full "big figures" wide, where the default branch
(tightened to 0.1% by this same change, see below) would have granted only
`~0.001085` for the same reading. Forbidding ANY loosening beyond the
default was also never the right target: `condition_tolerances` exists
precisely because the magnitude heuristic cannot distinguish an FX price
from an oscillator reading, so a design that legitimately needs about one
RSI unit of slack — wider than the tiny default an oscillator reading gets —
has no other way to say so.

The corrected rule: an explicit `condition_tolerances[key]` value is bounded
PROPORTIONALLY to that key's own `conditions[key]` reading, via a SEPARATE,
wider relative factor than the default branch uses — `_CONDITION_MAX_
RELATIVE_TOLERANCE = 0.02` (2%, vs. the default branch's now-0.1%
`_CONDITION_RELATIVE_TOLERANCE`) — clamped identically to `[_CONDITION_
ABSOLUTE_TOLERANCE, _CONDITION_MAXIMUM_TOLERANCE]`. At FX scale the widest
window a design can hand itself is now ~22 pips (2% of 1.085) rather than
the old flat ceiling's ~10 000 pips. Enforced independently at both layers,
exactly as the superseded wording already required: `models.py` rejects an
out-of-scale value at construction time, and `rtb.flow.semantics._condition_
matches()` clamps to the same per-key ceiling since it is a pure function
any caller may feed a value that bypassed that shape gate. The guarantee
that actually holds is not "explicit never loosens" but "explicit is bounded
PROPORTIONALLY, so no magnitude gets an absurd window" — see
`rtb-flow-verification-hardening-r1/design.md` § "B1 + B2" for the full
before/after rationale and worked examples.

**AMENDMENT ROUND 2 (design-round2.md § R2-F, item 4) — the round-1 amendment
above quoted only the "never LOOSEN" clause and left FOUR other passages in
this section asserting the superseded pre-round-1 model as current.** Named
explicitly, per the ledger convention (amend, do not silently rewrite):

- The `_CONDITION_RELATIVE_TOLERANCE = 0.005  # 0.5%` code snippet near the
  top of this section is SUPERSEDED. The shipped value has been `0.001`
  (0.1%) since the SAME round-1 change (findings B1+B2) this section's own
  round-1 amendment already describes below.
- Every present-tense "0.5% default" reference in the paragraphs above this
  amendment (the "Audit finding G2.4" paragraph's `0.005 * 1.085 = 0.005425`
  / `0.005 * 70 = 0.35` arithmetic, and "Where it actually bites"'s "With the
  0.5% default above") describes the SUPERSEDED value. Read `0.1%`
  (`_CONDITION_RELATIVE_TOLERANCE = 0.001`) wherever those paragraphs say
  `0.5%` — the worked numbers themselves (`0.005425`, `0.0054`) are also
  superseded; recompute at 0.1% if reproducing them.
- "The explicit branch is therefore bound by `_CONDITION_MAXIMUM_TOLERANCE`
  (1.0)" (the "Audit finding F6" paragraph) describes the flat ceiling
  round 1 (findings B1+B2) REPLACED with the per-key proportional ceiling
  this same amendment block already documents below (`_CONDITION_MAX_
  RELATIVE_TOLERANCE`). `_CONDITION_MAXIMUM_TOLERANCE` (1.0) survives only
  as the outer, large-magnitude backstop that proportional ceiling is
  ADDITIONALLY capped at — it is no longer, on its own, the explicit
  branch's ceiling.
- "The ceiling is not optional — for either branch" / "Clamping can only
  ever make matching STRICTER — it can never let something match that
  would not have matched before" (the "The ceiling is not optional"
  paragraph) is TRUE of the DEFAULT branch only. It is FALSE of the
  EXPLICIT branch after round 1: the whole point of the proportional
  ceiling replacing the flat one is that an explicit value MAY loosen
  matching beyond the (now-tighter, 0.1%) default — up to its own 2%
  proportional ceiling — which is looser than "can only ever make matching
  STRICTER" permits. That guarantee was retired by this section's own
  round-1 amendment; this passage predates it and was missed.

**AMENDMENT ROUND 2, continued (design-round2.md §§ R2-B, R2-C) — two further
corrections cross-agent Judgment Day round 1 itself introduced, closed by a
SECOND cross-agent sweep of that round's own fix delta (change
`rtb-flow-verification-hardening-r1`, round 2):**

- **Enforcement location (R2-B, CRITICAL).** This section's round-1
  amendment states "`models.py` rejects an out-of-scale value at
  construction time". That was true only until round 2: enforcing the
  ceiling as a `model_validator` meant it ran on EVERY construction,
  including `StrategyDesign.model_validate_json()` read-back of an
  already-registered, write-once `design_json` — permanently bricking a
  previously-registered design the moment the ceiling tightened. The
  check now lives in `rtb.flow.validator.validate_strategy_design_for_
  registration()`, called ONLY at the authoring/registration boundary,
  never on read-back. `rtb.flow.semantics._condition_matches()`'s own
  independent clamp (described correctly above) is unchanged.
- **Near-zero proportionality (R2-C, WARNING).** The proportional formula
  (`clamp(_CONDITION_MAX_RELATIVE_TOLERANCE * |expected|, ...)`) is
  undefined AT `expected == 0` — a zero-centred reading (a MACD histogram,
  momentum, any difference series) carries no scale information at all, so
  the relative term collapses to `0` and the ceiling floors out at
  `_CONDITION_ABSOLUTE_TOLERANCE` (1e-6) regardless of what an author
  explicitly declared. Below `_ZERO_SCALE_THRESHOLD` (1e-3), a bounded
  EXPLICIT fallback ceiling (`_ZERO_SCALE_CEILING = 0.1`) now applies
  instead, mirrored identically in both `rtb.flow.validator` and `rtb.flow.
  semantics`. FX-scale readings are unaffected (1.085 is far above the
  threshold).

See `rtb-flow-verification-hardening-r1/design-round2.md` §§ R2-B, R2-C,
R2-F for the full rationale, reproductions, and worked examples.

## Traceability (`traceability.py`)

```python
def build_traceability_entries(
    design: StrategyDesign,
    *,
    static_report: StaticCheckReport,
    semantic_evaluation: SemanticEvaluation,
) -> tuple[TraceabilityEntry, ...]: ...

def write_traceability(project_dir: Path, entries: tuple[TraceabilityEntry, ...]) -> None: ...
```

One entry per requirement row, each carrying the NEW additive
`TraceabilityEntry` fields (below) rather than encoding everything into the
single `evidence` string:

| Requirement (`requirement`) | `code_ref` | `static_check_codes` | `semantic_verdict` | `verification_record_ids` |
|---|---|---|---|---|
| `signals.entry_description` | `"signals.entry"` | every passing STATIC code touching trade/position/input contract (`TRADE_BYPASS`, `POSITION_BYPASS`, `INPUT_*`, …) | `SemanticOutcome` value | every `SignalEvalRecord.sequence` with `signal != none` |
| `signals.exit_description` | `"signals.exit"` | same static codes | `SemanticOutcome` value | same set |
| the risk rule (`risk.mode`) | `"risk"` | `None` (no dedicated static code) | `"VERIFIED"`/`"REFUTED"`/`"NOT_CHECKED"` per the risk-sizing structural check specifically (not the whole-design outcome) | every `sequence` with `lot != 0` (fix round, audit finding G3.2 — was `lot > 0`, disagreeing with `semantics._check_risk_sizing()`'s own `lot != 0` gating predicate; a run whose only non-zero lots were negative could be `REFUTED` by the evaluator yet `NOT_CHECKED` here) |
| execution timing (`execution.evaluate_on`) | `"execution.evaluate_on"` | `NEWBAR_GATE_MISSING`, present only when `evaluate_on == closed_bar` (the only case `_check_newbar_gate()` actually evaluates anything); `None` when `evaluate_on == tick` (fix round, audit finding G3.3 — a check that never ran must never be reported as passing) | anti-lookahead structural-check result | every `sequence` |
| each `acceptance_examples[i]` | `example_id` | `None` | that example's own `ExampleVerdict` | the matching bars' `sequence`s (empty tuple for `NOT_OBSERVED`/`UNCHECKED`) |

`evidence` (the pre-existing REQUIRED string field) stays a short
human-readable one-line summary for every row (e.g. `"3/3 matching bars
verified long signal"`, `"no acceptance evidence requested (prose-only
example)"`) — the new fields are the machine-consumable projection of the
same fact, additive, never a second source of truth that could disagree with
`evidence`.

`write_traceability()` writes `project_dir/traceability.json` as a canonical
JSON array (`model_dump_json` per entry, joined via
`json.dumps([...], indent=2, sort_keys=True)` over each entry's own
`model_dump(mode="json")`) — no wall clock, no randomness, byte-identical for
identical `(design, static_report, semantic_evaluation)` inputs, same
determinism bar as `manifest.json`.

## Model extension (`models.py`, additive)

```python
class AcceptanceExample(BaseModel):
    model_config = _MODEL_CONFIG
    example_id: str
    given: str
    expect: str
    conditions: Mapping[str, float] | None = None
    expected_long_signal: bool | None = None
    expected_short_signal: bool | None = None

    @field_validator("conditions")
    @classmethod
    def _conditions_nonempty_when_present(cls, value): ...   # None OR non-empty dict; empty dict rejected

    @model_validator(mode="after")
    def _check_structured_consistency(self) -> AcceptanceExample:
        structured_intent = self.expected_long_signal is not None or self.expected_short_signal is not None
        if self.conditions is not None and not structured_intent:
            raise ValueError(...)   # conditions without any expectation is meaningless
        if structured_intent and self.conditions is None:
            raise ValueError(...)   # an expectation with nothing to locate matching bars by
        return self

    @property
    def is_structured(self) -> bool:
        return self.conditions is not None
```

Every existing Slice 1 `AcceptanceExample(example_id=..., given=...,
expect=...)` construction stays valid unchanged (all three new fields
default `None`, `is_structured` is `False`, evaluator reports `UNCHECKED`).

### Reserved sentinel key rejected at the shape layer (Judgment Day fix
### round finding H1)

**The gap.** The reserved-sentinel-key check documented above (audit
finding G5.4, "Reserved sentinel key" §) lives entirely in
`rtb.flow.diagnostics._parse_payload()` — the PARSER, not the
authoring/shape layer. Nothing stopped a design from being authored,
validated, and minted with an acceptance-example condition literally
named `end`: `AcceptanceExample.conditions` was (and stays) a free-form
`Mapping[str, float]` whose only check was non-emptiness, and
`rtb.flow.validator` reserves MQL5 `input` identifiers
(`RESERVED_INPUT_NAMES`), never diagnostic payload keys. Such a design
validated cleanly at authoring time, then failed EVERY diagnostic-log
parse forever — `_parse_payload()` rejects the key `end` anywhere
outside its own mandatory trailing `end=1` sentinel segment, so a
condition named `end` can never be observed by
`rtb.flow.semantics.evaluate_semantics()`. The design is structurally
unverifiable from the moment it is minted, silently burning the
semantic repair budget on feedback the generator has no lever to act
on: the condition NAME is a design fact, and the generator's only
repair path, `write_project_file`, rewrites `.mq5` source, never the
design's own `conditions` keys.

**The fix.** `AcceptanceExample.conditions` now additionally rejects the
key `end` outright, at construction time, with a message naming the
sentinel and explaining why. The constant is a duplicated LOCAL literal
in `models.py` (`_RESERVED_DIAGNOSTIC_SENTINEL_KEY`), not an import from
`rtb.flow.diagnostics` — the same "shape layer never imports from a
downstream consumer of its own shapes" discipline this file's own
`_MAX_CONDITION_TOLERANCE` constant already established, since
`models.py` must stay importable without pulling in the parser module
that consumes its shapes. The two modules' copies are kept honest by a
dedicated cross-module equality test
(`test_flow_diagnostics.py::TestReservedSentinelKeyStaysInSyncWithModelsShapeGate`),
so an edit to either literal alone without the other fails loudly. The
parser-side check is unchanged and remains as defense-in-depth: any
caller that constructs a `DiagnosticRecord`/payload some other way,
bypassing this shape gate, is still refused at parse time.

```python
class TraceabilityEntry(BaseModel):
    model_config = _MODEL_CONFIG
    requirement: str
    code_ref: str
    evidence: str
    static_check_codes: tuple[str, ...] | None = None
    semantic_verdict: str | None = None
    verification_record_ids: tuple[int, ...] | None = None
```

Same additive discipline — every existing Slice 1 `TraceabilityEntry(...)`
construction (schema-only, unpopulated in Slice 1/2) stays valid unchanged.

Non-goal, documented (matches the honesty section): the model layer does
**not** attempt to cross-validate `conditions`' keys against
`design.parameters`/`signals` prose — that would require NLP the design
deliberately never does; `conditions` keys are free-form strings the
comparator matches purely by name against whatever keys a `SignalEvalRecord`
happens to carry.

## Loop wiring (`deps.py` / `generation.py`)

### `deps.py` — new seam + cap (breaking, deliberate — see "Architecture Decisions")

```python
# ex5_path -> raw diagnostic-log text (already read; NOT a file path)
DiagnosticBacktestFn = Callable[[Path], str]

@dataclass(frozen=True, slots=True)
class GenerationDeps:
    generate_mq5_fn: GenerateMq5Fn
    compile_fn: CompileProjectFn
    smoke_fn: SmokeBacktestFn
    diagnostic_backtest_fn: DiagnosticBacktestFn   # NEW, required — no default (same discipline as the other three)

@dataclass(frozen=True, slots=True)
class GenerationLimits:
    max_code_attempts: int
    max_compile_repairs: int
    max_static_repairs: int
    max_smoke_repairs: int
    max_semantic_repairs: int   # NEW, required, __post_init__ guard: real int, >= 0
```

### `generation.py` — the fifth stage

```python
class GenerationStage(StrEnum):
    STRUCTURAL = "structural"
    COMPILE = "compile"
    STATIC = "static"
    SMOKE = "smoke"
    SEMANTIC = "semantic"   # NEW — `dict.fromkeys(GenerationStage, 0)` for `repairs` needs no code change
```

Stage order, appended after the existing SMOKE branch, before the SUCCESS
`return`:

```
SEMANTIC:
    raw_log = deps.diagnostic_backtest_fn(ex5_path)   # a SEPARATE backtest
                                                       # run from smoke_fn's —
                                                       # see Architecture
                                                       # Decisions for why
    try:
        records = parse_diagnostic_log(raw_log, expected_kernel_version=kernel_version)
        signal_evals = extract_signal_evals(records)
    except DiagnosticParseError as exc:
        if repairs[GenerationStage.SEMANTIC] >= limits.max_semantic_repairs:
            return _fail(GenerationStage.SEMANTIC)
        _repair(GenerationStage.SEMANTIC, (str(exc),))
        continue

    evaluation = evaluate_semantics(design, signal_evals)
    (project_dir / "diagnostic_log.txt").write_text(raw_log, encoding="utf-8")  # forensics, every attempt

    # Amended, audit finding F8 (Judgment Day round 2): `NOT_APPLICABLE`
    # joined this branch -- it used to fall through to the success branch
    # below, disagreeing with `freeze_and_mint`'s own refusal to mint it.
    if evaluation.outcome in (
        SemanticOutcome.REFUTED, SemanticOutcome.INCONCLUSIVE, SemanticOutcome.NOT_APPLICABLE,
    ):
        if repairs[GenerationStage.SEMANTIC] >= limits.max_semantic_repairs:
            return _fail(GenerationStage.SEMANTIC)
        messages = (
            ACTIONABLE_NOT_APPLICABLE_MESSAGE if evaluation.outcome is SemanticOutcome.NOT_APPLICABLE
            else evaluation.structural_violations + tuple(
                f"{example_id}: {verdict.value}"
                for example_id, verdict in evaluation.example_verdicts.items()
            )
        )
        _repair(GenerationStage.SEMANTIC, messages)
        continue

    # evaluation.outcome is VERIFIED -> proceed to SUCCESS
    entries = build_traceability_entries(design, static_report=static_report, semantic_evaluation=evaluation)
    write_traceability(project_dir, entries)
    ex5_sha256 = ...  # unchanged
    ... SUCCESS, kind=GENERATED, as before ...
```

`static_report` (already computed by the existing STATIC stage earlier in
the same attempt) is threaded forward to the traceability builder — no
re-run of `run_static_checks()`.

`DiagnosticParseError` is caught INSIDE the loop and converted into repair
feedback (never propagated) — the parser is pure/no-IO, so any parse failure
is inherently about the CONTENT the candidate's own generated code produced
via `Signal_Log`, i.e. a candidate defect, exactly like a `StaticFinding` —
never an environment/infrastructure fault (that class of error, if
`diagnostic_backtest_fn`'s own internals raise one, is deliberately NOT
special-cased here, mirroring `smoke_fn`'s own existing behavior: neither
`CompileError`-shaped nor `CompileLaunchError`-shaped handling exists for
`smoke_fn`'s internals today, so `diagnostic_backtest_fn` is treated
consistently, not asymmetrically).

`diagnostic_log.txt` is written on **every** attempt that reaches parseable
SEMANTIC evidence (success or repair) — same "workspace kept for forensics"
discipline `manifest.json` already establishes; a failed candidate's last
diagnostic log is never silently discarded.

## Real adapter seam (`adapters.py`) — gated, unexecuted

```python
def make_real_diagnostic_fn(approved: ApprovedTarget, *, symbol, period, from_date, to_date) -> DiagnosticBacktestFn: ...
```

Documented contract only (constructed solely by the gated
`@pytest.mark.real_terminal` live test, never by default pytest, same
discipline as `make_real_compile_fn`/`make_real_smoke_fn`): runs a backtest
with `InpDiagnosticMode` forced `True` via `run_backtest(..., inputs=...)`,
then must locate and read back whatever text MT5 actually wrote for that
run's `Print()`/`PrintFormat()` output. **The exact log file location and
encoding are NOT pinned by this design** — see "Open Questions"; this is
deliberately the same kind of "adapter-local unknown, confirmed only when
the gated live test is ever actually run" the Slice 2 design already
accepted for relative-include resolution.

## Sub-slicing

Anticipated implementation size again exceeds ~800 lines (parser + evaluator
+ traceability + model/loop wiring + the accompanying fixture-driven test
suites) — split into two commit-bounded units, same discipline as Slice 2:

- **3a** (pure, self-contained, no loop change): `diagnostics.py`,
  `semantics.py`, `traceability.py`, the `models.py` additive extension,
  `errors.py`'s `DiagnosticParseError`, and their three dedicated test
  files + diagnostic-log fixtures.
- **3b** (depends on 3a): `deps.py`/`generation.py` wiring, `adapters.py`'s
  `make_real_diagnostic_fn`, the `test_flow_generation.py`/
  `test_flow_generation_live.py` updates (including updating every existing
  Slice-2 `GenerationDeps`/`GenerationLimits` construction call site for the
  two new required fields).

## Architecture Decisions

| Decision | Alternatives | Rationale |
|---|---|---|
| `NOT_APPLICABLE` kept distinct from `INCONCLUSIVE` | Collapse "no structured examples" into `INCONCLUSIVE` too | Backward compatibility: every Slice 1/2 design/test supplies only prose `AcceptanceExample`s and must keep passing generation unmodified. `INCONCLUSIVE` for a design that DID opt into structured claims but never observed them is a real, gate-worthy signal; a design that made no structured claim at all has nothing to be inconclusive ABOUT. The two are never displayed/logged as equivalent. |
| Separate `diagnostic_backtest_fn` (its own backtest run) | Reuse `smoke_fn`'s report/log | Keeps `SmokeReport`'s existing contract (Slice 2, unchanged) honest — smoke never claimed to run in diagnostic mode or return log text. A future slice MAY optimize this into one shared run; this slice keeps the two concerns cleanly separable, at the cost of a second backtest per successful attempt (accepted; the live path is gated/unexecuted anyway). |
| Parser raises (`DiagnosticParseError`), evaluator returns data | Both raise; both return data | Mirrors two ALREADY-established, different precedents in this codebase: `rtb.tester.report.parse_report()` raises on malformed input (parsing is a shape gate); `staticcheck.run_static_checks()` returns findings as data (evaluation is a judgment gate). The new modules split the same way for the same reason. |
| `DiagnosticParseError` caught by the loop, consumes `max_semantic_repairs` | Propagate unchanged (like `CompileLaunchError`) | The parser is pure/no-IO — any error it raises is about content the CANDIDATE'S OWN generated code emitted, a candidate defect, not an infrastructure fault (`CompileLaunchError`'s own documented class). |
| `GenerationDeps`/`GenerationLimits` gain new REQUIRED fields (no default) | Optional field defaulting to a no-op fake | Consistent with the Slice 2 decision "`GenerationDeps` with NO defaults" and `GenerationLimits`' "ALL required, no silent defaults" (`SmokeConfig` discipline) — an optional/defaulted semantic seam would silently let a caller skip verification. Cost: every existing Slice 2 test/caller construction site must be updated (tracked explicitly in "Sub-slicing" 3b and the test plan). |
| Condition tolerance as `semantics.py` module constants | Add to `GenerationLimits` | Mirrors `validator.py`'s own "caps as module constants... overridable later via an explicit config object without schema change" precedent (Slice 1 Architecture Decisions) — a match-tolerance is a comparator concern, not a repair-budget concern. |
| `TraceabilityEntry`/`AcceptanceExample` extended additively | New separate `SemanticAcceptanceExample`/`SemanticTraceabilityEntry` types | Slice 1's own docstrings already promise "Slice 3 machine-checks them"/"populated by Slice 3" on the EXISTING types — introducing parallel types would silently orphan that promise and complicate `StrategyDesign.acceptance_examples`' single tuple type. |
| RTB-marker substring search, not `^`-anchored match | Anchor to line start | A real MT5 Journal/tester log line is always prefixed by MT5's own timestamp/thread columns before the `Print()` payload reaches the page; anchoring to line start would silently match nothing against genuine real-terminal output. |

## Threat Matrix

| Boundary | Applicable? | Handling |
|---|---|---|
| Process spawn | N/A — `make_real_diagnostic_fn` reuses `run_backtest()` unchanged; no new spawn path | — |
| File writes (`traceability.json`, `diagnostic_log.txt`) | Applicable | Both written under the SAME already-validated `project_dir` `scaffold_project()`/`run_generation_loop()` produce (path-traversal guard already enforced at scaffold time, Slice 2) — no new path input, no new traversal surface |
| Diagnostic-log content | Applicable | Parser is fail-closed on malformed/version-mismatched content (never partially trusts a malformed line); no `eval`/format-string/shell interpretation of any parsed value anywhere |
| VCS/PR automation, routing | N/A | None in this slice |

## Testing Strategy

| Test file | Proves |
|---|---|
| `test_flow_models.py` (additions) | `AcceptanceExample`/`TraceabilityEntry` additive fields round-trip; `_check_structured_consistency` rejects half-specified examples with the right typed shape error; every EXISTING prose-only Slice 1 construction still round-trips unmodified (regression pin) |
| `test_flow_diagnostics.py` | RTB-marker line recognition tolerant of an MT5-style prefix; non-RTB lines ignored; malformed-shape RTB line raises; version mismatch raises; payload grammar (dup key, missing `=`) raises; `SIGNAL_EVAL` reserved-key extraction + non-numeric extra key raises; `sequence` numbering stable and 1-based. **Amended, audit findings G5.3/G5.4 (schema/minting hardening round):** the exact record-injection vector (embedded `\n` plus a forged `RTB\|...` substring) collapses to at most one physical line once sanitised and is rejected fail-closed, with a control proving legitimate multi-line logs still parse into multiple records; parser-side defense-in-depth rejects a `\|`/`\r`/`\n` reaching `event`/`payload` directly; a duplicated `end=1` sentinel is rejected rather than leaking a phantom `end` condition reading |
| `test_flow_semantics.py` | Every `ExampleVerdict` case (VERIFIED/REFUTED/NOT_OBSERVED/UNCHECKED) individually; every `SemanticOutcome` combination per the lattice's first-match-wins order; anti-lookahead/ownership/risk-sizing structural violations individually; tolerance boundary (just-inside vs. just-outside) |
| `test_flow_traceability.py` | Byte-identical re-build for identical inputs; every requirement row present; `evidence` string and structured fields never disagree |
| `test_flow_generation.py` (additions) | SEMANTIC stage success path (VERIFIED reaches GENERATED); SEMANTIC repair-budget exhaustion → `GENERATION_FAILED(failed_stage=SEMANTIC)`; `DiagnosticParseError` from a fake `diagnostic_backtest_fn` consumes semantic repair budget; every PRE-EXISTING Slice 2 loop test still passes once its `GenerationDeps`/`GenerationLimits` construction is updated with the two new required fields (backward-compat regression pin). **Amended, audit finding F8 (Judgment Day round 2):** `NOT_APPLICABLE` no longer reaches `GENERATED` — it now feeds repair feedback exactly like `REFUTED`/`INCONCLUSIVE` and exhausts to `GENERATION_FAILED(failed_stage=SEMANTIC)` with an actionable message, agreeing with `freeze_and_mint`'s own `NOT_APPLICABLE` refusal (audit finding G2.3) |
| `test_flow_generation_live.py` | Gated real diagnostic-mode backtest + parse, present and skipped by default |

## Definition of Green

- `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q`
  fully green: zero regressions across Slice 1 (`AcceptanceExample`/
  `TraceabilityEntry` prose-only tests unmodified and passing) and Slice 2
  (every updated `GenerationDeps`/`GenerationLimits` call site passing),
  plus every new Slice 3 test; migration 001-014 golden hashes intact;
  whole-tree source-scan green over `diagnostics.py`/`semantics.py`/
  `traceability.py` (pure Python, no MQL5 literal anywhere — no
  fragment-assembly discipline is needed in this slice, since none of these
  modules searches for a trade-call shape).
- `ruff check` clean under `target-version = "py314"`.
- Live test (`test_flow_generation_live.py`) collected and skipped by
  default (real-terminal marker deselected).

## Open Questions

- [ ] **Real diagnostic-log source location/encoding is unverified.** MT5
      likely writes tester `Print()` output under `<terminal_dir>/Tester/
      logs/<yyyymmdd>.log` (or a per-agent subfolder) for a portable
      install, plausibly UTF-16LE like `report.htm` — none of this is
      confirmed against a real terminal in this slice; `make_real_
      diagnostic_fn()`'s exact read logic is deferred to when the gated live
      test is actually exercised (mirrors Slice 2's own deferred
      relative-include-resolution question).
- [ ] `_CONDITION_ABSOLUTE_TOLERANCE`/`_CONDITION_RELATIVE_TOLERANCE` (1e-6 /
      0.1% — R2-F item 4, design-round2.md § R2-F: corrected from a stale
      "1%" here, a THIRD, even older value than this section's own "0.5%"
      passages; the shipped default has been 0.1% since cross-agent
      Judgment Day round 1, findings B1+B2) are reasonable defaults, not
      empirically validated against real indicator computation drift
      between the log-replay comparator's expectation and actual MT5
      float arithmetic — revisit once real diagnostic logs exist.
- [ ] Whether `SIGNAL_EVAL`'s payload contract should eventually be enforced
      by a dedicated `staticcheck.py` rule (the proposal explicitly defers
      this: "enforced later by a staticcheck rule") — until then, a
      generator that never calls `Signal_Log` correctly simply degrades
      every structured example to `NOT_OBSERVED`, which already fails the
      loop closed (never silently passes) once at least one structured
      example exists; only a `NOT_APPLICABLE` (zero structured examples)
      design would be unaffected, which is the intended, honest fallback.
- [ ] Whether a design with declared `execution.evaluate_on == tick` should
      get its OWN semantic checks (this slice performs none beyond the
      generic comparator/ownership/risk checks for that mode) — documented
      non-goal, mirrors Slice 1 validator's own tick non-goal.
