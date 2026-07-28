# Tasks: System A Driver CLI (`python -m rtb.orchestrator`)

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~1200-1500 total (design's own honest forecast) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR1a -> PR1b -> PR2 (stacked to main, in order) |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

Design's PR1 (`bootstrap.py` + storage + unit tests) does not fit 400 lines as one slice, so it is split further per design's own note ("may split PR1: config loader vs identity"). PR2 remains a single slice per the user-decided boundary, but its own forecast is High (~650-850 lines) and may need maintainer attention at apply time; that decision is out of this task's scope to re-derive.

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| PR1a | Storage additions + config loader (inert) | PR1a -> main | `./.venv/Scripts/python.exe -m pytest backend/tests/test_storage_campaigns.py backend/tests/test_storage_repositories.py backend/tests/test_storage_strategy_designs.py backend/tests/test_orchestrator_bootstrap.py -q` | N/A — bootstrap.py has no caller until PR2 | Revert 3 storage methods + config-loader section of `bootstrap.py` + their tests; no schema change |
| PR1b | Identity resolution + artifacts/usage + outcome mapping (still inert) | PR1b -> main (based on PR1a) | `./.venv/Scripts/python.exe -m pytest backend/tests/test_orchestrator_bootstrap.py -q` | N/A — same reason as PR1a | Revert this section of `bootstrap.py` + its tests; PR1a's methods stay intact and still unused |
| PR2 | `__main__.py` activation + launcher tests | PR2 -> main (based on PR1b) | `./.venv/Scripts/python.exe -m pytest backend/tests/test_orchestrator_launcher.py -q` | N/A — real-terminal drive is the program-wide gated E2E residual; fake-backed launcher suite is the closest available proof | Delete `__main__.py` + its test file; `bootstrap.py`/storage stay inert exactly as before, per proposal's Rollback Plan |

## Reconciliation Notes (read before implementing)

- **Retry hint field name**: spec left it unnamed ("one additional field"); design D9 names it. Reconciled name: **`retry_hint`**, values `"retry-may-help"` / `"retry-will-not-help"`.
**All three conflicts below were DECIDED by the orchestrator and `spec.md`
and `design.md` have ALREADY been reconciled in place. Implement what the
artifacts now say; there is nothing left to reconcile at task 8.5.**

- **Exit codes — SETTLED as `0` APPROVED / `1` FAILED / `2` argparse / `3` REJECTED_BY_GATE / `4` INCONCLUSIVE / `5` REFUSED** (design D7's mapping). The spec's earlier `1=REJECTED_BY_GATE` is gone. Rationale now recorded in the spec: exit `1` is the universal generic-failure convention, so giving it to a NORMAL outcome would make `set -e`, CI steps, and `&&` chains report a working pipeline as broken.
- **Stdout JSON — SETTLED as design D8**: EVERY reachable outcome, including REFUSED and FAILED, emits exactly one JSON document on stdout. The single exception is an argument-shape error (exit `2`), which dies inside argparse before launcher code runs. The operator is an LLM parsing stdout; empty stdout on refusal would force it to parse English prose from stderr.
- **D10 — REVISED, residual CLOSED. Do NOT implement the orphan-row residual.** The launcher DOES pre-check the entry state before magic-number allocation, and it does so by **importing** `_ENTRY_STATES` from `rtb.orchestrator.driver` (`driver.py:151`) — never by restating the member list. The launcher is in the same package, so this is an intra-package import, not a boundary violation. This satisfies the design's anti-drift objection (one authority) AND the spec's no-orphan-row requirement simultaneously; the earlier framing treated them as mutually exclusive, which was a false dilemma.

## Phase 1: PR1a — Storage Additions (targets `main`)

- [x] 1.1 `backend/src/rtb/storage/campaigns.py`: add public `CampaignRepository.get_by_row_id(row_id: int) -> Campaign` delegating to existing `_get_by_row_id` (D1).
- [x] 1.2 `backend/src/rtb/storage/repositories.py`: add `StrategyRepository.max_magic_number() -> int | None` (`SELECT MAX(magic_number) FROM strategies`).
- [x] 1.3 `backend/src/rtb/storage/strategy_designs.py`: add `StrategyDesignRepository.get_by_candidate(candidate_row_id: int) -> StrategyDesignRecord | None`; raise `StrategyDesignStateError` if >1 row matches (D2).
- [x] 1.4 [RED->GREEN] Unit tests for 1.1-1.3 in `test_storage_campaigns.py`, `test_storage_repositories.py`, `test_storage_strategy_designs.py`: found/not-found, and the >1-match ambiguity case for 1.3.

## Phase 2: PR1a — Config Loader (targets `main`, same slice as Phase 1)

- [x] 2.1 Create `backend/src/rtb/orchestrator/bootstrap.py` module skeleton with docstring mirroring `rtb/mcp/__main__.py`'s composition-root discipline.
- [x] 2.2 Implement JSON->`PipelineConfigs` loader (D5/D6): per-section explicit-key check against `dataclasses.fields()`, lists->tuples, nested dicts->`ParameterPerturbation`/`OptimizationAxis`; unknown key at any level -> a typed, actionable refusal naming section+key (never a bare `TypeError`).
- [x] 2.3 Implement the closed `oos_criterion` name registry `{"default": default_oos_criterion}`; unknown name -> typed refusal.
- [x] 2.4 [RED->GREEN] `backend/tests/test_orchestrator_bootstrap.py`: config loader — missing required section, unknown top-level key, unknown nested key, bad value rejected by a dataclass `__post_init__`, unknown `oos_criterion` name, default `oos_criterion` resolves.

## Phase 3: PR1b — Identity Resolution (targets PR1a's branch)

- [x] 3.1 `bootstrap.py`: implement identity resolution (D3/D4) — `StrategyRepository.get(strategy_id, version)`; found -> reuse, refusing if `symbol`/`timeframe` contradict `--symbol`/`--period`; `KeyError` -> bounded 3-try allocation loop via `max_magic_number()+1` then `register()`.
- [x] 3.2 Allocation loop: on `DuplicateMagicNumberError` for a launcher-derived value, re-derive and retry (bounded); for an operator-supplied value, refuse immediately, never retry.
- [x] 3.3 Allocation loop: on `DuplicateStrategyVersionError` mid-loop, treat as concurrent resume — re-`get()` and reuse rather than retry allocation.
- [x] 3.4 [RED->GREEN] Tests: first-drive derives+registers; resume reuses without re-registering; operator-supplied collision refuses without retry; derived collision retries bounded 3x then refuses; concurrent-resume via `DuplicateStrategyVersionError`; symbol/timeframe mismatch on a found row refuses.

## Phase 4: PR1b — Artifacts/Usage/Outcome Mapping (same slice as Phase 3)

- [x] 4.1 `bootstrap.py`: `CandidateArtifacts` composition — `mq5_path`/`ex5_path` under `--workspace-root/<design_id>/Experts/<strategy_id>.{mq5,ex5}`; existence preflight (`.mq5` for `GENERATED` entry, `.ex5` for later states).
- [x] 4.2 `bootstrap.py`: `CampaignUsage` composition — 4 fields from the persisted candidate row + `count_candidates_for_campaign()`; `elapsed_runtime_seconds = now - campaign.created_at_utc`.
- [x] 4.3 `bootstrap.py`: outcome->JSON/exit mapping (D7/D8/D9) — build the exact stdout field set (`kind, exit_code, candidate_id, campaign_id, final_state, stopped_at, failure, attempts, oos_backtest_id, strategy, retry_hint`); `retry_hint` present only when `kind == INCONCLUSIVE`, `"retry-may-help"` iff `attempts >= max_attempts` else `"retry-will-not-help"`.
- [x] 4.4 [RED->GREEN] Tests: artifacts existence preflight both entry classes; usage composition against a fixed clock; outcome mapping for all 5 classes incl. the D9 edge case (nonretryable error preceded by retryable ones can hit `attempts == max_attempts` and misreport the hint — verbatim `failure` stays authoritative).
- [x] 4.5 Module docstring: mark the D9 `retry_hint` BEST-EFFORT (mirrors spec wording) and say why — `rtb.tester.errors` has no `BacktestLaunchError` transient subtype, so an environment fault and a genuine no-report failure share one classification. D10 is CLOSED, not residual: record that the entry-state pre-check imports the driver's `_ENTRY_STATES`.

## Phase 5: PR2 — CLI Surface (targets PR1b's branch)

- [ ] 5.1 Create `backend/src/rtb/orchestrator/__main__.py`; argparse: required `--candidate-id --db --registry --terminal-id --config --symbol --period`; optional `--workspace-root --strategy-version(default 1) --max-attempts --tracking-root --tick-pin-terminal-dir`.
- [ ] 5.2 Read-only `--db` preflight mirroring `rtb.mcp.__main__._preflight_db_path` (never creates/migrates).
- [ ] 5.3 `--registry` load via `rtb.registry.loader.load_registry`, operator-facing `SystemExit` on failure.
- [ ] 5.4 `rtb.tester.guard.approve()` call before any DB/filesystem side effect; unknown terminal id or non-`research` mode -> `SystemExit`, `db.connect()` never called.
- [ ] 5.5 [RED->GREEN] Tests: unknown `--terminal-id`, `audit_readonly` refused before `db.connect()` (spy asserting zero calls).

## Phase 6: PR2 — Candidate/Campaign/Design Resolution (same slice as Phase 5)

- [ ] 6.1 `db.connect()` (first side-effect boundary) then `CandidateRepository.get(candidate_id)`, read-only; unknown id -> `SystemExit`, no row written to any table.
- [ ] 6.2 `CampaignRepository.get_by_row_id(candidate.campaign_id)`, read-only.
- [ ] 6.3 `StrategyDesignRepository.get_by_candidate(candidate.id)`, read-only; require `status == GENERATED` and `code_sha256` present, else refuse.
- [ ] 6.4 [RED->GREEN] Tests: unknown `--candidate-id` refuses with zero writes; design not yet `GENERATED` refuses.

## Phase 7: PR2 — Entry-State, Config Verify, Magic-Number Ordering (same slice)

- [ ] 7.1 Config file parse via `bootstrap`'s loader; if `CampaignRobustnessConfigRepository(conn).get(campaign.id)` returns a row, verify-compare canonicalized JSON against it before magic-number allocation; mismatch -> refuse, no `strategies` row written.
- [ ] 7.2 [RED->GREEN] Tests: first drive for a campaign (no persisted row) proceeds; matching config on resume is a silent no-op; contradicting config refuses before any write.
- [ ] 7.3 Wire `bootstrap.resolve_strategy_identity(...)` — this is the launcher's own first write besides `db.connect()`/migrations.
- [ ] 7.4 Import `_ENTRY_STATES` from `rtb.orchestrator.driver` and pre-check the candidate's persisted state against it, read-only, BEFORE magic-number allocation or `StrategyRepository.register()`. Never restate the member list. On a miss, refuse with exit `5` and one stdout JSON. The driver's own raise remains the second, authoritative barrier.
- [ ] 7.5 [RED] Two tests: (a) a candidate at an unsupported entry state (e.g. `CANDIDATE_REJECTED`) is refused with NO `strategies` row registered and `run_candidate_pipeline()` never called; (b) monkeypatching the driver's `_ENTRY_STATES` to admit an extra state makes the launcher's pre-check admit it too — pinning that the check reads the driver's definition rather than a copy that could drift.

## Phase 8: PR2 — Pipeline Dispatch, Outcome Emission, Safety, Reconciliation (same slice)

- [ ] 8.1 Compose `CandidateArtifacts`/`CampaignUsage`/`PipelineConfigs`, call `run_candidate_pipeline()` unchanged, map `PipelineOutcome` -> stdout JSON + `sys.exit(exit_code)` via `bootstrap`'s mapping; `logging.basicConfig(stream=sys.stderr, force=True)` explicit.
- [ ] 8.2 [RED->GREEN] `backend/tests/test_orchestrator_launcher.py`: full refusal-ordering (7 preflight steps before first write); stdout purity (exactly one JSON document for every reachable class, per design D8 — including REFUSED/FAILED); exit-code taxonomy per design D7 (0 APPROVED / 1 FAILED / 2 argparse / 3 REJECTED_BY_GATE / 4 INCONCLUSIVE / 5 REFUSED); resume re-invocation dispatches from persisted state, never re-running a completed step.
- [ ] 8.3 Safety task: run `backend/tests/test_permissions.py::TestNoTradeCapabilityExists`; confirm `backend/src/rtb/orchestrator/__main__.py` and `bootstrap.py` are covered with zero scan-target-list change; assert `Capability`/`MODE_CAPABILITIES` byte-identical before/after import.
- [ ] 8.4 [RED] Threat-matrix RED tests carried from design: stdout purity (no stray bytes outside the single JSON document), refusal-before-side-effect ordering, `approve()` strictly before registration/`db_connect`.
- [ ] 8.5 Verify the implementation matches the ALREADY-reconciled delta spec (exit codes `0/1/2/3/4/5` per the Reconciliation Notes, all-outcomes-emit-JSON, `retry_hint` field name, imported `_ENTRY_STATES` pre-check). Do NOT edit the spec to match the code — if they disagree, the spec is authoritative and the code is wrong.
- [ ] 8.6 Full regression: `./.venv/Scripts/python.exe -m pytest -q` stays at 3622+N passed / 8 deselected; `./.venv/Scripts/python.exe -m ruff check backend/src backend/tests` stays clean.
