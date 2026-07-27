# Design — RTB-Flow Slice 2 loop + adapters hardening

> Scope: `backend/src/rtb/flow/{generation.py, deps.py, adapters.py}` plus the
> minimum touch outside it that is required to close a channel rather than a
> spelling. Source of truth for the defect list: the cross-agent Judgment Day
> Round 1 arbitration over `main@17277ad5`, target
> `sha256:7f09f26a6baaa5af729bd47f03aca06975be0190ab30279bb8cc7ca16944ab79`.
> Every defect below was reproduced by an executed control before entering this
> document. No migrations are touched.

## Why this change exists

Slice 2's real adapter path was written, unit-tested against fakes, documented,
and never executed. The fakes did not impose the constraint the real consumer
imposes, so the suite stayed green over a boundary that cannot work. Six of the
fifteen defects below are variations of one root cause; three are containment
gaps that sibling modules in this same package already close.

## Decisions

### D1 — `C1` is an implementation defect in the adapters, not a spec error

`design-slice2.md` states `make_real_compile_fn` "copies the `.ex5` back into
the workspace", and `make_real_smoke_fn` wraps `run_backtest`. Those two
sentences cannot both hold: `rtb.tester.backtest._relativize_expert`
(`backtest.py:166-186`, invoked at `:250` before any copy) fails closed with
`BacktestError` unless the executable resolves under
`<terminal_dir>/MQL5/Experts`. That constraint is not negotiable — it encodes a
confirmed real-terminal incident (MT5 prepends `Experts\` to `Expert=` itself,
so an absolute or differently-rooted value is never found).

The spec's INTENT is unambiguous: real compile, then real smoke, then real
diagnostic, on a research terminal. What it under-specified is where the `.ex5`
must live at backtest time. Therefore the adapters adapt, `run_backtest` stays
byte-unchanged, and this document records the spec correction.

**Mechanism.** A single module-private staging helper, shared by all three real
adapters, materializes the `.ex5` under
`<terminal_dir>/MQL5/Experts/<_STAGING_SUBDIR>/<candidate>/` for the duration of
one run and removes it in `finally`. `_relativize_expert` then yields
`rtb-generation\<candidate>\<id>.ex5`, which MT5 resolves correctly because it
prepends `Experts\` itself. The existing `rtb-generation` ownership discipline
and `_safe_rmtree` guard extend to this new location unchanged — the adapter
never gains a second cleanup idiom.

`make_real_compile_fn` keeps returning the WORKSPACE `.ex5` (that path is the
loop's own artifact contract and `verification.py` depends on it); the smoke and
diagnostic adapters own their own staging window.

### D2 — `C2` gets one root-cause fix, not five patches

`_fail()` is the only path that unlinks the `.ex5` and writes
`manifest.status="failed"`, and it is only reachable on budget exhaustion. Every
other exit bypasses it: the documented `CompileLaunchError` re-raise, a
`KernelIntegrityError`, an infrastructure exception from `smoke_fn` /
`diagnostic_backtest_fn`, and any adapter-raised `shutil.Error` /
`GenerationConfigError` / `FileExistsError`.

The taxonomy stays as designed — infrastructure faults must still propagate and
must still not consume budget. What changes is that no exception may leave a
CONSUMABLE workspace behind. The whole attempt body is wrapped so that any
non-success exit first quarantines the workspace: unlink the `.ex5`, write
`manifest.status="aborted"` recording the escaping exception type and message,
then re-raise unchanged.

`"aborted"` is a THIRD status, deliberately distinct from `"failed"`: a failed
workspace means the candidate was judged and rejected; an aborted one means the
run never reached a verdict. Collapsing them would destroy the distinction the
`CompileLaunchError` taxonomy exists to preserve.

### D3 — close the channel: receipt-gate the verify tools (scope extension)

The reason a ghost `.ex5` is dangerous is that `verify_smoke` and
`verify_semantic` (`verification.py:671`, `:723`) gate only on the artifact's
presence and symlink-ness, with no compile-receipt check — unlike
`freeze_and_mint`, which is receipt-bound and therefore already safe.

D2 alone would close today's known exits. Receipt-gating closes the class: a
`.ex5` with no receipt binding it to the `.mq5` beside it is not verifiable
evidence, whatever produced it. This is the same "close the channel, not the
spelling" lesson the `JOURNAL_WRITE_BYPASS` round already established.

This touches `verification.py`, OUTSIDE the audited scope. It is included
deliberately and called out here so review sees it as an intentional extension.

### D4 — `C3` reuses the existing shared helper, it does not grow a fourth copy

`_check_no_symlink_ancestor` already exists in `verification.py` and
`authoring.write_project_file` already calls the equivalent. `generation.py` has
no equivalent, so `reject_symlinked_design_root` covers only the leaf
`<workspace_root>/<candidate_id>` and a junction on an intermediate component
yields an arbitrary-write and arbitrary-delete primitive with no error signal.

The ancestor check moves into `rtb.flow.workspace_paths` — the module that
already exists for exactly this purpose and already carries the R2-D junction
lesson — and all call sites use that one implementation.

**Correction (round 3, cross-agent Judgment Day, parent-verification
follow-up):** this document originally claimed "No behavior change for the
existing callers." That claim is FALSE, and the tightening it describes is
INTENDED, not accidental. `scaffold_project()`'s new ancestor guard refuses a
junctioned `workspace_root` that `main` silently accepted; `rtb.flow.
authoring.register_strategy_design()` calls `scaffold_project()` (step 5 of
its own docstring, which already documents `ProjectLayoutError` propagating
from that call), so a `register_strategy_design` request through the MCP
`AUTHOR_STRATEGY` surface that used to succeed against a junctioned
`workspace_root` now fails closed. This is the CORRECT, intended outcome —
refusing a junctioned trusted root is consistent with this project's own R2-D
stance (a Windows junction is exactly as dangerous as a symlink and needs no
elevated privilege to create) — kept deliberately rather than weakened. The
`ProjectLayoutError` this raises through `register_strategy_design` is not a
new, undocumented exception type reaching that boundary: `scaffold_project()`
already raised `ProjectLayoutError`/`KernelIntegrityError` through this exact
call path before this change (an unsafe `candidate_id`, a missing kernel
file) and `register_strategy_design`'s own docstring already documented that.
The MCP adapter (`rtb.mcp.authoring`) already catches the broad `FlowError`
ancestor (`except (FlowError, ValidationError)`), not the narrower
`WorkspacePathError` `authoring.py`'s OWN checks raise, so no raw exception
crosses the tool boundary and the structured `{"status": "error", "error":
"ProjectLayoutError", ...}` result differs only in its `"error"` field's
exact type name from a `WorkspacePathError` refusal, never in shape.

### D5 — byte-exact writes everywhere, matching the sanctioned writer

`generation.py`'s `write_text()` calls inherit Python's newline translation, so
the bytes MetaEditor compiles are never the bytes `run_static_checks` analysed,
and a source already carrying CRLF is written with doubled carriage returns.
`authoring.write_project_file` already uses `write_bytes`; `traceability.
write_traceability` already opens with `newline=""`. `generation.py` becomes
consistent with both.

### D6 — the reserved-name guard lives with the other path guards

Windows reserved device names (`con`, `aux`, `nul`, `prn`, `com1`..`com9`,
`lpt1`..`lpt9`) satisfy `_CANDIDATE_ID_PATTERN` and crash `mkdir()` with a raw
`NotADirectoryError` instead of the documented `ProjectLayoutError`.
`authoring.py`'s `_DESIGN_ID_PATTERN` is the identical regex, so the same input
reaches the same crash from the MCP surface. The check goes into
`rtb.flow.workspace_paths` beside D4's helper, and both call sites use it.

## Defect ledger

| ID | Sev | Location | Defect | Decision |
|---|---|---|---|---|
| C1 | CRITICAL | `adapters.py:134,171,246` | Real compile returns a workspace `.ex5`; `run_backtest` refuses anything outside `<terminal>/MQL5/Experts` → real path can never reach SMOKE/SEMANTIC/GENERATED | D1 |
| C2 | CRITICAL | `generation.py:482,486,520,531` | Every exception exit bypasses `_fail()`, leaving a consumable ghost `.ex5` + manifest `"scaffolded"` | D2 |
| C3 | CRITICAL | `generation.py:481` | No guard on intermediate path components → junction gives arbitrary write + delete outside `workspace_root`, returning a normal `GENERATION_FAILED` | D4 |
| M1a | MAJOR | `adapters.py:128` | `copytree` outside the `try/finally` → partial staged copy leaks into the real terminal tree | move inside `try` |
| M1b | MAJOR | `adapters.py:116` | `project_dir.name == ''` collapses onto `dedicated_staging_root`; containment check passes vacuously → `_safe_rmtree` wipes the shared staging root | reject empty/non-safe segment |
| M2a | MAJOR | `generation.py:492,499,522,543,586` | `_fail(stage)` returns BEFORE `_repair(...)`, so the terminal failure message never reaches `feedback_history` → failed manifest ships `"feedback": []` | record terminal feedback before failing |
| M2b | MAJOR | `generation.py:482` | Kernel pin verified before compile and never again → `GENERATED` manifest freezes a hash matching no file in the workspace | re-verify after compile, before success |
| M2c | MAJOR | `generation.py:338-353` | `traceability.json` / `diagnostic_log.txt` survive a re-scaffold and a `GENERATION_FAILED`, still asserting `VERIFIED` | purge stale evidence on scaffold |
| M3 | MAJOR | `generation.py:288,358,361,481,553` | `write_text` newline translation → disk bytes ≠ analysed bytes; CRLF source doubled; disagrees with `write_project_file` | D5 |
| M4 | MAJOR | `generation.py:106` | Windows reserved device names crash untyped instead of `ProjectLayoutError`; same regex in `authoring.py:78` | D6 |
| W1 | WARNING | `adapters.py:255-267` | Diagnostic log chosen by date with no run correlation → may return another run's evidence | snapshot before run, require newer |
| W2 | WARNING | `adapters.py:80` | `_safe_rmtree` skips a FILE at the staged path → raw `FileExistsError` outside the documented taxonomy | remove file or fail typed |
| W3 | WARNING | `generation.py:349` | Stale purge keyed only on the current `strategy_id` → orphan `.ex5` of a previous strategy survives in a `failed` workspace | purge every `.mq5`/`.ex5` under `Experts/` |
| W4 | WARNING | `generation.py:468` | `feedback` carries only the last stage, contradicting the `tuple[StageFeedback, ...]` contract | thread bounded history |
| W5 | SUGGESTION | `generation.py:422` | `kernel_hashes` snapshotted once; a `kernel_root` revised mid-loop is undetected though the design says every iteration re-verifies against it | re-read per iteration |

## Delivery

Two commit-bounded units, because fifteen defects in one diff is unreviewable:

- **Unit 1 — containment and integrity** (`workspace_paths.py`, `generation.py`,
  `verification.py`): D2, D3, D4, D5, D6 → C2, C3, M2a, M2b, M2c, M3, M4, W3,
  W4, W5.
- **Unit 2 — the real adapter boundary** (`adapters.py`): D1 → C1, M1a, M1b, W1,
  W2.

## Definition of green

- `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q`
  at or above the 3252-passed baseline, zero tests deleted or weakened.
- `ruff check` clean.
- A new RED-first regression per ledger ID, each one failing against
  `main@17277ad5` and passing after.
- The structural source-scan safety test stays green (no forbidden trade literal
  enters `backend/src/rtb/`).
- Migrations 001-018 golden hashes untouched.

## Residual risk stated plainly

C1's fix cannot be fully validated offline. The unit tests can prove the `.ex5`
handed to `run_backtest` resolves under `<terminal>/MQL5/Experts` and that
`_relativize_expert` accepts it, but only the gated `@real_terminal` E2E can
prove MT5 actually loads an EA from a nested `Experts\rtb-generation\...` path.
That test exists and remains unexecuted. Until it is run once against the
provisioned `research_01` terminal, C1 is repaired-but-unproven, and this
document says so rather than implying otherwise.

## Round 3 — defects the round-1/round-2 fixes themselves introduced

Two blind judges plus an independent parent-verification pass found 9
defects caused by the round-1/round-2 fixes above, not by the original
codebase. Pattern: 7 of the 9 trace to the two decisions that invented NEW
machinery — `_abort()` (C2) and `_stage_ex5_for_backtest()` (D1) — rather
than reusing an existing pattern; D3/D4/D5/D6, which reused patterns already
in the module, produced zero. The new machinery in both cases repeated
defects already fixed elsewhere in this SAME change: D1's staging helper
reintroduced M1a's own unguarded-copy leak (closed on the compile side, one
function above it, in the SAME file); C2's `_abort()` reopened a variant of
C2's own "consumable ghost workspace" problem for exception classes its own
cleanup helper couldn't handle.

| # | Location | Defect | Fix |
|---|---|---|---|
| 1 | `generation.py`, C2 wrapper | `except Exception`, not `BaseException` — a `KeyboardInterrupt` bypassed `_abort()` entirely | `except BaseException` |
| 2 | `generation.py`, `_abort()` | Ran unguarded — a failure of its OWN cleanup (e.g. `_write_manifest`) REPLACED the exception the caller sees | Wrap `_abort()`'s whole body; any failure of its own is swallowed, the original exception always propagates |
| 3 | `generation.py`, `_unlink_ex5_if_safe()` | Caught only `ProjectLayoutError` — a locked/read-only `.ex5` (routine on Windows) still raised raw | Swallow the whole `OSError` class too — best-effort cleanup must never be the reason `_fail()`/`_abort()` fail |
| 4 | `generation.py` (regression) | A locked `.ex5` during ORDINARY budget exhaustion made this branch WORSE than `main`: raise → C2 catch → re-enter `_abort()` → same doomed unlink → raise again | Fixed by #2 + #3 together; proven with a dedicated regression test |
| 5 | `adapters.py`, `_stage_ex5_for_backtest()` | M1a reintroduced: `mkdir()`+`copyfile()` with no `try`/`finally` of its own — a failure inside it (before either caller's own `try:` block starts) leaked the staging directory into the real terminal tree | Own `try`/`except BaseException: cleanup; raise`, mirroring `make_real_compile_fn`'s M1a fix exactly |
| 6 | `adapters.py`, `_stage_ex5_for_backtest()` | Staging keyed on `Path(ex5_path).stem` (= `strategy_id`), not `candidate_id` — two candidates of the same strategy collided on one staging directory | Key on `project_dir.name` (`candidate_id`), derived the same way `make_real_compile_fn` already derives it |
| 7 | `adapters.py`, `_stage_ex5_for_backtest()` | D6 (reserved Windows device name guard) never wired into this path | `reject_reserved_windows_device_name()` on the same segment #6 now keys staging on |
| 8 | `adapters.py`, `make_real_diagnostic_fn()` | W1's freshness predicate (`current_mtime > previous_mtime`) is unsound — a same-tick rewrite can leave `st_mtime`/`st_mtime_ns` unchanged, discarding this run's own fresh log as stale | Snapshot `(size, mtime_ns)`; accept if new, size grew, or `mtime_ns` advanced; fail closed with a correlation-failure message otherwise |
| 9 | `generation.py`, `_write_manifest()` | Evidence block (`failed_stage`/`repairs`/`feedback`) gated on `failed_stage is not None` alone — `_abort()` passes no `failed_stage`, so every aborted manifest carried ZERO evidence, defeating D2's own reason for a separate status | Emit the evidence block whenever `repairs is not None` too (`_abort()` now always passes it) |

All 9 are RED-first regression-tested (`backend/tests/test_flow_generation.py`
`TestAbortCatchesEveryEscapingException`/`TestAbortNeverReplacesTheOriginal
Exception`/`TestUnlinkEx5SwallowsAnyOSError`/`TestLockedEx5DuringBudget
ExhaustionMatchesMainBehavior`/`TestAbortedManifestCarriesEvidence`;
`backend/tests/test_flow_adapters.py`
`TestStageEx5CleansUpAfterItsOwnFailure`/`TestStagingKeyedOnCandidateIdNot
StrategyId`/`TestStageEx5RejectsReservedWindowsDeviceName`/`TestDiagnosticLog
FreshnessPredicateIsSound`), and the original 15 ledger regressions were
re-run and confirmed still closed.
