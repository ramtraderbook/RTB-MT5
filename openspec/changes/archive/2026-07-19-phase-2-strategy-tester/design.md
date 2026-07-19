# Design: Phase 2 — Strategy Tester Runner (Minimal Safe Vertical)

## Technical Approach

New package `rtb.tester` ports psyb0t/mt5-httpapi's tester logic (ini/set builders, launch, report parse) to native Windows, dropping its Docker/QEMU layer. Every `terminal64.exe`/`metaeditor64.exe` spawn funnels through ONE guarded launcher that resolves the target via `rtb.registry`, refuses anything but `research` mode (fail closed, per #2843), and is the only `subprocess` call site. Process execution is behind a `ProcessRunner` protocol so the whole suite runs with zero terminals installed. Phase 1 code is consumed unchanged.

## Module Layout

```
backend/src/rtb/tester/
├── __init__.py     # public API: compile_ea, run_backtest, errors, report types
├── errors.py       # TesterError ← GuardRefusal, CompileError, BacktestError, ReportParseError
├── guard.py        # approve(registry, terminal_id) -> ApprovedTarget (fail closed)
├── process.py      # ProcessRunner protocol, SubprocessRunner, launch() — ONLY subprocess site
├── config_gen.py   # tester-section-only .ini + .set writers (UTF-16LE)
├── compile.py      # MetaEditor /compile orchestration
├── backtest.py     # single backtest orchestration
└── report.py       # XML report -> BacktestMetrics + TesterDeal
```

Tests: `backend/tests/test_tester_guard.py`, `test_tester_process.py`, `test_tester_compile.py`, `test_tester_backtest.py`, `test_tester_report.py`, `test_tester_e2e.py` (marked, skipped).

## Architecture Decisions

| Decision | Choice | Rejected | Rationale |
|---|---|---|---|
| Choke point | Single `process.launch(registry, terminal_id, tool, args, ...)`; internally calls `guard.approve()` then re-checks mode + research path prefix before spawning | Guard as decorator; per-runner spawns | One auditable spawn site; callers cannot skip validation; mirrors Phase 1 "single factory" pattern |
| Guard token | `ApprovedTarget` frozen dataclass produced only by `guard.approve()`; launcher re-validates it (defense in depth) | Boolean check at call sites | Approval is an object with provenance, not caller discipline (#2843 lesson) |
| Path defense | Approved terminal `path` must start with research prefix (default `C:\MT5\Research-`, configurable) | Registry mode alone | Physical-separation guardrail; survives a mislabeled registry entry |
| No-bypass proof | Structural source-scan tests: `subprocess` importable only in `rtb/tester/process.py`; `terminal64`/`metaeditor64` literals only inside `rtb.tester` | Convention/docs | Same standing-gate pattern as `TestNoTradeCapabilityExists` |
| Process DI | `ProcessRunner` Protocol; `SubprocessRunner` (prod) vs `FakeRunner` (tests) | Mocking `subprocess.run` | Explicit seam; tests assert argv/cwd/timeout; zero terminals needed |
| Success detection | Artifact exists (`.ex5` / report) AND log parse (`0 errors` / result line); never exit code alone | Trust exit codes | MetaEditor exit codes are unreliable (returns compiled-file count); donor parses logs |
| Report format | Request `Report=<job>\report.xml` → parse SpreadsheetML via `xml.etree` | HTML scraping | Structured, stable donor-proven format; HTML is brittle |
| Encodings | `.ini`/`.set` written UTF-16LE; MetaEditor/tester logs read UTF-16LE | UTF-8 | MT5 hard requirement (donor pattern) |
| Deferred | Optimization modes, job queue/concurrency, walk-forward, sensitivity, custom symbols/tick randomization, OOS lock (Phase 4) | — | Minimal vertical only |

## Data Flow

    compile.py / backtest.py
        │ (terminal_id, args)
        ▼
    process.launch ──→ guard.approve(registry, id) ──→ ApprovedTarget
        │  re-check mode==research + path prefix; fail closed
        ▼
    ProcessRunner.run(argv, cwd=job_dir, timeout) ──→ ProcessResult
        ▼
    verify artifact + parse log ──→ report.parse(report.xml) ──→ BacktestMetrics + [TesterDeal]

Per job: isolated dir `backend/var/tester_jobs/{uuid}/` holding `.ini`, `.set`, logs, report. Timeout → kill → `timed_out=True` → typed error.

## Interfaces / Contracts

```python
class ProcessRunner(Protocol):
    def run(self, argv: Sequence[str], *, cwd: Path,
            timeout_s: float) -> ProcessResult: ...

@dataclass(frozen=True, slots=True)
class ProcessResult:
    exit_code: int; stdout: str; stderr: str; timed_out: bool

def approve(registry: TerminalRegistry, terminal_id: str, *,
            research_prefix: str = RESEARCH_PATH_PREFIX) -> ApprovedTarget
# GuardRefusal on: unknown id | mode != RESEARCH | installed=False | path outside prefix
```

Compile: `metaeditor64.exe /compile:"<src.mq5>" /log:"<job>\compile.log"`; success = `.ex5` exists + log `0 errors`.
Backtest ini (`[Tester]` only, donor keys): `Expert`, `Symbol` (suffix-aware), `Period`, `Model`, `FromDate`, `ToDate`, `Deposit`, `Currency`, `Leverage`, `Report`, `ReplaceReport=1`, `ShutdownTerminal=1`; launch `terminal64.exe /config:"<job.ini>"`. Never any live/login section.
Report types: `BacktestMetrics` (profit, drawdown, trades, profit_factor, ...), `TesterDeal` — frozen slotted dataclasses (Phase 1 style).

## File Changes

All files listed in Module Layout + tests are **Create**. No Phase 1 file is modified.

## Testing Strategy

| Layer | What | Approach |
|---|---|---|
| Unit (guard) | Refuse `audit_readonly`, unknown id, not-installed, non-research path; accept valid research entry | In-memory `TerminalRegistry` fixtures |
| Unit (structural) | No unguarded spawn possible | Source scan: `subprocess` import + exe-name literals confined to `rtb.tester` |
| Unit (DI) | Compile/backtest argv, cwd isolation, timeout, non-zero-exit, missing-artifact paths | `FakeRunner` records calls, returns canned results/logs |
| Unit (parser) | Metrics + deals from fixture XML; malformed → `ReportParseError` | Committed fixtures; real-terminal fixtures captured once a research terminal exists |
| E2E | Full compile+backtest on real research terminal | `@pytest.mark.real_terminal`, skipped by default |

## Threat Matrix

| Boundary | Applicability | Design response / RED tests |
|---|---|---|
| Documentation-like paths | N/A — no executable-file classification; only explicit `.mq5` inputs compiled | — |
| Git repository selection / Commit / Push / PR commands | N/A — no VCS/PR automation in this change | — |
| Subprocess spawn targeting (added row) | Applicable | Guard + prefix check; RED: guard refusal set + structural scan tests |
| Subprocess config content (added row) | Applicable | Tester-section-only generator; RED: generated ini contains no `Login`/live keys |

## Migration / Rollout

No migration. Rollback = delete `rtb/tester/` + its tests.

## Open Questions

- [ ] Whether `Report=` accepts an absolute job-dir path on current MT5 builds; fallback: copy from terminal data dir post-run (resolved at E2E with real terminal).
- [ ] Real report fixture capture pending first research-terminal install; parser initially validated against donor-format fixtures.
