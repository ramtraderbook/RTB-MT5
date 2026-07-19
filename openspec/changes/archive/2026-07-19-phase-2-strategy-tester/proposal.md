# Proposal: Phase 2 — Strategy Tester Runner (Minimal Safe Vertical)

## Intent

System A needs real MT5 Strategy Tester runs: compile EA → one backtest → parsed report. Donor: psyb0t/mt5-httpapi (native terminal64.exe launch; Docker/QEMU layer dropped). Critical driver (#2843): spawning terminal64.exe bypasses the entire Phase 1 Python-API safety stack — a spawned terminal can log in and trade for real. **Requirement #1 (non-negotiable ordering): the safety guard is built and enforced BEFORE any launch capability exists.**

## Scope

### In Scope
1. **Tester launch guard** (built first): before spawning terminal64.exe/metaeditor64.exe, validate the target is a `research`-mode entry in the Phase 1 registry (`rtb.registry`); refuse `audit_readonly` (Darwinex demo/real) terminals; refuse terminals with live-account credentials; fail closed on ambiguity.
2. **Compile**: `.mq5` → `.ex5` via MetaEditor subprocess; capture logs; verify output.
3. **Single backtest**: tester-section-only `.ini` + `.set`, terminal64.exe tester launch (subprocess, timeout, isolated per-job dir), verify report.
4. **Report parsing**: structured metrics + per-deal data (frozen dataclasses, Phase 1 style).
5. **Process abstraction**: dependency-injected subprocess launcher — fully testable with zero terminals installed; real-terminal E2E marked, skipped by default.

### Out of Scope (deferred)
- Later Phase 2 slices: optimization modes 1/2/3 + result parsing; job queue/concurrency; walk-forward; sensitivity; custom symbols/tick randomization.
- Phase 4: campaign state machine, OOS write-once lock. Phase 5: robustness engines.

## Capabilities

### New Capabilities
- `tester-launch-guard`: research-mode-only, fail-closed validation gating every spawn.
- `tester-process-control`: injectable launcher (timeout, isolated job dirs, log capture).
- `ea-compilation`: MetaEditor compile with log capture and output verification.
- `backtest-single-run`: tester-only config generation + one-shot run producing a report.
- `backtest-report-parsing`: report → metrics and deal records.

### Modified Capabilities
None — `terminal-registry` and `terminal-permissions` consumed as-is.

## Approach

New package `backend/src/rtb/tester/`: guard → config gen → process control → runners → parser. All spawns route through the guard (single choke point, no bypass API). MT5 Strategy Tester stays the single source of truth — no Python backtest engine. Forward constraints stated, not built: tick data pinned/versioned per campaign; OOS lock in Phase 4.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/tester/` | New | Guard, config gen, process control, runners, parser |
| `backend/src/rtb/registry/` | Reused | Mode lookup (unchanged) |
| `backend/tests/` | New | Fake-launcher unit tests; gated E2E |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Guard bypass via direct subprocess | Med | Single choke point; tests assert no unguarded spawn |
| Report format drift across MT5 builds | Med | Fixture-based parser tests; explicit parse failures |
| Real path untested (no terminal here) | High | DI launcher + fixtures; documented gated E2E |
| Hung terminal64.exe | Med | Timeout + kill; isolated job dirs |

## Rollback Plan

Delete `backend/src/rtb/tester/` + its tests. Phase 1 untouched; no migrations or config-schema changes.

## Dependencies

- Phase 1: `terminal-registry`, `terminal-permissions` (research mode already declares compile/backtest).
- Donor reference: psyb0t/mt5-httpapi (WTFPL).

## Success Criteria

- [ ] No code path spawns terminal64.exe/metaeditor64.exe without guard approval; `audit_readonly`/ambiguous targets refused fail-closed — proven by tests.
- [ ] Compile + backtest flows produce verified artifacts (`.ex5`, report) via injected launcher.
- [ ] Parser yields metrics + deals from fixture reports.
- [ ] Suite passes with zero terminals installed; E2E exists, skipped by default.
