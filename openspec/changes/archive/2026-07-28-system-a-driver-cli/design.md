# Design: System A Driver CLI (`python -m rtb.orchestrator`)

## Technical Approach

A pure composition root mirroring `rtb/mcp/__main__.py`'s discipline: read-only refusals first, `guard.approve()` before any side effect, stderr-only logging, every refusal operator-facing. Two new modules — a thin `__main__.py` (argparse + wiring) and `bootstrap.py` (config loading, identity resolution, outcome mapping — pure, fake-testable) — plus three additive SELECT-only storage methods. `run_candidate_pipeline()` (driver.py:1045) is called once, unchanged; its `PipelineOutcome` maps to one JSON document on stdout and an exit code.

## Architecture Decisions

| # | Decision | Choice | Rejected alternative | Rationale |
|---|---|---|---|---|
| D1 | Campaign resolution | VERIFIED: `Candidate.campaign_id` IS the INT row id (campaigns.py:172); `CampaignRepository.get()` is text-keyed (:725). Add public `CampaignRepository.get_by_row_id(row_id: int)` delegating to the existing private `_get_by_row_id` (:747) | `--campaign-id` operator flag cross-checked against the candidate | Additive SELECT-only method has precedent (`count_candidates_for_campaign`); a redundant flag can desync from the row and adds an operator error channel |
| D2 | Design lookup | Add `StrategyDesignRepository.get_by_candidate(candidate_row_id: int) -> StrategyDesignRecord \| None`; raises `StrategyDesignStateError` if >1 row matches. **Rationale corrected during apply:** this was written as "no UNIQUE on `candidate_id` verified — fail closed", which is FALSE. Migration 016 already created `strategy_designs_candidate_id_unique` (`schema.py:1717`), a partial `UNIQUE INDEX ... WHERE candidate_id IS NOT NULL`, so SQLite refuses a second committed row for the same candidate even via raw SQL bypassing this repository. The guard is kept as defence-in-depth against a future migration narrowing or dropping that partial index — NOT because the constraint is missing. It is unreachable through any real write today, which is why its test needs a connection wrapper that fakes only the one SELECT | `--design-id` flag + cross-check | The candidate→design binding already exists in the DB (`finalize_generated`, strategy_designs.py:146); a flag reintroduces a mismatch channel the DB already answers |
| D3 | Magic-number allocation | Bounded loop (3 tries): read `StrategyRepository.max_magic_number()` (new, `SELECT MAX`), candidate value = `(max or 0) + 1`, then `register()`. On `DuplicateMagicNumberError` re-read and retry; on `DuplicateStrategyVersionError` treat as concurrent resume (re-`get()` and reuse). Exhausted → REFUSED | Naive MAX+1 read-then-write; random/hash magic | `register()` (repositories.py:193) is the atomic authority: in-transaction uniqueness checks + schema UNIQUE mean the read/write race can only produce a typed refusal, never a duplicate row — uniqueness by construction. Random magics are opaque and unbounded-collision |
| D4 | First drive vs resume | `StrategyRepository.get(strategy_id, version)`: found → reuse row (refuse early if row `symbol`/`timeframe` contradict `--symbol`/`--period` — the same check ingest's `StrategyBindingMismatchError` would fail later); `KeyError` → D3 allocation. `strategy_id` comes from the design's `design_json` (`StrategyDesign.strategy_id`); version from `--strategy-version` (default 1) | Persisting identity elsewhere | The `strategies` row IS the persisted identity; resume = row exists. No schema change |
| D5 | Config file | `--config` (JSON) required every invocation. Top-level keys exactly `walk_forward`, `sensitivity`, `monte_carlo`, `optimization`, `smoke`, optional `oos_criterion` (string, default `"default"`). Unknown key at any level → REFUSED. `oos_criterion` resolves via a closed name registry `{"default": default_oos_criterion}` | Dotted-import-path callables; read-back-only resume | Import paths are an arbitrary-code-execution channel. Pure read-back cannot reconstruct `PipelineConfigs`: `SmokeConfig` and `oos_criterion` are never persisted (`campaign_robustness_configs` stores only 4 JSON columns, campaigns.py:1642). Cross-drive consistency is the driver's own `put_once` verify-compare (`RobustnessConfigMismatchError` → REFUSED exit) |
| D6 | JSON→config construction | New loader in `bootstrap.py`: per-section explicit-key check against `dataclasses.fields()`, lists→tuples, nested dicts→`ParameterPerturbation`/`OptimizationAxis`; each dataclass's own `__post_init__` validates values. NOTE: no `json_to_config()` exists anywhere (robustness_config_store.py deliberately omits it) — this is CREATED here | `Config(**section)` bare | Bare kwargs give a raw `TypeError` traceback; the launcher contract is actionable refusals naming section + key |
| D7 | Exit codes | 0 APPROVED, 1 FAILED (genuine failure), 2 usage error (argparse-owned), 3 REJECTED_BY_GATE, 4 INCONCLUSIVE, 5 REFUSED (refused-before-work: preflights, `GuardRefusal`, `UnsupportedEntryStateError`, `RobustnessConfigMismatchError`, identity refusals) | Reusing exit 1 for refusals (MCP precedent) | Operator is a machine; refused-vs-failed drives its rerun decision. Exit 2 stays argparse's |
| D8 | JSON contract | ALL outcomes (including REFUSED/FAILED) emit exactly one JSON document on stdout; only argparse usage errors (exit 2) bypass it — documented exception | SystemExit-to-stderr for refusals (MCP style) | Settled input 3: stdout must be machine-legible for every reachable outcome class |
| D9 | Retry hint | INCONCLUSIVE carries `retry_hint`: `"retry-may-help"` iff `attempts >= max_attempts` (retryable-exhausted), else `"retry-will-not-help"`; BEST-EFFORT — a nonretryable error preceded by retryable failures on the same step can hit `attempts == max_attempts` (models.py FIX-5) and misreport; verbatim `failure` stays authoritative | Parsing `failure` text | `PipelineOutcome` does not carry the classification; text-parsing is falser precision |
| D10 | Entry-state check | **REVISED — residual CLOSED.** The CLI pre-checks read-only against the driver's own `_ENTRY_STATES` frozenset, IMPORTED from `rtb.orchestrator.driver` (`driver.py:151`), before magic-number allocation or `register()`. A refused entry state therefore leaves NO `strategies` row. The driver's own raise stays as the second, authoritative barrier | (a) Delegating entirely to the driver and accepting an orphan `strategies` row; (b) restating the member list in the CLI | Both rejected. (b) is drift — the "claims a protection it doesn't provide" defect class migration 018 had to close. But (a) was a false dilemma: the CLI lives in the SAME package as the driver, so importing `_ENTRY_STATES` is an intra-package import, not a boundary violation. One authority AND no orphan row. A test pins that the check is driven by the imported constant, so adding a driver state cannot leave the CLI refusing what the driver now accepts |

## Data Flow

    argv → logging(stderr) → argparse → db preflight (ro) → registry
    → guard.approve() ── first side-effect boundary ──
    → db_connect (migrations) → Candidate(get) → Campaign(get_by_row_id)
    → design(get_by_candidate; require status GENERATED + code_sha256)
    → entry-state pre-check (driver._ENTRY_STATES, live read)
    → config file parse → verify-compare vs persisted canonical config
    → artifacts composition (is_file preflight) → usage composition (clock)
    ── first DURABLE WRITE below this line ──
    → strategy identity (D4/D3, register())
    → run_candidate_pipeline() → PipelineOutcome → one JSON on stdout + exit code

This diagram is pinned by `_PREFLIGHT_STEPS` in
`backend/tests/test_orchestrator_launcher.py`, which asserts exact list
equality against the observed call order — so a reorder fails loudly
rather than silently drifting from this prose.

Two corrections were made here after review, both because the diagram had
drifted from the implementation it describes:

1. **`config file parse` used to sit BEFORE `guard.approve()`.** It does
   not and must not: parsing is worthless before the terminal is known to
   be `research`, and `approve()` is the boundary that refuses a
   non-`research` terminal before the process opens the operator database
   at all.
2. **`strategy identity` used to sit BEFORE `artifacts/usage composition`.**
   That was the ordering the review flagged as a defect and the code
   already fixed: `register()` owns its own `BEGIN IMMEDIATE`/`COMMIT`, so
   placing it ahead of two pure, refusal-capable checks meant a refusal
   exited `5` — spec-defined as "no side effect occurred" — with a magic
   number durably allocated. The fix moved the composition steps above the
   write; this diagram lagged behind, and a maintainer following it would
   have reintroduced the defect.

`CandidateArtifacts`: `mq5_path`/`ex5_path` = `--workspace-root/<design_id>/Experts/<strategy_id>.{mq5,ex5}` (verification.py:206-217 layout; default root `DEFAULT_WORKSPACE_ROOT`); `code_sha256` from the design row; `symbol`/`period` flags. Existence preflight: `GENERATED` entry requires the `.mq5`; later states require the `.ex5`. `CampaignUsage`: all four count fields from the persisted candidate row (already minted — no `+1`), `elapsed_runtime_seconds` = `now − campaign.created_at_utc` (usage.py timestamp-parse precedent).

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/orchestrator/bootstrap.py` | Create | Config loader (D5/D6), identity resolution (D3/D4), artifacts/usage composition, outcome→JSON/exit mapping |
| `backend/src/rtb/orchestrator/__main__.py` | Create | argparse + preflights + `approve()` + wiring, mirroring `rtb/mcp/__main__.py` |
| `backend/src/rtb/storage/campaigns.py` | Modify | Additive public `get_by_row_id()` |
| `backend/src/rtb/storage/repositories.py` | Modify | Additive `max_magic_number()` |
| `backend/src/rtb/storage/strategy_designs.py` | Modify | Additive `get_by_candidate()` |
| `backend/tests/test_orchestrator_launcher.py` | Create | Bootstrap/refusal/exit-code/JSON tests vs fakes (mirrors `test_mcp_launcher.py`) |
| `backend/tests/test_orchestrator_bootstrap.py` | Create | Config-loader + allocation + mapping unit tests |

## Interfaces

CLI: `--candidate-id --db --registry --terminal-id --config --symbol --period` required; `--workspace-root --strategy-version --max-attempts --tracking-root --tick-pin-terminal-dir` optional.

Stdout JSON (exact fields): `kind` (`APPROVED|REJECTED_BY_GATE|INCONCLUSIVE|REFUSED|FAILED`), `exit_code` int, `candidate_id` str|null, `campaign_id` (public text)|null, `final_state` str|null, `stopped_at` str|null, `failure` str|null, `attempts` int|null, `oos_backtest_id` int|null, `strategy` `{strategy_id, version, magic_number}`|null.

`retry_hint` is the one CONDITIONAL key: it is present only when `kind == "INCONCLUSIVE"` and is OMITTED entirely otherwise — not emitted as `null`. (An earlier draft of this table listed it as `str|null` alongside the always-present fields; that was wrong and is corrected here to match the spec's own "when the document has `kind: INCONCLUSIVE`, it MUST include one additional field" wording, which the implementation follows.) A consumer must therefore test for the key's presence, not for a non-null value. Every other key above is always present, `null` where inapplicable, so the document's shape is otherwise stable across outcome classes.

## Testing Strategy

| Layer | What | Approach |
|---|---|---|
| Unit | Config loader fail-closed (unknown key, bad section, criterion name); allocation loop incl. `DuplicateMagicNumberError` retry + concurrent-identity resume; resume identity reuse + symbol/timeframe refusal; usage/artifacts composition; outcome→exit/JSON map incl. D9 edge | Pure functions, in-memory SQLite |
| Integration | Refusal ordering, exit codes, single-JSON-document stdout, stderr-only logging | Fake driver fn + fakes, `capsys` |
| E2E | Real MetaEditor/tester drive | Gated (`real_terminal`), unexecuted — program-wide residual |

## Threat Matrix

Process-integration boundary exists (new process entrypoint). Matrix rows: Documentation-like paths — N/A (no file classification; fixed `Experts/*.mq5|ex5` layout under a containment-checked root). Git repository selection / Commit state / Push state / PR commands — all N/A (no VCS/PR automation). Applicable process-integration cases (carried to tasks as RED tests): stdout purity (exactly one JSON document, logs never on stdout), refusal-before-side-effect ordering, `approve()` before registration/`db_connect`.

## Migration / Rollout

No schema change, no migration (verified: all three storage additions are SELECT-only). Rollback = delete new files + revert three additive methods.

## Review Workload

Honest forecast: ~350–450 authored lines per new module in this repo's docstring-heavy style, plus ~60 storage, plus ~500–700 tests → **~1200–1500 total; cannot fit 400**. Slice boundary (chained PRs): **PR1** `bootstrap.py` + storage methods + unit tests (no entrypoint, inert); **PR2** `__main__.py` + launcher tests. Each slice likely still Medium-High vs 400 — `sdd-tasks` should forecast and may split PR1 (config loader vs identity).

## Open Questions

None blocking. Escalate in tasks if PR1 must split further.
