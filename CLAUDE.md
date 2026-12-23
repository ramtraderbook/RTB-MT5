# CLAUDE.md — RTB-MT5

Guide for AI coding and operator sessions. Treat repository code and current
specifications as authoritative; verify claims before relying on them.

## Project purpose

MT5 is the single source of truth for account, history and market data.
System A is an automatic research factory: it advances authorized research
through native validation, with approval, rejection or an actionable stop as
possible outcomes. System B is human-controlled demo/real trading and on-demand
read-only audits; this codebase does not continuously control live trading.

The user owns the strategy idea, asset, timeframe, risk, windows and objective.
AI translates that intent into a typed strategy and MQL5 and interprets persisted
evidence. The program owns operational validation, stage execution and computed
outcomes. AI must never invent routing, paths, verdicts or metrics. Automatic
continuation remains inside frozen authority, policy, budgets and checkpoints.

## THE SAFETY INVARIANT

No trade/order-mutation tool is ever constructed for a `research` or
`audit_readonly` terminal, in this phase or any later phase of the roadmap.
This is enforced structurally:

1. `mt5client` never defines, imports or exposes a method that places, modifies
   or closes an order or position; that code does not exist in this backend.
2. The `Capability` enum has no trade/order-mutation member, so no such
   capability can be granted.
3. The MCP server registers tools exclusively through
   `permissions.factory.build_toolset(cfg)`, derived from terminal mode; no
   other registration path exists.
4. A structural source-scan test forbids MT5 order-mutation symbols under
   `backend/src/rtb/`.

Never add a trade method even for testing. Flag any request that contradicts
this invariant instead.

## Declared non-goals

Consult [docs/NON-GOALS.md](docs/NON-GOALS.md) before reporting a deliberate
non-goal as a defect. These are decisions with reversal conditions, not safety
invariants. Do not harden a non-goal with a guard test.

## Current maintenance stage

The project-local Pi edit safeguard is paused through the native project
extension exclusion `-extensions/rtb-boundary.ts` in `.pi/settings.json`.
Normal Pi may edit requested code and run existing checks without repeated
per-file approval. This does not authorize unrelated refactors, weaker economic
criteria, campaigns, trading, historical-data mutation, foreign-process control,
publication or OS/global configuration changes.

Only a future explicit user decision may re-enable the safeguard: remove that
exact exclusion from the settings and run `/reload`, preserving all other
entries. The guard is cooperative, not OS isolation. Do not activate it
implicitly or describe its protected-session draft as verified operation.

## Toolchain

- Python is pinned to 3.14; never silently widen or change the pin.
- Use the root virtual environment and its locked dependencies. Install the
  pinned uv tooling as documented in the project setup, then run
  `uv sync --locked --all-extras`; use `uv lock --check` to check the lock.
- On Windows invoke backend tools with `./.venv/Scripts/python.exe` or activate
  that environment first. Do not substitute an ad-hoc editable install.
- The root `.venv` is shared by concurrent sessions. Never manually install,
  uninstall or upgrade its packages with `pip` or `uv pip`, or use `uv add` or
  `uv remove` without an authorized dependency change. Change it only with
  `uv sync --locked --all-extras` from the repository root; omitting
  `--all-extras` removes extras and breaks other sessions.
- A `ModuleNotFoundError` for a locked dependency (for example `anyio` under
  `rtb.mcp`) is an environment fault, not a code regression. Confirm with
  `uv sync --locked --all-extras --dry-run`, then repair with the same command
  without `--dry-run`. Do not diagnose test failures until it is complete.
- Worktrees under `.worktrees/` running long suites or needing isolation use
  their own environment, for example
  `UV_PROJECT_ENVIRONMENT=<worktree>/.venv-<name> uv sync --locked --all-extras`,
  then point the worktree `.venv` at it. Before removing a worktree, remove any
  `.venv` or `frontend/node_modules` junction with `rmdir` first so shared
  targets are not deleted.
- React, Vite and TypeScript live under `frontend/` and have a separate test
  runner.

## Running the program

There are six backend composition roots. The examples use placeholders for
operator-supplied values and do not themselves grant authorization. Initialize
or capture only when explicitly appropriate; never point a maintenance command
at an unintended database.

```bash
# API: serves an existing database; initialize it separately when needed.
./.venv/Scripts/python.exe -m rtb.api --db research.db --registry config/terminals.yaml

# Approved bundle export: requires an actually approved candidate.
./.venv/Scripts/python.exe -m rtb.approved --candidate-id <candidate-id> --db research.db

# Doctor: diagnose readiness with the supplied paths.
./.venv/Scripts/python.exe -m rtb.doctor --registry config/terminals.yaml --database research.db --pipeline <pipeline.json>

# MCP: research values may come from the active binding.
./.venv/Scripts/python.exe -m rtb.mcp --terminal-id <terminal-id> --db research.db --registry config/terminals.yaml

# Driver: select the OOS confirmation value under the operator's authority.
./.venv/Scripts/python.exe -m rtb.orchestrator --candidate-id <candidate-id> --db research.db --registry config/terminals.yaml --terminal-id <terminal-id> --config <pipeline.json> --symbol <symbol> --period <period> --tick-pin-terminal-dir <terminal-dir> --oos-spend-confirmed <true-or-false>

# Reporting: read persisted evidence and render available robustness stages.
./.venv/Scripts/python.exe -m rtb.reporting robustness --db research.db --candidate-id <candidate-id> --symbol <symbol> --period <period> --stage all
```

A bound research MCP launch requires a campaign, symbol, period, evidence dates,
minimum trades and staging root from flags or the binding. Unattended mission
preparation can start the research MCP unbound, without those values. Explicit flags win;
`--no-active-binding` ignores the file for a self-contained invocation.
Audit-readonly mode never reads the research binding and refuses research-only
flags passed explicitly. Research mode connects to MT5 lazily; invoking a
research read tool attaches MT5 and can leave a terminal running, which the
tester launch guard then refuses as foreign for smoke, semantic, mint or
backtest work. Close only the specific research terminal the readiness panel
identifies; never kill every `terminal64.exe`. Evidence dates must be
disjoint from the campaign's OOS window. The driver requires its config and
tick source on every invocation. A false OOS confirmation permits eligible
pre-OOS work and pauses before the holdout.

The API listens at `http://127.0.0.1:8010`; Vite serves
`http://localhost:5183` with `strictPort`. The Windows dev launcher can restart
both services, inspect status, restart one service, or bind a campaign:

```bash
./.venv/Scripts/python.exe scripts/dev.py
./.venv/Scripts/python.exe scripts/dev.py --status
./.venv/Scripts/python.exe scripts/dev.py --only api
./.venv/Scripts/python.exe scripts/dev.py --bind-campaign <campaign-id>
```

Before starting the API, the launcher attempts the isolated-database upgrade
from the configured final-results sources, using verified backups and work
copies; the operational database is excluded. Failed or unsafe upgrades are
reported and skipped. The same command then deletes automatic
`isolated-upgrade-<stamp>` backup runs whose stamp is older than 15 days, never
a run that still holds the only copy of an original; do not rely on older
automatic backups surviving a restart. It never kills an unrelated process by
port.

`config/active-research.json` is the per-machine next-start binding. Bind
explicitly; campaign creation does not activate it. The CLI derives the values
from the campaign, including the training window clamped before OOS. An open
research MCP session switches immediately with `bind_campaign`; a failed switch
retains its previous authority. HTTP binding updates the next-start file.

## Package map

Paths below are relative to `backend/src/rtb/`. The API must never import
`rtb.tester`, `rtb.mcp`, `rtb.permissions` or `rtb.reporting`; serve generated
files instead. The tester boundary is checked at runtime too, so a transitive
import (for example through an eager package `__init__`) also fails
`backend/tests/test_permissions.py`; move shared helpers into a leaf module
instead of deferring the import. Explicitly marked no-rtb leaves must not
import `rtb`.

| Package | Responsibility |
|---|---|
| `analytics/` | Deterministic deal, performance and search-cost analytics. |
| `api/` | Loopback HTTP API and read projections. |
| `approved/` | Approved demo bundle export. |
| `audit/` | System B read-only audit. |
| `campaign/` | State machine, limits, frozen gates and campaign evidence. |
| `causality/` | Causal evidence models and validation. |
| `doctor/` | Readiness diagnosis and profile capture. |
| `flow/` | Typed design, static/semantic verification and candidate minting. |
| `mcp/` | MCP composition, sessions and research workflow adapters. |
| `mission/` | Unattended mission contracts and capability catalog. |
| `mt5client/` | Read-only MT5 connection and observations. |
| `operator_jobs/` | Durable job admission, supervision, projections and recovery. |
| `optimization/` | In-sample search, profiles and shortlist selection. |
| `orchestrator/` | Native candidate driver and CLI. |
| `permissions/` | Mode-derived capabilities and tool factory. |
| `portfolio/` | Portfolio selection and returns. |
| `registry/` | Typed terminal registry. |
| `reporting/` | Backtest, comparison and robustness report generation. |
| `requests/` | Durable research request models and service. |
| `robustness/` | Monte Carlo configuration, costs and simulation. |
| `sensitivity/` | Parameter-sensitivity analysis. |
| `storage/` | SQLite migrations, attestation and repositories. |
| `strategy_library/` | Immutable version authority, publication and reuse. |
| `telemetry/` | Structured observations and timing. |
| `tester/` | Compilation, backtesting, native reports and execution evidence. |
| `tracking/` | Experiment tracking. |
| `walkforward/` | Walk-forward configuration and execution. |

Root modules (same directory):

| Module | Responsibility |
|---|---|
| `approved_location.py` | Shared approved-bundle location. |
| `backtest_snapshot.py` | Additive full-window backtest evidence. |
| `backtest_snapshot_analysis.py` | Retained backtest derivations. |
| `backtest_snapshot_contract.py` | Versioned snapshot read contract. |
| `broker_clock.py` | Broker clock rules and UTC conversion. |
| `campaign_creation.py` | Shared profile-bound campaign creation authority. |
| `campaign_schema.py` | Campaign creation form descriptors. |
| `campaign_scope.py` | Canonical campaign evaluation scope. |
| `candidate_states.py` | Candidate-state graph; no-rtb leaf. |
| `causal_manifest.py` | Causal dependency manifest validation. |
| `clock.py` | Timestamp provenance. |
| `dependency_timeframes.py` | Chart-relative authored dependency contracts. |
| `evaluation_dataset.py` | Evaluation dataset manifest authority. |
| `execution_receipt.py` | Canonical persisted receipt primitives. |
| `execution_receipt_snapshot.py` | Persisted receipt validation. |
| `exploratory_receipt_snapshot.py` | Non-decisive receipt snapshot. |
| `fidelity.py` | Closed research-funnel fidelity policy. |
| `final_results_sources.py` | Read-only final-results source declarations. |
| `identifiers.py` | Public identifier validation; no-rtb leaf. |
| `jobs_root.py` | Default tester jobs location. |
| `m1_capacity.py` | Owned-terminal M1 capacity admission. |
| `native_report.py` | Native MT5 report parsing. |
| `native_report_analysis.py` | Native report statistics and value types. |
| `native_report_performance.py` | Parsed report performance seam. |
| `native_report_trades.py` | Round-trip trades and balance curve. |
| `oos_metrics.py` | OOS metrics parsing; no-rtb leaf. |
| `oos_outcome_explanation.py` | Shared persisted OOS decision explanation. |
| `oos_sample_advisory.py` | Read-only OOS sample advisory. |
| `owned_process.py` | Windows Job Object subprocess ownership. |
| `pipeline_config.py` | Pipeline profiles and fidelity validation. |
| `policy_admission.py` | Monte Carlo declaration admission. |
| `process_inventory.py` | Read-only Windows process inventory. |
| `real_tick_admission.py` | Authenticated real-tick coverage admission. |
| `report_archive_binding.py` | Local backtest HTML identity binding. |
| `report_assets.py` | Report asset resolution. |
| `report_errors.py` | Shared report error hierarchy. |
| `reports_root.py` | Report paths and shared projections; no-rtb leaf. |
| `research_binding.py` | Research session binding; no-rtb leaf. |
| `serialization.py` | Shared JSON serialization; no-rtb leaf. |
| `tester_log_retention.py` | Research terminal journal retention. |
| `trade_ledger.py` | Read-only round-trip trade ledger for final-results reports. |

## Operator protocol

Before authoring, call `check_prior_attempts`; its `measured_count`, not its
registration count, identifies a structurally matching family that spent
measurement. Also inspect `cross_source`: a nonzero `total_measured_count`
requires the same decision, and unverified sources are not zero. Unattended
`prior_family_policy` controls measured matches (`stop` by default); the separate
`prior_family_unverified_policy` controls unverified evidence (`stop` when absent
or null, or explicit `allow`). Allowing one does not allow the other. External
counts are summed per source, including copies with identical public IDs.
Runner `server.prior_sources` and `server.operational_db` (or compact `paths`)
are optional paths confined to `local_root`. Cross-source lookup takes the
existing dispatch lock while copying and querying snapshots; many sources can
therefore delay other dispatches. The research MCP reads the checkout's
`config/final-results-sources.json` by default; `--prior-sources` overrides it.
An absent registry reports `configured: false` and limits the lookup to the
current database. Report identity, outcome and swept coverage without reading
prior results to tune the new design. Before preparing MQL5 for a new or
materially changed interpretation, present its exact identifier and revision,
with action and no-trade examples, and obtain explicit human approval as
specified in [docs/AUTHOR_INTENT_CONFIRMATION.md](docs/AUTHOR_INTENT_CONFIRMATION.md).
This approval grants no execution authority.

Choose the operating mode at campaign creation. `acompañado` is the default and
retains human checkpoints. `desatendido` requires all applicable decisions,
OOS-spend authorization, pins and budgets declared in advance; continue within
that frozen authority and stop on a native gate, fault, limit, missing decision
or user-selected checkpoint. Never silently switch modes.

The mode maps onto write-once creation controls; naming the mode alone installs
nothing. Accompanied campaigns opt into screening (`screening_opt_in=true`) and
confirm OOS spending on each drive. Unattended campaigns are created with
`screening_opt_in=false`, a recorded OOS-spend authorization, a pipeline that
declares `funnel-v1`, and every other pin fixed; verify the persisted
`funnel-v1` pin right after creation. `screening_opt_in` is immutable: a campaign
created without it can never be opted in, and recovery is a new campaign.

Standing RUN defaults are recorded in [docs/RUN_DEFAULTS.md](docs/RUN_DEFAULTS.md);
invoking them in a launch message is what selects `desatendido` and authorizes
the single OOS look of each mission, never the document alone. Native gates and
stop policies remain. At closure of every RUN, show the cumulative table printed
by `scripts/ea_runs_summary.py --campaign-id <id>` plus 2-3 lines of reading,
without choosing parameters from the table; the script does not write those
lines.

The four operator decisions are:

1. A write-once robustness pin, including the campaign's optimization axes.
2. Changing the operator's declared strategy logic.
3. Spending the campaign's single OOS look.
4. Re-running a structurally matching family when `measured_count` is nonzero.

In accompanied mode ask before the action; in unattended mode use only the
corresponding prior decision. The fingerprint is coarse, not proof of identical
strategies. Confirm OOS authority before any drive that may reach the holdout.

Choose public identifiers as `YYYYMMDD-<symbol>-<period>-<idea>-<nnn>`, using
the creation date and ASCII. The production creation gates (campaign IDs at
HTTP creation, design IDs at MCP registration, candidate IDs at MCP minting)
enforce only part of this: a real, plausible `YYYYMMDD` prefix followed by
lowercase ASCII letters, digits and hyphens (`rtb/identifiers.py`). They do not
check today's date, symbol, period or the numeric suffix, so follow the full
convention yourself; identifiers are write-once and historical ones stay
unchanged.

OOS is past data, not future incubation. Reserve a clean historical holdout
before exploring, including diagnostics. Consult
[docs/DATA-COVERAGE.md](docs/DATA-COVERAGE.md) for the actual instrument,
broker, terminal and build; measure missing coverage before campaign creation.
In accompanied mode, present the measured viable start date and wait before
creating anything; in unattended mode adopt the derived date and report it in
the closure. In both modes stop if the declared geometry cannot be supported by
available history.
Isolated campaign databases start empty: assert zero campaigns before creating
one. Query prior-attempt coverage separately read-only; never seed the database
with another campaign's calibration.

Use the shared unattended runner, not an invented MCP sequence:

```bash
./.venv/Scripts/python.exe scripts/run_unattended_mission.py --config <prepared-config.json>
./.venv/Scripts/python.exe scripts/run_unattended_mission.py --config <prepared-config.json> --summary-only
```

The first command can perform authorized work; the second reads retained closure
evidence without dispatching or writing. Prepare all material choices and the
required profile and permissions explicitly. `source_mode` is `authored` for a
new interpretation or material revision, and `library` for one chosen published
version. Register an EA once; reuse its exact version for later runs. Library
mode forbids source text/path and requires `library_declaration` fields
`version_id`, `expected_manifest_sha256`, `symbol`, `timeframe`, `direction`,
`profile_id`, `requested_capital`, `requested_inputs` and `evaluation_windows`.
Select among matching versions explicitly; a preview or source proof is not the
target run's qualification. Refusal is not permission to author a duplicate.

For new `walk_forward` and `true_walk_forward` pins, consult `GET /walk-forward-policy` using the timeframe and in-sample dates. Recommendations are not mandatory; explicit valid configurations remain accepted. For an unattended opted-in true walk-forward, declare `true_walk_forward_model4_dispatches` sufficient for `n_windows * (shortlist size + 1)`; unavailable budget pauses before OOS with `true-walk-forward-budget-unavailable`.

The pipeline profile file and the stored professional `execution_profile_id`
are different identities; neither is inferred from the other. The stored
execution profile's captured deposit is the capital authority: a conflicting
request capital is refused. Profile-bound Model1 dispatches use the captured
deposit, currency and leverage; conflicting account requests are refused.

## Evaluation pipeline

For every new terminal mission, use both `zone-median-v2` campaign/bundle and
drive JSON snippets by default unless the operator explicitly chooses legacy v1;
merge them as documented in
[config/README.md](config/README.md#terminal-preparation-promotion-policy).
They are partial snippets, not runnable configurations. Resume existing campaigns
with their persisted pins unchanged. On a persisted-pin mismatch, use a drive
config matching that immutable pin; a v2 change requires a new campaign rather
than editing history. The unattended runner's `--config` takes the prepared
mission manifest; the orchestrator drive's `--config` takes the pipeline file.

Every new campaign pins its OOS promotion policy write-once at creation:
`professional` (the canonical v4 profile) or an explicit `none` (the legacy
net-positive bar, distinct from a historical campaign with no row). Read the
pin; never assume v4. A drive with a mismatched profile is refused. New
campaigns also pin the canonical `execution_fidelity` `funnel-v1` and must
declare the sensitivity criterion. Old campaigns retain their own pins; a
historical profile-bound campaign without a persisted fidelity policy stops
before tester dispatch and is never repinned. See
[docs/SENSITIVITY-ANALYSIS.md](docs/SENSITIVITY-ANALYSIS.md).

Under v4, a final OOS whose only failing condition is
`significance_crosses_breakeven` ends in the terminal state
`CANDIDATE_POSITIVE_INCONCLUSIVE`: neither approval nor rejection, the holdout
is spent, and no package or export is admitted. It is not a resumable technical
stop. Older pins can show the same failure code as a plain rejection.

| Stage | Model | Dispatcher |
|---|---|---|
| Smoke (`_step_compiled`) | 1 | `deps.run_backtest_fn` |
| MCP `run_smoke` / `run_semantic` | 1 | `rtb.flow.adapters` |
| Full in-sample (`_step_smoke_test_passed`) | 1 | `deps.run_backtest_fn` |
| Funnel exploration (whole grid) | 1 | `build_optimization_producer` → `run_funnel_selection` |
| Funnel robustness | 1 / none | sensitivity and classic walk-forward use M1; Monte Carlo resamples persisted deals |
| Funnel decisive revalidation (ordered shortlist) | 4 | `build_revalidation_producer`, stage `winner-revalidation` |
| Funnel true walk-forward (optional, after winner revalidation and before OOS) | 4 | Frozen shortlist training and validation; `true_walk_forward.funnel_stage` |
| Legacy true walk-forward (historical path, not reachable for a profile-bound campaign without a persisted fidelity pin) | 4 | `build_true_walk_forward_producer`, stage `WFO_SELECTION_MODEL4` |
| Sensitivity grid | 1 | `_measure_sensitivity` → `run_sensitivity` |
| Classic walk-forward folds | 1 | `_measure_walk_forward` → `run_walk_forward` |
| Monte Carlo | — | no backtest; resamples persisted deals |
| Funnel causality | 4 | supplied by the accepted `winner-revalidation` execution |
| Legacy causality | 4 | `build_causal_producer` |
| Final OOS | 4 | `build_final_oos_producer` |

Model1 is selection/discard evidence, not approval. The funnel freezes an
ordered shortlist of up to two points (one is valid; there is no entitlement to
a second Model4 attempt); Model4 tests the first and only tries the
predeclared second if needed. State order is not measurement order: the
post-OOS `WALK_FORWARD_PASSED`, `SENSITIVITY_PASSED` and `MONTE_CARLO_PASSED`
transitions replay committed pre-OOS evidence and measure nothing. Any drive on
a candidate not yet past `OUT_OF_SAMPLE_PASSED` may spend the OOS look. An opt-in screening checkpoint is fixed at
campaign creation, after M1 robustness and before Model4. Review and decision
recording do not dispatch work:

```bash
./.venv/Scripts/python.exe -m rtb.orchestrator --screening-review --candidate-id <candidate-id> --db research.db
./.venv/Scripts/python.exe -m rtb.orchestrator --screening-decision continue --actor <operator> --candidate-id <candidate-id> --db research.db
```

Use `reject` instead of `continue` to reject. HTTP decisions are authenticated;
CLI decisions require the actor. The next authorized drive resumes after a
continue, while rejection dispatches no Model4 work. Screening calibration is
pooled across all campaigns sharing a `policy_sha256`, not per campaign; while
CALIBRATING it exposes raw counts only. Never compute a pass rate the backend
does not project.

New work requires a frozen Monte Carlo risk policy and validated cost stress.
Drawdown and minimum P10 profit are percentages of evidenced starting capital
over the evaluated period (not annualized returns); ruin uses two separate
percentages, critical loss and maximum simulated frequency. Use incremental
adverse costs only; do not invent risk defaults, double-charge recorded costs
or infer missing historical coverage. Missing evidence pauses preparation, not
a statistical rejection. A saved pin alone is not execution evidence: a
never-started campaign without the required declarations needs a new campaign,
not a patched pin. See section 11.1 of [docs/BACKTESTING.md](docs/BACKTESTING.md).

## Audited MQL5 kernel

The kernel is in `backend/mql5/`, outside importable Python, and is SHA256-pinned.
Generated sources must use public `Trade_*` wrappers rather than native trade
mutation and must never discard a mutating wrapper's result
(`TRADE_RESULT_UNCHECKED`). The direct subset (`_DIRECT_TRADE_WRAPPERS` in
`backend/src/rtb/flow/staticcheck.py`: `Trade_OpenLongChecked`,
`Trade_OpenShortChecked`, `Trade_OpenLongPostFillBracket`,
`Trade_TightenOwnStop`, `Trade_TightenOwnStopByTicket`, `Trade_PlaceOwnStop`,
`Trade_CancelOwnStop`, `Trade_OwnStopStatus`) must additionally be consumed
directly in `OnTick`, without aliases or forwarding. The checked entries return
`ENUM_TRADE_MARKET_RESULT`; never interpret it as a boolean (`FILLED`,
`REJECTED_NO_MONEY` and `UNCERTAIN` are distinct values). Public entry,
exit, stop and pending wrappers include `Trade_OpenLong`, `Trade_OpenShort`,
`Trade_OpenLongChecked`, `Trade_OpenShortChecked`, `Trade_OpenLongPostFillBracket`,
`Trade_CloseOwn`, `Trade_CloseAllOwn`, `Trade_TightenOwnStop`,
`Trade_TightenOwnStopByTicket`, `Trade_PlaceOwnStop`, `Trade_CancelOwnStop` and
`Trade_OwnStopStatus`. Checked readers include `Trade_ReadOwnBook`,
`Trade_ReadOwnCloseBetween`, `Trade_ReadOwnIdentityAt`,
`Trade_ReadOwnIdentityByTicket`, `Trade_ReadOwnStopAt` and
`Trade_ReadOwnStopByTicket`. Inspect the kernel and Engineering history for
per-version contracts and limits; readback is not atomic broker or crash proof.

## Reporting results

Every pipeline closure reports persisted state, available IS and OOS
measurements, retained reason and the necessary next step in the same
conversation. Distinguish a technical stop, economic rejection, inconclusive
result and approval; missing evidence is unavailable, not zero. A runner exit
code alone is not a strategy verdict.

After every measurement backtest report the following table, unprompted:

| Field | Source |
|---|---|
| Net profit | `BacktestMetrics.total_net_profit` |
| Profit factor | `BacktestMetrics.profit_factor` |
| Return / max drawdown | `return_to_max_drawdown()` |
| Trade count and deal count | `total_trades` / `total_deals` |
| Max drawdown, absolute and percent | `BacktestMetrics.max_drawdown*` |
| Stagnation, longest days without a new balance high | `max_stagnation_days()` |
| Mathematical expectation | `BacktestMetrics.expected_payoff` |
| Win rate | Derived from closing deals |
| Average win / average loss | Derived from closing deals |
| Final balance | Last balance point, or opening level without deals |
| Date range actually traded | First and last trade deal time |

Do not hand-compute or re-extract these. Use
`rtb.tester.performance.summarize_backtest_report(report)` for parsed reports,
or `rtb.analytics.summarize_performance()` for primitives. State the capital
behind percentages. Balance stagnation is not intratrade equity stagnation.

Verification runs (smoke and diagnostic/semantic captures) test behavior and
may use a different evidence window or capital; report their gate, example
verdicts, match counts and violations, not the performance table above.
Measurement runs evaluate the campaign's own window and declared capital.
Separate every gate verdict from its measurement. MCP `ok` indicates that a
tool ran, not that a gate passed; inspect the named verdict such as `passed`.

`funnel_search_cost` exposes the measured funnel trial count in the dossier and reports index/API; it does not change the OOS promotion `search_cost` input. Deflated Sharpe and its trial count are approximate search-cost evidence,
never a gate. Show the undeflated and deflated figures together with the trial
count and caveat; do not assume missing search context is one trial.

To read the selected decisive Model4 revalidation, first authenticate the
selected funnel attempt (`require_funnel_approval_authority` plus
`ProfessionalAttemptSnapshotRepository`), then follow
`CandidateBacktestRepository.get_evidence(candidate.id, "winner-revalidation")`.
Never pick the first or latest PASS, scrape HTML, or call the driver's
`_selected_revalidation_backtest_id()`: it authenticates and ingests, so it is
a write path.

Use `ReportWriter` for generated reports, rather than assembling them by hand.
Relay both the local file link and the API HTTP link; report pages and index
serve persisted evidence, not authority to recompute or dispatch.

The standalone final-results catalogue and detail page use the separately served
assets in `frontend/report/final-results/`, not the React shell or generated
inline report assets. The API serves allowlisted assets and applies CSP
`style-src 'self'` to the page: keep styles compatible with that policy rather
than adding inline style attributes. Its equity terminal, optimization surface
and sensitivity matrix present retained evidence, not new gates. See
[frontend/report/README.md](frontend/report/README.md) for asset and test details.

## Storage rules

`MIGRATIONS` is append-only. Consult `rtb.storage.schema.latest_version()`
instead of hardcoding a latest version. Never edit an existing migration
constant: attestation binds its bytes. Preserve write-once and reinsert guards;
new schema changes need a new migration. Every new migration must pass:

```bash
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_local_migration_gates.py
```

That gate creates temporary on-disk databases, exercises the sanctioned
`python -m rtb.api --db <temporary-path> --init-db` entrypoint, and requires a
fresh database and an upgrade from the previous version to reach the same
attested schema. It never migrates `research.db`.

Rollback means restoring an offline verified backup, never down-migrating in
place. Do not mutate historical evidence to make a new feature appear complete.

## Testing and lint

The backend test configuration selects `backend/tests/` and excludes tests
marked `mt5live` or `real_terminal` by default. Run via the pinned venv:

```bash
./.venv/Scripts/python.exe -m pytest -q
./.venv/Scripts/python.exe -m ruff check .
cd frontend && npm test
```

Report page tests under `frontend/report/` also run with the frontend Vitest
configuration in `frontend/vite.config.ts`; from `frontend/`, use
`npx vitest run report` for that focused set.

Professional evidence is signed with a local HMAC authority created on first
use, protected with Windows DPAPI for the current user under
`%LOCALAPPDATA%\RTB-MT5\`; corrupt or undecryptable state fails closed rather
than being replaced. `RTB_PROFESSIONAL_EVIDENCE_KEY` is only an optional
external-custody override (lowercase hex, at least 32 bytes): never commit it
or pass it in argv; it is stripped before MT5/tester spawns.

Each pytest session isolates the per-user evidence signer via `LOCALAPPDATA`.
Test temporaries belong in system temp; passing `tmp_path` directories are
removed, while failures may retain evidence. Never set a permanent basetemp
under the repository. Do not reflexively ignore `test_mcp_server.py`: MCP is a
project dependency. `ruff check` is the lint gate; `ruff format` is not adopted.
Local gates are the sole ordinary authority; GitHub is source-code backup only
and hosted Actions is intentionally disabled. The full gate list is in
`README.md` (Testing and local quality gates).

## Working rules

Re-judge correction rounds before merging; a fix can introduce a new defect.
When changing a rule, search for both its old and new names and update its
operative and explanatory copies. Derive exhaustive enumerations from their
source rather than maintaining counts by hand.

Tester log retention is automatic during a drive and only under its quiet
terminal/process guard. It skips uncertain or busy conditions; current oversized
journals may be rotated, while old matching journals are pruned under the fixed
retention policy. Never kill unrelated terminal processes or manually broaden
its scope to databases, reports or market data.

## Documentation map

- [docs/README.md](docs/README.md): documentation index.
- [research/README.md](research/README.md): research and EA inventory.
- [docs/ROADMAP.md](docs/ROADMAP.md): delivered phases and capabilities; open work lives in docs/DEFERRED_WORK.md.
- [openspec/specs](openspec/specs): canonical specifications.
- [odd/tasks](odd/tasks): feature documents and task evidence.
- Engineering history: [docs/archive/claude-md-history.md](docs/archive/claude-md-history.md).
