# Proposal: System A Driver CLI (`python -m rtb.orchestrator`)

## Intent

`rtb.orchestrator.driver.run_candidate_pipeline()` drives a candidate `GENERATED -> ... -> APPROVED_FOR_DEMO` and is complete, unit-tested, and live-E2E-green — yet has ZERO production call sites (verified: only `rtb/api/__main__.py` and `rtb/mcp/__main__.py` exist; no `[project.scripts]`; every in-tree mention is a docstring or test). `IDEA -> GENERATED` is operable via `python -m rtb.mcp`; the second half of System A is unreachable from any shipped process. Ship the composition root that makes it runnable. The operator is Claude Code driving a shell, so the output contract must be machine-legible.

## Scope

### In Scope
- `backend/src/rtb/orchestrator/__main__.py`, mirroring `rtb/mcp/__main__.py`: preflights, `guard.approve()` before side effects, every refusal an operator-facing `SystemExit`, stderr-only logging.
- Argument surface (one candidate per invocation; resume = re-invoke, driver re-reads persisted state).
- Output contract: one JSON result on stdout (`kind`, `final_state`, `stopped_at`, `failure`, `attempts`, `oos_backtest_id`); distinct exit codes for APPROVED, REJECTED_BY_GATE (normal outcome, not an error), INCONCLUSIVE, refused-before-work (incl. `UnsupportedEntryStateError`), genuine failure.
- Launcher tests mirroring `test_mcp_launcher.py`.

### Out of Scope
- Campaign sweeping (ordering/continuation policy would be new business logic).
- Campaign creation — `CampaignRepository.create()` also has zero production callers; a real, separate gap, named not fixed.
- Any change to the MCP tool surface or `permissions/factory.py` (ROADMAP: compile/backtest/optimize MCP tools are declaration-only BY DECISION).
- Any change to `run_candidate_pipeline()` itself; `[project.scripts]` (module invocation matches both precedents).

## Capabilities

### New Capabilities
- `orchestrator-cli-entrypoint`: the CLI composition root, its refusal ordering, and its machine-legible outcome contract.

### Modified Capabilities
- None (`research-orchestrator-driver` requirements unchanged).

## Approach

Wire what exists; per driver parameter, honestly sourced:

| Parameter | Source |
|---|---|
| `candidate` | DB: `CandidateRepository.get(candidate_id)` |
| `campaign` | DB, but `Candidate.campaign_id` is the INT row id while `CampaignRepository.get()` is public-text-keyed — resolution is a design decision |
| `strategy` | NOT persisted at mint (`strategies` rows first appear in `ingest_report()`): first drive needs `--strategy-version`/unique `--magic-number`; resume must reuse the same identity |
| `artifacts` | `code_sha256`/`strategy_id` from `strategy_designs`; mq5/ex5 paths derived from `--workspace-root` layout; `--symbol`/`--period` flags (MCP precedent) |
| `configs` | JSON config file: not loadable on first drive; `SmokeConfig` never persisted; `oos_criterion` is a callable. Driver's write-once `put_once` verify-compare enforces cross-drive consistency |
| `usage` | Derived from persisted candidate fields + `count_candidates_for_campaign()` + `campaign.created_at_utc` vs clock |
| `deps`/`retry_policy` | Library defaults (real tester fns) |
| `tracking`/`tick_pin_terminal_dir` | Optional flags, off by default |

Safety: research-mode only, `approve()`-gated; no new `Capability`; auto-covered by the whole-tree no-trade source scan.

## Affected Areas

| Area | Impact | Description |
|---|---|---|
| `backend/src/rtb/orchestrator/__main__.py` | New | Composition root + CLI + outcome contract |
| `backend/tests/test_orchestrator_launcher.py` | New | Bootstrap/refusal/exit-code tests against fakes |
| `openspec/specs/orchestrator-cli-entrypoint/` | New | Capability spec |

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| No `BacktestLaunchError` transient subtype: environment fault vs genuine no-report both classify `BacktestError` -> retried -> INCONCLUSIVE; one exit code must cover both, degrading the machine operator's rerun decision | Med | Surface driver `failure` text verbatim in JSON; name the gap, do not fix here |
| Manual `--magic-number` collides (`DuplicateMagicNumberError` at ingest) | Med | Refuse with actionable message; resume reuses persisted identity |
| Config-file/flag mismatch vs campaign's canonical persisted config | Low | Driver's existing verify-compare refuses; surface as refused-before-work |

## Rollback Plan

Delete the new `__main__.py`, its tests, and the new spec. No schema, API, MCP, or driver change to revert.

## Dependencies

- None new; existing `rtb.tester.guard`, registry loader, storage repositories.

## Success Criteria

- [ ] One command drives a minted candidate to a terminal outcome against a research terminal.
- [ ] Exit codes distinguish the five outcome classes; stdout parses as a single JSON document.
- [ ] Structural no-trade scan and `Capability`/`MODE_CAPABILITIES` byte-identical before/after.
