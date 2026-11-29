# CLAUDE.md before the 1.0 rewrite (engineering history)

> Historical snapshot of the pre-1.0 `CLAUDE.md`, preserved verbatim for provenance:
> implementation diaries, review rounds, measured anecdotes and dated figures. It is
> **not current guidance**; the maintained version is [`CLAUDE.md`](../../CLAUDE.md).

---

# CLAUDE.md — RTB-MT5

Guidance for Claude Code sessions working in this repository.

## Monte Carlo improvements (merged, pushed and active locally)

The single specification is [Monte Carlo robustness](odd/tasks/monte-carlo-robustness.md).
The verified feature was fast-forwarded into main and both remote branches were
confirmed at f8c85071 on 2026-10-24. The user authorized the origin Git HTTPS channel,
branch publication and main integration. Unrelated local package/lock edits remain
byte-identical and uncommitted. Exact PI session 01a16948-e795-72f8-9758-ff085cf9d542
implemented the feature; the coordinator owns delivery. Post-merge whole-drive smoke:
2 passed. Delivery documentation followed in e05a331e.
On 2026-10-24 the user separately authorized restarting only API port 8010 and
refreshing its index from saved reports. Both report pages passed independent
desktop/mobile browser checks without console errors. The database and all 2,595
non-index report files stayed unchanged; only index.html was regenerated. The
frontend service was untouched. No new RUN, result recalculation or broker access
occurred. Legacy results without retained distributions show "Distribución no
registrada"; viewing them never manufactures missing metrics. Evidence: L68 in
that specification. Per-RUN risk/cost values and representative timing remain
operator preparation, not implied defaults or live-performance proof.

### Risk and preparation contract

Drawdown and minimum P10 profit use percentages of evidenced starting capital,
with monetary equivalents where documented. Profit covers the evaluated period,
not an annualized return. Ruin uses separate critical-loss and simulated-frequency
percentages. Examples such as 25%, 0 USD and 1% are NOT approved RUN defaults.
Resolve settings only within previously approved methods and bounds, validate
and freeze through the canonical lifecycle before evaluation. Missing policy or
required evidence pauses preparation; never invent tolerable risk or tune limits
after seeing candidate results.

### Verified local behavior

- Versioned MonteCarloConfig.risk_policy is frozen in canonical pins and enforced
  by the gate; reports/recall preserve its criteria and montecarlo:policy-v1:...
  reasons. Malformed explicit policies refuse rather than reverting to legacy.
- T2b backend creation (HTTP/MCP), never-authorized mission preparation and doctor
  capture require a declared policy before writes. Drive admission and the driver
  refuse undeclared, never-started campaigns before jobs, first pin or dispatch.
  A pin alone is not execution: post-authoring transitions, drive/staged jobs or
  mission bindings are the persisted execution/authorization evidence.
- Old never-started campaigns need a new declared-policy campaign; preserve old
  records and already-authorized work. No unpinned first-save exception exists.
- rtb/policy_admission.py stays a root leaf: importing rtb.campaign here would
  pull the forbidden tester dependency into API code.
- Native reports persist opening capital separately in backtest_openings.
  Fresh measurement, persisted reload and gate recomputation use the same
  baseline backtest's evidence. Missing, invalid or conflicting capital refuses;
  never fabricate deposit deals or use configured fallback capital under a policy.
  Absent-policy historical extraction, hashes, mission replay and recall are preserved.
- Static final-results displays stored losing streak, expectancy and simulated
  ruin summaries without recomputation. Monetary units require exact-backtest
  currency provenance; missing evidence is not zero.

See Log L34-L35 for T2b/native-capital verification: PI closure 551 tests and
consumer suites 674 tests; independent 203 tests plus two API-layering checks,
with native parser -> ingest -> measurement -> gate -> reload -> recall probes.
Parent reran the previously failing production path and the layering checks.
These are scoped results, not whole-feature approval; live-marked tests were not run.

### Cost preparation, retained evidence and remaining operational work

T2c (local, independently verified; Log L37) exposes the declared policy in the guided
creation form: backend descriptors with a fixed format version and the supported drawdown
levels, empty risk inputs, an unanswered/yes/no ruin choice (no sends explicit nulls);
raw JSON still works and a guided edit visibly replaces it.
Independent actual-metadata DOM -> API checks passed; parent reran 52 frontend tests.
Enabled ruin still requires the separate remaining-balance floor to equal 100 minus
critical loss; this existing coupling is explained in the form, not silently defaulted.
T3a (verified offline; Log L43) adds optional observed native facts
(calc mode, profit currency, swap mode, triple-swap weekday) to profile capture; absent
facts keep old identities. Decisive receipts now accept exactly these validated facts.
Report context and isolated browser/whole-drive checks are complete below. Production
serving, representative live timing and per-RUN calibration remain pending.
T3 mapping (Log L38) found missing profit-currency and calculation/swap-mode facts.
Same currency alone does not validate every point-to-cash formula. Triple-swap day
is not a rollover cutoff, and current rates/modes are not historical evidence.
User approved mandatory validated cost stress for new RUNs (Log L39). Missing
required data pauses preparation until it is obtained and validated, then work
can continue before evaluation. No untested-cost bypass or statistical rejection
for missing data; T3a added the native facts, T3b the stress and T3c the
mandatory admission below. History stays unchanged.
Independent checks passed: 371 profile/receipt tests, forged-provenance refusal and
legacy identity/replay comparisons; parent reran 90 receipt tests. This is not
end-to-end cost readiness or historical cost calibration.
T3b model approved (Log L46). T3b (verified offline; Log L47) adds the
optional versioned `MonteCarloConfig.cost_stress` (`rtb.robustness.costs`): every range,
the server-clock cutoff, Monday..Sunday cutoff multipliers, validity dates, source and
observation time are required; absent stays omitted from canonical bytes and hashes.
The campaign's bound profile facts convert extra spread points (calc modes 0/2/3/4/5,
profit currency equal to account currency) and the extra swap is charged per lot and
cutoff crossing (`entry < cutoff <= exit`), checked against the bound BrokerClock.
Missing/unsupported data refuses as `CostCoverageError`, never a strategy FAIL. Costs
are drawn in the `cost` step (required before reorder/bootstrap) from a separate
seeded stream, so for the same draws stress only lowers trades. Gate, reload, recall
and the backend page retain the stored record without recomputation.
T3c (locally committed `98fb5e85`, independently verified; Log L52) makes it mandatory for new work through
`rtb.policy_admission`: creation (HTTP/MCP), never-authorized mission preview, doctor
capture, drive admission and the driver's first pin require both risk_policy and
cost_stress before writes. Then, SELECT-only, the selected or bound immutable profile
must carry supported facts in the declared account currency, and the validity dates
must cover the Monte Carlo window (UTC dates from train start to min(train end,
OOS start - 1 day)) mapped to broker-server dates by the profile's BrokerClock.
Doctor checks the declaration before capture and the prepared profile before any
campaign write; profile-only preparation needs no RUN declaration. A refusal pauses
preparation; it never rejects a candidate. Started or authorized execution
(`campaign_execution_started`) and authorized mission replay keep prior behavior;
a never-started risk-only pin is refused unchanged. A present risk_policy is always
validated, even when cost_stress is absent: a malformed one is refused, not read as legacy.
The final closure passed 1,531 tests with four live-only exclusions; the independent
targeted recheck and parent admission rerun passed. T4.3 (verified, merged; active locally) adds the guided cost form: the creation schema describes every
`cost_stress` value from the domain dataclass (only the format version and the
`broker_server` clock basis are fixed metadata; ranges, currency, cutoff, validity dates,
source, observation time and the seven Monday..Sunday multipliers start blank and are
required). An untouched fieldset sends no declaration, a partial calendar is omitted
rather than shifted or zero-filled, and the backend still refuses anything incomplete.
Raw JSON remains an advanced override that a guided edit replaces. Isolated browser controls were verified; the pre-existing create-page mobile overflow
is an advisory, not a clean responsive-layout acceptance.
T4.2 (verified, merged; active locally) retains an optional versioned
`MonteCarloResult.distribution` computed from the SAME simulations (no new draws,
gates or scalar changes): net profit and max drawdown in money and % of INITIAL
capital (not peak-relative), profit factor, win % of kept trades, per-simulation
return/DD, kept-trade losing streak and expectancy, and stagnation in trade slots
(never days), at levels 50-99 plus worst observed, with an original-sequence row and
per-metric defined/evaluated/unavailable counts. `rtb.reports_root` owns the one
validator; absent stays omitted (old bytes, hashes, reload unchanged), malformed --
including an explicitly stored null -- is refused. The Monte Carlo page, the report index (separate `.monte-carlo.json`
sidecar, never the backtest scalar columns) and the final-results journey show it
with the frozen risk policy and retained costs; older results read "not recorded".
T4.4 (verified, merged; active locally) labels that retained cost record in the
index and final-results with the Monte Carlo page's Spanish copy (units, Monday..Sunday
multipliers, explained limitation codes); unknown fields/codes stay visible as unlabelled.
T8 (independently verified, merged, pushed and active locally) corrects audit-identified
presentation only: final-results states whether the frozen policy applied, disabled or
lacks a ruin limit (unknown when no valid record; a partial or mistyped declaration is not
valid evidence, although the storage projection labels it declared); Monte Carlo amounts use the result's
retained `instrument.account_currency` (a conflict or absence stays unknown); a legacy
result's capital is "capital de referencia", never "registrado"; and the dossier lists
the pinned policy's limits, keeping the observed-DD/P90 rule only for a genuine legacy
pin (no pin, unreadable policy or legacy fallback: no enforced MC threshold). Stored
values, percentages, verdicts and engine output are unchanged.
T5 (independently verified with isolated inputs) proves the real driver stage end to end:
`test_the_whole_drive_retains_and_reports_the_monte_carlo_distribution` drives a minted
candidate through `_drive` with reporting on, asserts `_measure_monte_carlo` ran before
any OOS row and added no tester call, and checks stored, reloaded, page, sidecar, index
and `GET /reports` agree. Independent instrumentation also verified the real gate used
the frozen policy, not legacy criteria. Closure: 552 passed, 3 live exclusions; parent
whole-drive rerun: 2 passed. At 1,000 simulations/40 trades, independent stage medians
were 22.75 -> 32.20 ms, whole-drive about 1.06 s, 12 tester calls in both versions,
whole traced peak 4.18 -> 4.19 MiB. This synthetic fixture is not live-MT5 or D4 proof.
Independent arithmetic, persistence, legacy-compatibility and report checks passed;
the null-recall correction passed a bounded recheck and 69 parent-rerun tests.
Isolated Chromium checks covered both report entrypoints at desktop/mobile widths.
Synthetic 1,000-simulation measurements added about 18% engine time and 19% traced
memory (500/2,000 trades), with about 8% gate-path time; these are not whole-pipeline
or live-broker measurements. No extra tester calls or historical recalculation.
Current swap mode
and date crossings cannot establish historical zero or complete rollover coverage.
Costs must identify asset, broker/account context, source, observation date and
units. Prefer authorized MT5 evidence and official broker sources; current quotes
or advertised minima do not establish stress ranges. LLM research can propose
evidence-backed settings, not invent authority. Apply only incremental adverse
costs: baseline outcomes already contain recorded commission, swap and execution
effects. No generic spread/swap defaults, double charging or claims of complete
stress coverage when evidence is missing. See docs/BACKTESTING.md section 11.1.

## Project purpose

RTB-MT5 is a two-system architecture built on top of MetaTrader 5 (MT5)
as the single source of truth for account, history, and market data:

- **System A — automatic research factory.** Runs authorized research
  unattended, from `IDEA` through native validation stages. Only sufficient
  persisted evidence can yield `APPROVED_FOR_DEMO`; rejection or an actionable
  stop is also a valid outcome. Operates against `research` terminals only.
- **System B — user-controlled demo/real trading.** A human reviews
  approved strategies and runs them on demo or real accounts, with
  on-demand audits (not continuous automated trading control by this
  codebase). Operates against `audit_readonly` terminals only.

**Responsibility boundary (product contract):**
- **User:** owns the idea/logic, asset and timeframe, risk, date windows, and
  evaluation objective.
- **AI:** translates that intent into a typed strategy and MQL5 subject to
  native validation, then interprets the persisted evidence.
- **Program:** owns operational preparation/validation, native stage selection
  and execution, and calculated outcomes. This assigns responsibility; it does
  not claim every preparation step is already automatic (see the shared runner
  under "General unattended mission admission and continuation").

AI must not invent routing, paths, stage order, verdicts, or metrics. Clarify
material ambiguities before execution, rather than asking constant happy-path
questions. Automatic continuation stays within frozen authority and policy;
real gates, faults, limits, and user-selected checkpoints still stop work.

**Intent confirmation at the preparation boundary.** Before AI prepares MQL5
source for a new interpretation, it presents the exact interpreted strategy —
identifier plus revision, with concrete action and no-trade examples — and stops
for one explicit human approval. It grants no execution, OOS, campaign or trading
authority, and the four stop-and-ask decisions below keep their count and
content: this is a separate preparation-boundary step, never a fifth decision.
Canonical workflow: `docs/AUTHOR_INTENT_CONFIRMATION.md`.

The existing frontend and chat should present measured native results and
decisions, with AI interpretation clearly separated from authoritative evidence.
This is their required role, not a claim that AI/UI integration already exists
or a requirement to build another viewer.

This clarification does not launch, restart, or reauthorize a campaign, apply
retroactively to already-authorized in-flight work, or grant publication or
demo/live trading authority. Existing control-plane permissions, runtime budgets,
System B human authority, and the stabilization safeguard pause remain unchanged.

Full system design: `docs/ARCHITECTURE.md`. Phase-by-phase plan and
current status: `docs/ROADMAP.md`. Operator setup and execution:
`docs/GUIA_DE_USO.md`. Backtesting IS/OOS result semantics, the metric
catalog and the existing results surfaces: `docs/BACKTESTING.md`.

## New-campaign OOS and sensitivity defaults

New campaigns pin professional OOS promotion v4 and must declare the distribution
sensitivity criterion (`docs/SENSITIVITY-ANALYSIS.md`); every campaign is judged by
its own pin, so v3 campaigns are unchanged. Under v4, a final OOS whose only failing
condition is `significance_crosses_breakeven` ends in the terminal state
`CANDIDATE_POSITIVE_INCONCLUSIVE` (migration 097, widened in place because
`candidates` has 38 inbound foreign keys). It is neither approval nor rejection and
admits no package or export. Its reason comes from `rtb.oos_outcome_explanation`. A
read-only pre-OOS sample advisory (`rtb.oos_sample_advisory`) compares expected with
needed OOS trades and never changes a verdict. See `docs/GUIA_DE_USO.md` section 12.

## Screening fidelity at campaign creation

Every new campaign pins the canonical `execution_fidelity` `funnel-v1` policy
atomically at creation. Omitting the field resolves to the canonical policy;
explicit `null`, malformed input, or a conflicting profile is refused before
launch. Historical campaigns with no persisted policy stop before tester
dispatch and are never repinned or migrated into a new mode.

## The safety invariant (read this before touching `backend/src/rtb/`)

**No trade/order-mutation tool is ever constructed for a `research` or
`audit_readonly` terminal, in this phase or any later one covered by the
current roadmap.**

This is enforced *structurally*, not by a runtime flag:

- The `mt5client` module never defines, imports, or exposes a method
  that places, modifies, or closes an order/position. The code for that
  simply does not exist in this codebase.
- The `Capability` enum (Phase 4, `permissions/capabilities.py`) has no
  trade/order-mutation member. It cannot be granted because it cannot be
  represented.
- The MCP server (Phase 5, `mcp/server.py`) registers tools exclusively
  through `permissions.factory.build_toolset(cfg)`, which derives the
  tool set from a terminal's declared `mode`. There is no code path that
  registers a tool outside that factory's output.
- A dedicated structural source-scan test (Phase 4) asserts that
  forbidden MT5 symbols (`order_send`, `order_check`, `order_calc_*`,
  `Buy(`, `Sell(`) never appear anywhere under `backend/src/rtb/`.

If you are ever asked to "just add a trade method for testing" or
similar: don't. That request contradicts this project's core safety
guarantee. Flag it back instead.

## Declared non-goals (read before reporting one as a defect)

`docs/NON-GOALS.md` is the register of things this codebase deliberately
does not do — currently: unpaginated list endpoints, no IPv6 `[::1]` in
the API `Host` allow-list, no terminal-id in 5xx log lines, no dedup on
MLflow re-log, no live/large-N portfolio construction, no amendable
campaign robustness-config pin, and no fourth `SignalDecision` member.
Each entry carries its evidence in the source and the condition that
would reverse it, so re-raising one is only useful when that condition
now holds.

Note the difference from the section above: those entries are decision
records, **not** invariants, and no test pins them — on purpose. The
safety invariant is the opposite kind of statement. Do not "harden" a
non-goal with a guard test, and do not treat one as permanent.

## Pre-Model4 screening checkpoint

The native funnel uses Model1 for exploration, optimization, sensitivity, and
walk-forward validation, Monte Carlo resampling, then selected Model4 final
revalidation and final OOS. Native eligibility, persisted policy, and evidence
determine which stages run; not every strategy reaches every stage or approval.
This is neither universal strategy support nor an error-free or profit guarantee.

A campaign may opt into screening at creation only; the default is `false` and existing campaigns retain their behavior. For an opted-in candidate, checkpoint ordering is: full in-sample M1 → selected optimization point → M1 sensitivity, classic walk-forward, and Monte Carlo → persisted operator `continue`/`reject` → Model4 shortlist revalidation → Model4 OOS. Robustness replay is idempotent and persisted: a later authorized drive reuses the committed M1 evidence rather than rerunning it.

For profile-bound operation, every new campaign uses the pinned `execution_fidelity` funnel. A historical profile-bound campaign without its persisted policy is intentionally unsupported: it stops before any tester dispatch and is never repinned. Create a new campaign rather than treating omission as a legacy route.

HTTP `continue` and `reject` decisions are authenticated bearer-principal records; CLI decisions require an explicit `--actor` for the same immutable audit record. Neither path dispatches work. The persisted screening pause holds the candidate before Model4 shortlist revalidation and OOS until a `continue` decision; the next authorized drive resumes from that pause, while `reject` dispatches no Model4 work and creates no calibration row. Model4 compares with M1 under potentially current-swap-drifted conditions, so M1 evidence supports selection/discard only and never approval. Calibration is global for campaigns sharing `policy_sha256`; expose rates only when the backend projects them, and show CALIBRATING as raw counts with insufficient evidence.

Terminal operators use the same immutable decision record as the web route: first run `python -m rtb.orchestrator --screening-review --candidate-id <id> --db research.db`, then record exactly one decision with `python -m rtb.orchestrator --screening-decision continue --actor <operator> --candidate-id <id> --db research.db` (substitute `reject` to reject). The terminal review is read-only and prints persisted evidence, robustness verdicts, calibration warnings, continuation cost, and file/HTTP report links. CLI filesystem access makes a bearer token redundant, but `--actor` remains mandatory for the shared audit record. The existing HTTP decision route is unchanged and uses its bearer principal as actor.

## Portable research/maintenance safeguard

**Current stage — stabilization and program maintenance.** The project-local Pi edit
safeguard is explicitly paused through `.pi/settings.json` with the native project
extension exclusion `-extensions/rtb-boundary.ts`. Normal Pi may edit code and run the
project's existing checks for requested corrections without repeated per-file or
per-response approval. This does not authorize unrelated refactors, indiscriminate
changes, weaker economic criteria, campaigns, live trading, historical-data mutation,
foreign-process control, publication, or OS/global configuration changes. Model1 remains
the exploration model; Model4 remains the decisive revalidation and final-OOS model.

The pause is reversible only by a future explicit user decision. It must not be lifted
automatically or made conditional on promising zero errors. To reactivate it, remove
only `-extensions/rtb-boundary.ts` from `.pi/settings.json` and run `/reload`. Preserve
all other project settings and extension entries. Optional launchers that pass the
extension explicitly with `-e` are not the normal path during this stage.

The safeguard implementation below remains in the repository for later reactivation;
its unverified protected-Pi operation draft is deferred, not approved or complete.

Open Pi normally in this project and describe the work you want. After the one-time
native project-trust decision, `.pi/extensions/rtb-boundary.ts` starts silently in
**RTB: research** mode: unattended authorized research remains available, while
built-in `write`/`edit` stay limited to `config/active-research.json` and top-level
`config/strategy-*.json` declarations.

For an explicit application code, test, policy, or documentation change, the model may
request one bounded maintenance approval. Pi shows the task and normalized minimal
repository-relative scopes once; approval permits built-in writes only there, without
per-file prompts. Declining, headless operation, failed evidence, or runtime failure
never becomes maintenance authority. Cancellation or `agent_end` automatically returns
the ordinary session to research, and reload/new/resume/fork starts fresh research
state. Shell routes (`bash`, `powershell`, `!`/`!!`) remain blocked.

The guard is cooperative, not OS isolation: native MCP/backend tools retain their own
authority, and trusted extensions or external processes are outside this path guard.
It snapshots application, tests, policy, dependency, launcher, extension, and existing
config paths, reports drift, and never restores, resets, deletes, or commits work.

Optional troubleshooting launchers remain available: `python -I
scripts/research_session.py` composes Pi with the same canonical project extension;
`python -I scripts/maintenance_session.py --task "..." --scope <path>` retains its
explicit session-scoped confirmation. `-I` is Python startup-path hygiene, not OS
isolation. Supported prerequisites are Windows, the Python 3.14 venv, and Pi 0.85.1.

## Stack

- Python 3.14 (see "Toolchain" below — the settled, cp314-validated pin).
- `pydantic>=2` for schema validation (fail-closed on unknown terminal
  `mode`).
- `PyYAML` for `config/terminals.yaml`.
- `MetaTrader5` (official PyPI package) for MT5 API access.
- `mcp` (official Python MCP SDK) for the tool server.
- `fastapi` + `uvicorn` (Phase 8a web API), `mlflow` (Phase 8c tracking),
  `skfolio` (Phase 8d portfolio) — all cp314-wheel-resolvable.
- Frontend: React + Vite + TypeScript under `frontend/` (Phase 8b), with
  its own Vitest test runner separate from `pytest`.
- `pytest` + `ruff` for backend testing and linting.
- `pywin32` for pre-execution Windows Job Object ownership and the
  machine-wide per-database mutex used by operator jobs/recovery.

## Toolchain

- Pinned interpreter: `.python-version` = `3.14`. `pyproject.toml` sets
  `requires-python = ">=3.14,<3.15"` and `ruff` `target-version = "py314"`.
  This is the SETTLED decision (see `docs/ARCHITECTURE.md`): cp314 wheels
  were confirmed for every dependency — `MetaTrader5`, `pandas`/`numpy`,
  `fastapi`/`uvicorn`, `mlflow` (+ `scikit-learn`/`scipy`/`pyarrow`), and
  `skfolio` (+ `cvxpy`/`clarabel`) all resolve `--only-binary=:all:`.
- **Do not silently widen or change the pin.** It keeps the environment
  reproducible and aligned with the interpreter this project has been
  validated against. Do not create the venv with a 3.13/3.15 host just
  because it happens to be installed; use 3.14.
- The venv lives at the project ROOT: `./.venv`. Use the locked environment:
  install the pinned project tooling with `py -3.14 -m pip install uv==0.12.5`,
  then run `uv lock --check` and `uv sync --locked --all-extras`. Run backend
  tooling via `./.venv/Scripts/python.exe` (Windows). Do not replace this with
  an ad-hoc editable install: it bypasses the dependency lock.

## How to run the program (six backend entry points)

There are exactly SIX `__main__.py` composition roots under `backend/src/rtb`:
`api`, `approved`, `doctor`, `mcp`, `orchestrator`, and `reporting`. `doctor`
captures profiles; `reporting` reads; `approved` exports. Other launchers are not roots.

```bash
# EVERY command below uses the venv interpreter, NOT a bare `python`.
# `rtb` is installed ONLY in ./.venv (editable), so the system Python
# answers `ModuleNotFoundError: No module named 'rtb'` -- which is what
# it looks like when this is got wrong, and it looks nothing like a
# path problem. Activate the venv once (.\.venv\Scripts\Activate.ps1)
# and `python` works bare; otherwise spell the interpreter out.

# 0. Create the database. This is the SANCTIONED, INTENDED way to produce one:
#    serving never creates a database. It is NOT a structural guarantee that
#    nothing else can -- `rtb/api/__main__.py`'s own docstring discloses the
#    residual TOCTOU window, and research-mode `rtb.mcp` calls a migrating
#    `db.connect()`, so a deleted --db path can still be recreated as a
#    phantom EMPTY database. Read that docstring before relying on the claim.
./.venv/Scripts/python.exe -m rtb.api --db research.db --init-db

# 1. Web API (Phase 8a) -- the React operator surface. Ten mutating POST
#    actions are sanctioned; the closed route policy is authoritative. In addition
#    to the established operator actions, POST
#    /candidates/{candidate_id}/tick-divergences/{incident_id}/decision records an
#    audited continue/reject decision only; the next sanctioned drive resumes the
#    exact committed attempt without rerunning it. One additional POST evaluates
#    contextual profile compatibility read-only.
#    GETs are projections except GET /operator-jobs/{job_id}, whose documented
#    reconcile-on-read may persist `lost` or append an active-job diagnostic
#    before returning the projection. PUT/PATCH/DELETE are forbidden. It also
#    serves generated reports at GET /reports (+ /reports/index.html).
#    Loopback only.
#    Listens on 8010 by DEFAULT (no --port needed) and that is deliberate:
#    port 8000 belongs permanently to a DIFFERENT repository on this
#    machine. frontend/vite.config.ts proxies to the same port -- move
#    both or neither.
#    --reports-root overrides where it reads them from; it never creates it.
#
#    "ALREADY IN USE" ALMOST ALWAYS MEANS IT IS ALREADY RUNNING. The port
#    is checked BEFORE the app is built, so the refusal is one readable
#    line naming the URL to open instead of starting anything. Uvicorn
#    also refuses, correctly, but it prints "Application startup
#    complete." and only THEN the bind errno -- which reads top to bottom
#    like a successful start, and the usual reaction is to run the
#    command again and get the same two lines.
#
#    A TEST THAT DRIVES main() MUST PASS --port. Since the probe landed,
#    relying on the 8010 default makes a test pass or fail on whatever
#    happens to be listening on the machine; one test did exactly that
#    and now takes an OS-assigned free port, like every test that reaches
#    the serve path should.
#
#    TO REPLACE A RUNNING PAIR, use the dev launcher rather than killing
#    by hand -- it is the ONLY thing here that stops a process:
#
#      ./.venv/Scripts/python.exe scripts/dev.py            # restart both
#      ./.venv/Scripts/python.exe scripts/dev.py --status   # look only
#      ./.venv/Scripts/python.exe scripts/dev.py --only api
#
#    BEFORE IT STARTS THE API it runs `python -m rtb.api --db research.db
#    --upgrade-isolated-databases` (also when `--ensure-running` starts a
#    missing API). That command reads the final-results page's own source set
#    (`config/final-results-sources.json`), never the operational --db (by
#    file identity, so a hard link cannot alias it). For each isolated
#    database below the latest schema it writes an exclusive-create backup
#    under a non-aliased `backend/var/db-backups/isolated-upgrade-<UTC>/`,
#    migrates a separate WORK COPY, verifies integrity, attestation and
#    unchanged pre-existing rows, then swaps it in only if the original is
#    closed and byte-identical to its pre-upgrade fingerprint (the original
#    is kept beside the backup as `<name>.original`). Any failure leaves the
#    original unchanged; an open, changed, busy (queued/running job), damaged,
#    newer or foreign database is reported and skipped. It never blocks the
#    start; the page groups older-format sources (schema below
#    `latest_schema`) into one notice and tells a newer one to update.
#    After upgrading, the same command deletes `isolated-upgrade-<stamp>`
#    run folders whose NAME stamp is more than 15 days old (never any other
#    backup, never through an alias, and never a run that still holds the
#    only copy of an original), and prints what it freed. A run is deleted only
#    when every `.original` is provably preserved: the live database (and each
#    existing -wal/-shm/-journal) is an independent regular file -- no alias,
#    no hard link, not inside the run -- holding every row of the original.
#    An upgrade interrupted after moving the original aside is reported as
#    `attention` (exit 1) on every later run, naming the intact `.original`.
#
#    IT NEVER KILLS BY PORT, and that is not caution in the abstract: on
#    the first run it found port 5173 held by RTB-Flow-v1.0's dev server,
#    reported it, and left it alone. It matches the process COMMAND LINE
#    anchored to this repo's path, so a sibling checkout's API or vite is
#    a different string and survives. `scripts/dev.py` is NOT a fifth
#    composition root: it spawns the two commands an operator would type,
#    and imports exactly ONE leaf (`rtb.research_binding`, which itself
#    imports nothing from `rtb`) so `--bind-campaign` shares the binding
#    rule instead of copying it -- a copy that had already drifted.
#
#    Its API identity is positive, not a broad `rtb.api` match: only this
#    checkout's venv Python with the exact serving `-m rtb.api --db
#    research.db --registry config/terminals.yaml` command is replaceable.
#    Detached operator-job owners have a different command contract and
#    are never selected, including a future differently named owner mode.
#
#    THE REACT SHELL IS PINNED TO 5183, not vite's 5173 default, for the
#    same reason the API sits on 8010 -- RTB-Flow-v1.0 already holds 5173
#    on this machine, and left on the default vite silently
#    auto-increments, so "our" port was whatever happened to be spare.
#    `strictPort: true` makes a collision fail instead of moving.
#
#    AND THE TWO ARE REACHED AT DIFFERENT HOSTS. `rtb.api` binds IPv4
#    loopback and deliberately does not listen on `[::1]`
#    (docs/NON-GOALS.md); vite binds `::1` ONLY. So the API answers at
#    http://127.0.0.1:8010 and the shell at http://localhost:5183 --
#    127.0.0.1:5183 refuses the connection. Measured, after a draft of
#    the launcher printed 127.0.0.1 for both and handed over one dead
#    link.
#
#    Candidate dossiers fetch persisted Monte Carlo fan-chart evidence at
#    GET /candidates/{candidate_id}/monte-carlo-visualization. The route is
#    SELECT-only: it never reruns or repairs Monte Carlo. `legacy_absent`,
#    `malformed`, and `unsupported` are truthful outcomes, not retry signals;
#    the UI keeps the aggregate drawdown ladder visible and never synthesizes
#    paths or interpolates a cone.
./.venv/Scripts/python.exe -m rtb.api --db research.db --registry config/terminals.yaml

# 2. MCP stdio server -- the RTB-Flow authoring/verification surface any
#    compatible terminal/TUI LLM client drives. --terminal-id/--db/--registry
#    are required for BOTH modes. The other seven below are
#    `_RESEARCH_REQUIRED_FLAGS`: REQUIRED for a `research` terminal and
#    REFUSED for `audit_readonly`.
#
#    REQUIRED IS NOT THE SAME AS "PASSED ON THE COMMAND LINE", and this
#    line used to say the seven were flags and that omitting one exits 2
#    -- full stop, with the correction three paragraphs down where a
#    reader who trusted the first statement never arrives. Measured
#    against a checkout carrying `config/active-research.json`: omitting
#    all seven exits 0, prints `[rtb.mcp] bound from <path>: campaign_id,
#    symbol, ...` and serves. What exits 2 is a research terminal with
#    neither a flag NOR a file entry for a value. Read the file
#    paragraph below before concluding a launcher is misbehaving.
./.venv/Scripts/python.exe -m rtb.mcp --terminal-id research_01 --db research.db \
  --registry config/terminals.yaml --campaign-id <public-campaign-id> \
  --symbol EURUSD --period M15 --from-date <iso> --to-date <iso> \
  --min-trades 30 --staging-root C:/MT5/Research-01/MQL5/Experts

#    THE SEVEN RESEARCH FLAGS MAY NOW COME FROM A FILE, and for most
#    work they should. The MCP stdio server is spawned from a CLIENT-SPECIFIC
#    server configuration; this repo ships no `.mcp.json`, and that filename is
#    not a universal MCP contract. Clients cache their process specification for
#    an open session, so editing any client config does not retarget that session.
#
#    Keep whichever client-specific server spec you use campaign-agnostic
#    (terminal, db, registry) and declare the rest once:
#
#      ./.venv/Scripts/python.exe scripts/dev.py --bind-campaign <public-campaign-id>
#
#    ONE ARGUMENT, and that is the whole point: symbol, timeframe and
#    the evidence window come from the campaign row, so nobody retypes
#    what the campaign already declares. `--staging-root` is the only
#    other flag it accepts. There is no `--symbol` and no `--period`;
#    an earlier version of this line offered both, with a stray `#`
#    before them that turned the copy-pasteable command into a bare
#    `scripts/dev.py` -- which RESTARTS the API and the React shell and
#    writes no binding at all.
#
#    THE SAMPLE ITSELF CARRIED THAT `#` until this commit, one line
#    above the paragraph warning about it: the bogus flags were dropped
#    and the stray `#` was left behind, so the trap outlived its own
#    description. Note also what happens to the OTHER repair: restoring
#    the `\` continuation and keeping the flags produces a command that
#    LOOKS right and exits 2 with "unrecognized arguments", writing
#    nothing and leaving the stale binding the command was run to
#    replace. Fixing a broken command's SHAPE without running it makes
#    it more dangerous, not less. It is one short line now, so there is
#    no continuation left to mistype.
#
#    That writes `config/active-research.json` (per-machine, gitignored),
#    validating the campaign against the database read-only and
#    defaulting the evidence window to the campaign's own TRAINING
#    period -- CLAMPED, not copied: `to_date` is `min(train_end,
#    oos_start - 1 day)`, so the startup check cannot refuse what it
#    wrote. The clamp is load-bearing and this line used to say "disjoint
#    by construction" instead, which is the claim `binding_for_campaign`'s
#    own docstring records as a first version's error: the campaign
#    window contract explicitly ALLOWS `train_end_utc == oos_start_utc`,
#    and an unclamped `to_date` then landed on the FIRST out-of-sample
#    day. A NEW server start picks the campaign up from that file with
#    no editing, since the server reads it at process start. An ALREADY
#    OPEN research session needs no restart: its own `bind_campaign`
#    tool switches campaign in place, deriving the same window through
#    the same `binding_for_campaign()` rule. The file still decides
#    what the NEXT start binds to.
#
#    A research terminal with neither a flag nor a file entry still
#    exits 2 naming what is missing. `--no-active-binding` ignores the
#    file for an invocation that means to be self-contained.
#
#    THE MERGE IS SCOPED BY MODE, and this line said the opposite --
#    that it "runs BEFORE the mode check so the rule judges the resolved
#    values", which describes the RETIRED first version. `_bootstrap()`
#    calls `_apply_active_binding_or_exit()` only `if cfg.mode is
#    Mode.RESEARCH`, so an `audit_readonly` terminal never reads the
#    file at all: a file-supplied value is IGNORED, never refused. The
#    retired behaviour broke System B outright -- at that time `POST /campaigns`
#    wrote that file on every campaign creation, so from the first
#    campaign onward EVERY `audit_readonly` start exited 2 refusing seven
#    flags the operator never passed. What IS still refused, and is the
#    case the rule was written for, is an `audit_readonly` invocation
#    that names a research-only flag EXPLICITLY.
#
#    A FLAG STILL BEATS THE FILE. `merge_into()` fills only fields the
#    command line left as `None` ("THE COMMAND LINE WINS, always"), and
#    `_apply_active_binding_or_exit()` returns without opening the file
#    when nothing is missing. So a client spec that still carries all
#    seven research values
#    makes the binding file decide NOTHING, and `--bind-campaign` a
#    silent no-op across even a full reconnect. Keeping the client-specific
#    server configuration campaign-agnostic is what makes the
#    binding file authoritative; it is not tidiness.

# 3. System-A driver -- drives ONE minted candidate to a terminal outcome.
#    --config is required on EVERY invocation, first drive or resume alike.
#    Operator reports are written by default; --no-report opts out and
#    --report-base-url sets the host the printed http link points at.
./.venv/Scripts/python.exe -m rtb.orchestrator --candidate-id <public-candidate-id> \
  --db research.db --registry config/terminals.yaml \
  --terminal-id research_01 --config config/pipeline-h4.json --symbol EURUSD --period H4 \
  --tick-pin-terminal-dir C:/MT5/Research-01

# 4. Operator reports for work that did NOT go through a driver. Read-only:
#    parses tester reports that already exist and writes HTML into the SAME
#    tree, through the SAME ReportWriter, into the SAME index. It never
#    connects to MT5 and never launches a terminal.
#
#    IT DOES OPEN THE DATABASE NOW, and this line said it never did until the
#    `robustness` subcommand landed. STRICTLY READ-ONLY, enforced rather than
#    intended: `sqlite3.connect("file:...?mode=ro", uri=True)`, never
#    `rtb.storage.db.connect()`. That distinction is the whole safety of the
#    subcommand -- `db.connect()` MIGRATES, so handed a typo'd path it creates
#    a brand-new empty database and this command would then report, correctly
#    and uselessly, that it holds no such candidate. A path that is not
#    already a file is refused before SQLite is ever asked.
#
#    `compare` writes THREE pages -- each side's own full backtest report and
#    then the comparison, cross-linked to both. Slippage is the ONLY cost it
#    charges; the commission and spread flags are disclosure, because the
#    tester already applied both and charging them again would double them.
./.venv/Scripts/python.exe -m rtb.reporting compare \
  --base <tester-report.htm> --optimized <tester-report.htm> \
  --symbol EURUSD --period D1 --candidate-id <public-candidate-id> \
  --slippage-pips 0.5 --pip-value-per-lot 10 \
  --commission-per-lot 2.5 --spread-pips 0.5

#    `robustness` renders the walk-forward / sensitivity / monte-carlo pages
#    from what a campaign ALREADY PERSISTED. This is the only way to get them
#    for a campaign that finished before those emitters existed: the
#    measurements are not recoverable by re-running, since walk-forward and
#    sensitivity would spend a fresh set of real backtests and Monte Carlo
#    resamples the deals of a write-once out-of-sample look.
#
#    It REFUSES rather than renders on any disagreement -- if the aggregate
#    rebuilt from the persisted per-item metrics does not match the one stored
#    beside them, or if the panel's own verdict does not match the `passed`
#    the gate recorded. For a finished campaign that row is the only surviving
#    record of what the pipeline decided, so a page quietly disagreeing with
#    it has no second source to be checked against. A stage with no row is
#    reported and skipped, never invented; `--stage all` still writes the
#    pages that do exist. THE EXIT CODE SEPARATES THE TWO: 0 when
#    something was written, 3 when the candidate/database is not usable
#    or no stage had a recorded result, and 4 when a stage was REFUSED --
#    a row that disagrees with itself or with the verdict the gate
#    recorded. A refusal used to exit 0 whenever some other stage
#    happened to render, so a script could not tell "never reached that
#    stage" from "this row contradicts the pipeline".
./.venv/Scripts/python.exe -m rtb.reporting robustness \
  --db research.db --candidate-id <public-candidate-id> \
  --symbol EURUSD --period D1 \
  --stage walk-forward          # or sensitivity | monte-carlo | all (default)

#    `approval` renders the APPROVED_FOR_DEMO expediente from the database.
#    Same read-only discipline as `robustness`: --db and --candidate-id are
#    required, --symbol/--period/--design-id refine the identity. It is the
#    page migrations 025 and 026 exist to make possible -- the curve that
#    spans in-sample AND out-of-sample, which was unbuildable while a
#    candidate's own in-sample run was unattributable.
#
#    The approval projection intentionally presents in-sample and final OOS;
#    it does not imply that the selected Model4 revalidation report is absent.
#    A maintainer reading that separate measurement must authenticate the
#    selected funnel attempt first (`require_funnel_approval_authority` plus
#    `ProfessionalAttemptSnapshotRepository`), then follow
#    `CandidateBacktestRepository.get_evidence(candidate.id,
#    "winner-revalidation")` (the numeric candidate row id) to its persisted
#    backtest and use `rtb.reporting.approval._window()` for the same canonical
#    `PerformanceSummary` calculation used by approval reporting. Never select
#    the first/latest PASS,
#    scrape HTML, or call `_selected_revalidation_backtest_id()` for readback:
#    that driver function authenticates AND ingests, so it is a write path.
./.venv/Scripts/python.exe -m rtb.reporting approval   --db research.db --candidate-id <public-candidate-id>   --symbol EURUSD --period D1

#    `grid` renders one aggregate page from an OptimizationResult serialised
#    with its own `to_json()`. This is the gap it closes: an optimization run
#    outside the orchestrator leaves measured points and NO report, which is
#    exactly what happened to the first real grid this project ran.
./.venv/Scripts/python.exe -m rtb.reporting grid --result <result.json> \
  --symbol EURUSD --period D1 --candidate-id <public-candidate-id>

# 5. The APPROVED bundle -- the last mile to paper trading. Resolves one
#    APPROVED_FOR_DEMO candidate into ONE directory the operator copies into a
#    terminal: the Expert, the audited kernel headers it includes by relative
#    path, `Presets/<strategy_id>.set` (the approved inputs as a one-click MT5
#    preset, byte-identical to the tester's own `.set` writer), a params.json,
#    a MANIFEST.json and a README. The final-results detail of an approved
#    result shows the bundle folder, or the exact export command for its own
#    source when it was not exported yet (`rtb.approved_location`, a leaf the
#    API shares with the exporter). A bundle exported before presets existed
#    is refused as divergent; re-export it with `--overwrite`.
#
#    It exists because three sources disagree and the operator would otherwise
#    have to reconcile them by hand. The workspace `params.json` was written at
#    MINT time and still holds the design's DEFAULTS -- the optimization ran
#    afterwards and chose different values, and only
#    `approved_packages.manifest_json` has them. Shipping the workspace copy
#    would paper-trade a strategy nobody approved.
#
#    Verifies the SOURCE against `.rtb-verification/compile-receipt.json` and
#    refuses on any drift. It does NOT verify the `.ex5` against the candidate's
#    frozen `code_sha256`, and that is structural: `code_sha256` is the binary's
#    digest AT MINT, the orchestrator recompiles on its way to approval, and MQL5
#    builds are not byte-reproducible. Both digests go in the MANIFEST with the
#    reason they differ. Opens no terminal and writes nothing to the database.
./.venv/Scripts/python.exe -m rtb.approved \
  --candidate-id <public-candidate-id> --db research.db
```

Read "The production path (System A, end to end) — traps" below before
driving entry point 2 or 3 for real. The short version: close the specific
research terminal the readiness panel identifies as a blocker; never kill
every `terminal64.exe` by image name. The evidence window you give `rtb.mcp` must be
DISJOINT from the bound campaign's out-of-sample period.

## Package map (`backend/src/rtb/`)

| Package | What it is |
|---|---|
| `mt5client` | Read-only MT5 access (connection, account, history, market). Contains no trade method, by construction. |
| `registry` | Loads `config/terminals.yaml` into typed terminal entries. |
| `permissions` | The `Capability` enum and `build_toolset()` — the single factory deciding what a terminal's `mode` may do. |
| `tester` | Strategy Tester runner: compile, backtest, report parsing, process/launch guard, tick-data snapshots. `performance.py` adapts a parsed report into the operator metric table. |
| `storage` | The SQLite store — append-only migrations, attestation ledger, rowid audit, opening backfill, immutable research evidence, Monte Carlo visualization artifacts, request checkpoints, divergence incidents/decisions, and repositories. `attempt_memory.py` is the strategy attempt memory: read-only and coverage-only, with a source-text scan over its executable code as the guard — one guard, not a structural guarantee, as its own docstring is careful to say. |
| `analytics` | Deterministic deal analytics, baselines, and position pairing. `performance.py` is the operator metric table (`PerformanceSummary`); it takes primitives, never models, so it never imports `rtb.tester`. `sharpe.py` adds the Sharpe family and the multiple-testing correction — the one place a search COUNT changes a number. |
| `campaign` | State machine, campaign limits/usage, approval-gate freezing, manifests, and EVERY gate module — the three robustness gates plus `optimization_gate.py` and `staged_optimization_gate.py`. A gate lives here, never in the engine package it scores. `candidate_states.py` is a root-level leaf and imports nothing from `rtb`; `campaign_scope.py` was already a root-level non-leaf. |
| `campaign_creation.py` | Shared profile-bound campaign-creation authority for HTTP and MCP. It is not a root-level leaf: it imports campaign scope, fidelity, and storage authorities. |
| `robustness` | The Monte Carlo engine and its shared config/input models. |
| `walkforward` | Walk-forward engine. |
| `sensitivity` | Parameter-sensitivity engine. |
| `optimization` | In-sample candidate optimization — grid, objective, runner (Phase 9b). The `OPTIMIZED` gate itself is in `campaign`. |
| `orchestrator` | System-A candidate driver + CLI, `run_autonomous_design_pipeline()` for an already-typed design, and `screening.py`'s persisted screening-review projection. The programmatic service has no CLI or LLM interpretation; its deterministic generation/verification dependencies are caller-injected. |
| `flow` | RTB-Flow: `IDEA -> GENERATED` — contract, validator, static checks, semantic verification, minting. |
| `mcp` | The MCP server, its stdio launcher, authoring/verification surfaces, `session.py` live-session authority, and `research_workflow.py` adapters. The seven research-workflow tools are `list_selectable_execution_profiles`, `create_campaign`, `bind_campaign`, `drive_candidate`, `get_operator_job_progress`, `get_screening_review`, and `record_screening_decision`; research additionally exposes audited `release_professional_attempt_claim`. That release consumes only exact owner-absent kill-on-close proof (never timeout, force, or PID), leaves the attempt `DISPATCHED` and evidence-free, and clears only the same exact claim fields under immutable authority. It is not POST recovery or offline recovery: neither has this bound execution-claim proof. One open session can create or switch campaigns through those tools without restart. |
| `audit` | System B's on-demand audit (Phase 7) — PASS/FAIL/BLOCKED against the frozen envelope. |
| `api` | FastAPI web API (Phase 8a). |
| `tracking` | MLflow experiment tracking (Phase 8c). |
| `portfolio` | skfolio portfolio selection (Phase 8d). |
| `reporting` | The operator report: the CLI metric block, the self-contained HTML page for one backtest, and the ONE aggregate page for a whole structure of backtests. Imports `rtb.tester` + `rtb.analytics`, so **`rtb.api` may never import it** — serve the written file instead. |
| `approved` | The APPROVED_FOR_DEMO export bundle composition root. Reads the database and a generation workspace, then writes one directory an operator copies into a terminal. |
| `doctor` | Professional-readiness diagnosis and exclusive tester-profile capture composition root. |
| `operator_jobs` | Durable drive/export admission (`admission.py`), persisted projections (`projections.py`), exclusivity, supervision, reconciliation, and explicit offline recovery. A detached per-job owner is the containment holder: requester exit never kills it; if that owner dies, Job close kills its tree and the result is `lost` because in-memory evidence cannot be reconstructed. It launches only sanctioned composition roots and never owns MT5 processes discovered by inventory. |
| `owned_process.py` | Windows suspended-process launch and machine-wide Job Object ownership. Payload execution starts only after containment and explicit inherited-handle setup succeed. |
| `identifiers.py` | The third leaf, and the one the date-first identifier rule lives in. `validate_identifier()` is applied at exactly three production surfaces; see "Naming anything: date first". Imports nothing from `rtb`, for the reason the other two leaves do not. |
| `research_binding.py` | The fourth leaf. Reads and writes `config/active-research.json`, the per-machine record of which campaign the MCP server binds to. It imports nothing from `rtb`, which keeps `scripts/dev.py` outside the backend composition-root count. |
| `serialization.py` | Canonical-JSON leaf. It imports nothing from `rtb` — keep it that way; `rtb.api` may not load `rtb.tester`. |
| `reports_root.py` | The second leaf, same rule. Owns WHERE reports live and the `<stage>-<date>-<time>.html` filename contract, shared by `rtb.reporting` (which writes them) and `rtb.api` (which serves them) — two packages that may not import each other. When each parsed that filename on its own they disagreed within a day. |
| `oos_metrics.py` | The fifth leaf, and it exists because the layering rule was broken again in exactly the documented way. `rtb.api.projections` imported one metrics helper from `rtb.campaign.professional_gates`; `rtb/campaign/__init__.py` eagerly re-exports the gates, so that single import loaded `rtb.tester` and the structural scan in `test_permissions.py` failed. Stdlib only — no `rtb` import at all. A deferred import would have hidden the coupling from that scan rather than removing it, which is why the helper MOVED. |

The report's CSS/JS live in **`frontend/report/`**, not in Python string
literals — one place for everything frontend, alongside the React shell.
`shared/` holds the design tokens, layout primitives and chart kit;
each page is a folder next to `backtest/`, `grid/` and `index/`.
`rtb.reporting.assets` inlines them at generation time (the page must be
self-contained), and `pyproject.toml`'s `force-include` copies them into
the wheel.

ONE LOOK, deliberately. A selectable-theme axis briefly existed so a
proposed redesign could be rendered beside the approved design on
identical data; the operator compared the two, kept the approved one, and
the axis came out with the rejected theme. Do not reintroduce a theme
parameter to hold a single value — split `shared/` into `themes/<name>/`
only for the length of a comparison, then collapse it again. The
composition roots resolve the assets at STARTUP, because every emission
point swallows its own exceptions and a missing stylesheet would
otherwise produce a completed run that wrote no reports.

**Checked owned identity (1.17.0).** Read-only
`Trade_ReadOwnIdentityAt(ctx, owned_index, identity)` and
`Trade_ReadOwnIdentityByTicket(ctx, ticket, identity)` return a checked
`STradePositionIdentity` (ticket, position identifier, side, volume and open price).
Ownership is authenticated against the context symbol/magic and two fresh
selections must agree. Failure clears output and grants no authority. Enumeration
is bounded to 4096 positions; its index is transient, so retain the ticket and
reauthenticate on later use. These readers intentionally do not require SL/TP:
an owned position without a protective stop must remain observable for an already
authorized exit. This grants neither a confirmed fill nor protection, a new entry,
an automatic corrective close, or a reset of uncertainty. Existing stop readers
and tightening guards still require their original protective-bracket evidence.
Observations are cooperative, not atomic or restart/broker-runtime proof.

**Checked ordinary market entries (1.16.0; controlled-MQL verified).**
`Trade_OpenLongChecked(ctx, lot, sl, tp)` and `Trade_OpenShortChecked(...)`
return `ENUM_TRADE_MARKET_RESULT` directly; never interpret it as a boolean.
They require a checked flat owned book, no current symbol exposure/orders under
any magic, positive SL, optional zero TP, and `max_positions == 1`. They attempt
one synchronous SDK entry with unchanged volume/SL/TP and legacy filling mode.
`TRADE_MARKET_REJECTED_NO_MONEY` requires the explicit 10019 refusal, zero result
deal/order/executed volume and checked post-call symbol/owned flatness. It grants
no fill and no immediate retry; a later fresh eligible signal may try its own entry.
`TRADE_MARKET_FILLED` requires DONE, checked owned position/bracket/volume, matching
result/deal/order/position identity and fresh native deal evidence. Other or missing
post-dispatch evidence, including PLACED/partial/TIMEOUT, returns
`TRADE_MARKET_UNCERTAIN` and latches new entries. No latch is cleared, no corrective
close/modify is sent, and checked close APIs remain available. Input/admission
refusals send nothing. Consume the result directly in `OnTick`; aliases, forwarding,
discarded returns and `RtbMarket_*` internals are refused by static validation.
Legacy bool entry, close and stop-tightening APIs and old workspace pins are unchanged.
These are cooperative observations, not atomicity, restart durability, broker execution
or a realized-loss guarantee. Native compilation and newline-normalized source-exact
MQL execution under controlled SDK/read responses passed, including a TIMEOUT-as-rejection
negative control. These bounded scenarios do not cover every native failure predicate
or prove real SDK/broker behavior. Source-v2 native pipeline proof and qualification
remain separate and pending.

**Checked own book (1.15.0).** Read-only `Trade_ReadOwnBook(ctx, own_positions,
own_pending)` counts context-symbol/magic positions and all six resting order types,
including limits and stop-limits, without journal activation, files or global cache.
Only true authorizes consuming counts; false clears both outputs but is NOT flat proof.
Two checked inventories must agree on totals, ordered tickets and identity/properties;
invalid context, failed reads, duplicate tickets, unsupported kinds, nonfinite/nonpositive
volume, negative totals or more than 4096 positions/orders refuse. Work is bounded
(two passes, bounded duplicate comparisons). Churn observed between scans refuses,
including an order filling between the position and order scans; this is cooperative
observation, not an atomic broker transaction or protection against changes wholly
between observations. Existing count, admission, pending and stop APIs are unchanged.
The getter is not a checked mutating wrapper; generated native-book bypass bans remain.
Synthetic mirror/source checks are not native compilation or broker runtime proof.
Existing workspace pins are not rewritten.

**Owned-close history query (1.14.0).** Read-only
`Trade_ReadOwnCloseBetween(ctx, from_time, to_time, has_close)` checks an inclusive
broker-time window, including manual exits with zero exit magic, through market
position entry lineage. Callers must check the returned boolean before consuming
`has_close`; failure clears it but does not establish absence. Use the current H1
bar start through `TimeCurrent()` for the approved no-reentry rule. No instance
cache or journal state is used, so restart queries the same broker facts.
OUT/OUT_BY and partial closes are supported; INOUT lineages, mixed ownership,
missing entry evidence, invalid/future times and failed native reads refuse.
Range candidates are snapshotted before position selection resets native history.
Limits are 4096 range/position deals and 16384 total inspected deals per call;
excess refuses rather than truncating. This is cooperative broker-history evidence,
not atomicity against concurrent history changes or native runtime proof.
Generated native-history bypass bans remain unchanged; this getter is not a
mutating checked/direct wrapper. Existing workspace pins are not rewritten.

**Kernel stop tightening (1.13.0).** Read-only
`Trade_ReadOwnStopAt(ctx, owned_index, snapshot)` enumerates protected own positions
using a zero-based transient index; `Trade_ReadOwnStopByTicket(ctx, ticket, snapshot)`
reauthenticates the exact ticket. Both return checked `STradeStopSnapshot` values
only on success; failed reads grant no authority to consume output. Enumeration
is not an atomic portfolio snapshot: retain tickets rather than indices.
`Trade_TightenOwnStopByTicket(ctx, ticket, new_sl)` independently tightens that
owned position, retaining its TP without modifying another position. Zero,
missing/stale or foreign tickets refuse. It rechecks the same ticket's ownership,
identity, exposure and bracket before and after one modification, reuses the
legacy grid/stop/freeze guards, and latches entry uncertainty on unconfirmed
post-dispatch outcomes. Consume this mutator directly in `OnTick`; aliases,
forwarding and native bypasses remain forbidden. The read-only snapshot helpers
are not mutating wrappers. Existing workspace pins are not rewritten.
The legacy `bool Trade_TightenOwnStop(ctx, new_sl)`
resolves exactly one own position internally; zero/multiple matches refuse without
mutation. It requires an existing positive SL, a strictly tighter tick-grid SL,
unchanged TP, checked symbol/magic/ticket/position identity and exposure snapshots,
and broker stop/freeze compatibility. BUY tightens upward against Bid; SELL
tightens downward against Ask. Equal SL, missing SL, invalid reads/prices and incompatible
broker constraints return false before dispatch. Only synchronous completed
`DONE`/`NO_CHANGES` plus matching authenticated terminal readback returns true.
Any unconfirmed post-dispatch outcome returns false and permanently blocks new
entries using the existing latch; it neither retries nor closes, and close wrappers
remain available. Consume the boolean directly in `OnTick`; aliases/forwarding
and native modify/query bypasses remain forbidden. Strategy-specific BE/trailing
thresholds stay outside the kernel. Readback cannot make concurrent actors atomic,
and a stop is not a guaranteed realized-loss ceiling. Deterministic Python
models/source checks are not MQL5 compilation or broker execution evidence.
Existing workspace integrity/version pins are not rewritten by this maintenance.

**Pending namespace preparation (K2a).** The kernel declares optional
`input string InpRTBPendingNamespace = ""`; it never invents one at EA initialization.
The existing `run_backtest()` boundary always injects a 64-lowerhex namespace
through its `.set`, binding the resolved job path, effective tester configuration,
encoded ordinary inputs and expert binary digest. Reinitialization within one
frozen tester run retains that input; distinct jobs/configurations receive distinct
scopes. Caller-supplied reserved keys, including empty values, are refused before
artifacts or dispatch. Ordinary inputs and attestation identities remain unchanged;
nonkernel experts may ignore the extra input. This introduces no registry lifecycle.
Replay prevention belongs to the kernel within one frozen tester run/namespace and
its file sandbox; independent native backtests have their own authority. No backend
digest proves EA behavior, disk persistence or physical crash durability.

**Optional native common-files root observation (K2p).** Profile capture records
`commondata_path` only from native `terminal_info`, under verified observed
terminal provenance; it cannot be declared or operator-corrected. Missing, null
or empty native values remain omitted; malformed nontext/whitespace values refuse.
The optional runtime field retains schema version 1 and is omitted from canonical
bytes when `None`, preserving legacy profile hashes and ordinary nonpending use.
Historical records are never filled or corrected. Receipt validation accepts only
this conditional profile field; effective tester fields are unchanged. This is
observation, not filesystem confinement, provisioning, pending-call authority or
native execution proof; those custody/dispatch protections belong to K2q.

**One-use common-files preparation (K2q).** `PendingRegistryAuthority.from_profile()`
derives optional custody only from the validated captured profile's `commondata_path`;
absence retains nonpending compatibility. It never guesses APPDATA, broadens the
research prefix, changes ACLs or selects tester agents. All path components refuse
symlinks/reparse aliases. Only the exact captured Common root and its Files directory
accept either current-user or Builtin Administrators ownership; SYSTEM and foreign
owners still refuse. Private RTB subtree, job, receipt and journal objects require
current-user ownership. All objects refuse active foreign writable principals beyond
SYSTEM and Administrators; unreadable/null/unrecognized ACL authority refuses.
Fresh owner/DACL checks run on recheck even when filesystem identity is unchanged.
This policy exception changes no Windows ownership or ACLs.

Before dispatch, exclusive `pending-registry-issued.json` creation in the existing
job directory consumes issuance, then creates only
`Files/RTBPending/v1/<64-lowerhex-namespace>/journal`. Its EMPTY wire bytes are exactly
`RTB_PENDING_V1|<namespace>|<captured_profile_sha256>\r\n`. The external custody-bound
receipt records root, profile, job, namespace and journal digest; namespace binds
exact encoded inputs, effective config and binary identity. Existing, lost, partial
or foreign issued state is a refusal, never append/reset/delete/retry. fsync plus
independent readback is not physical power-loss durability or protection against
wholesale deletion by trusted same-user/privileged actors; component snapshots
cannot eliminate filesystem races. Existing durable reservations/execution claims
remain authoritative; this adds no replay coordinator.

`InpRTBPendingCommonRoot` and `InpRTBPendingProfileSha256` accompany the existing
namespace through the same tester `.set`; all three reject caller substitution,
including empty/equal values. Program inputs participate in namespace identity,
not ordinary-parameter attestation/effective evidence. Profile-aware native paths
and MCP rebind resolve current captured custody, omitting the new keyword entirely
when absent for legacy factories. Optional kernel inputs default empty. K2b
compares the actual native root before granting FILE_COMMON authority, implements
intent records, and stores tickets as decimal strings, never doubles. K2q fake
filesystem tests are not native compilation/runtime/file-mapping proof; K3 remains.

**Internal existing-journal authority (K2b1, integrated with K2b2).** `TradeManagement.mqh` reserves
all `RtbPending_` names for kernel-only journal helpers, types and state; generated
source cannot reference them, including aliases or token-paste routes. The public
K2b2 wrappers below supply positively verified broker facts before settlement.

The reader accepts only the unchanged native K2q ASCII genesis at
`RTBPending/v1/<namespace>/journal` under an exclusive `FILE_COMMON` binary handle,
a matching observed common root (Windows case/slash/trailing normalization), and
64-lowerhex namespace/profile inputs. It never bootstraps, resets or deletes state.
A read/write open can create an empty file during a race; empty/missing/foreign
headers confer no authority. Initial context binds account, server, symbol and
magic with delimiter-safe UTF-8 hex encoding. Journal records are CRLF ASCII,
`sequence|kind|hex-intent|spec|decimal-ticket|checksum`, with sequential ordinals,
canonical uint64 decimal tickets, FNV-1a uint32 checksums (corruption detection,
NOT authentication), 17-significant-digit float roundtrips and immutable specs.
The spec is `side,entry,SL,TP,volume,expiry,cash-risk`; numeric prices, volume and
risk are positive finite values, except optional canonical zero TP. Limits are
65536 intents, 2048 bytes per record, 128 MiB per journal and 64 printable-ASCII
characters per intent. Bounded hash lookup and an active working set avoid scanning
all historical intents on every entry. Initial replay still reads the bounded
journal into memory; synthetic checks do not establish native performance.

`RESERVE` precedes placement; only verified wrapper evidence can settle
`LIVE(ticket)` or definitive `REJECTED`. Live records can become proven
`FILLED`/`CANCELED`/`EXPIRED`, or reserve cancellation before its dispatch.
Unsettled placement/cancel reservations and explicit `UNCERTAIN` block new entries
on replay; absence never establishes that a request was not sent. Terminal records
cannot resurrect and existing intent IDs cannot place again. Any runtime I/O
uncertainty latches refusal for the current instance; a failed reservation never
permits dispatch. A complete valid settlement can survive a failed flush/seek/readback
acknowledgment. Restart replays that settlement, not the runtime latch: a valid,
verified terminal settlement may permit new intents, never replay of the old intent.
An unsettled reservation or explicit `UNCERTAIN` still blocks; partial/corrupt records
refuse recovery, and missing settlement evidence never implies no dispatch. K2b2
wrappers verify broker facts BEFORE settling, not after acknowledgment.
There is no extra crash marker or guarantee that every lost acknowledgment creates
a permanent barrier. The additive `BIND` record stores authenticated setup
milliseconds beside the decimal ticket before `LIVE`; original request specs stay
immutable. Historical `LIVE` records without that identity remain parseable but
cannot authenticate an order or admit a new entry. Checked flush/readback is not hardware/power-loss proof. Replay is bounded and cached with offset/size checks;
the exclusive handle remains owned until runtime teardown/autoclose. Same-user or
privileged out-of-band replacement remains outside cooperative custody. Python
mirrors, temporary-file tests and source checks are not MQL5/native execution proof.

**Checked pending execution (K2b2, kernel 1.12.0).** Public operations:

- `bool Trade_PlaceOwnStop(ctx, side, entry, sl, tp, volume, deadline, intent_id,
  cash_risk_ceiling)` accepts only `ORDER_TYPE_BUY_STOP`/`ORDER_TYPE_SELL_STOP`.
  Broker trade/order/protection/expiration permissions, grid/quote/stop/freeze
  geometry, lots and same-direction aggregate volume (including foreign exposure
  read-only) must pass. USD account currency and existing `Risk_LotForCashRisk`
  constrain projected initial price-stop risk; zero TP is optional. No FX guessing,
  profit policy or exact realized-loss claim is introduced.
- `bool Trade_CancelOwnStop(ctx, intent_id)` reserves cancellation before one
  synchronous deletion of the exact saved authenticated owned ticket. Only checked
  `CANCELED` history with full unexecuted volume and no matching executed deals,
  plus completed local/server result, returns true. Disappearance is insufficient;
  fill/expiry remains its own status, never cancellation or flatness.
- `ENUM_TRADE_PENDING_STATUS Trade_OwnStopStatus(ctx, intent_id)` returns checked
  LIVE/FILLED/CANCELED/EXPIRED/REJECTED/UNKNOWN/NEVER_RESERVED without exposing a raw
  query or ticket. It may append verified settlement: it is **not SELECT-only**.

Every placement consumes immutable intent before one synchronous SDK
BuyStop/SellStop call; existing IDs never resend. A narrow kernel-only CTrade
adapter validates the expected pending request and forces `ORDER_FILLING_RETURN`
in the final effective request and SDK snapshot before one explicit base send.
Installed SDK early preflight can still refuse unsupported flag patterns; no raw
fallback or retry bypasses it. Local success or PLACED/DONE alone cannot settle:
exact ResultOrder, no immediate result deal, symbol/magic/type, setup milliseconds,
full volume, entry/SL/TP, specified expiry and RETURN live readback must agree.
Known tickets reconcile exact live/history identity and checked matching deal
volume before new admission. Partial, missing, foreign or uncertain facts block;
no absent-data inference settles cancellation/expiry. Cancellation of another
known LIVE intent remains available while entries are blocked and ledger healthy.

All market-entry wrappers share checked own-position plus resting-order capacity
and activated-journal uncertainty admission. Empty root/profile inputs preserve
legacy market use only without own pending orders; activating pending support
requires matching native root, external genesis and context. Default-empty inputs
never provision themselves; human/demo operation needs separate provisioning and
operational authorization. TightenOwnStop's unique-position contract is unchanged.
Pending mutation/status calls must be consumed directly in OnTick, with no
aliases/forwarding. Generated-source native mutation/file/query bans remain.
No OCO, reversal, auto-close, reset, retry or live installation is added. Readback
is cooperative evidence, not atomicity against concurrent actors or power-loss
proof. Synthetic models/source checks are not MQL5 compilation or broker execution;
K3 native validation remains separately authorized future work.

The audited MQL5 kernel lives at `backend/mql5/`, deliberately OUTSIDE
`src/rtb` (it is sha256-pinned, not importable Python). Generation
workspaces are written under `backend/var/generation/<design>/`.

## How to run tests

```bash
pytest
```

`pyproject.toml` configures `testpaths = ["backend/tests"]` and
`pythonpath = ["backend/src", "backend"]`, so this works from the repository root
with no extra flags. Tests marked `@pytest.mark.mt5live` or
`@pytest.mark.real_terminal` require a real running MT5 terminal and are
excluded by default via `addopts = "-m 'not mt5live and not real_terminal'"`.
Prefer the pinned interpreter explicitly:
`./.venv/Scripts/python.exe -m pytest -q`.

**Every pytest run isolates the per-user evidence signer (T1c).**
`backend/tests/conftest.py` points `LOCALAPPDATA` at a session root it creates
with `tempfile.mkdtemp` (prefix `rtb-pytest-signer-`, inside the OS temp
directory) in `pytest_configure`, BEFORE collection, so module-level code, every
test and every subprocess that spreads `os.environ` resolve
`rtb.storage.evidence._local_authority_path()` there and never in the user's
profile (an optional signer load still reads an existing local signer even with
the external test key set). A test may still monkeypatch `LOCALAPPDATA` to its
own `tmp_path`. `pytest_unconfigure` restores the caller's value and removes
only that root (ownership token, direct child of the temp directory it was
created in, recorded at creation so a test that moves `tempfile.tempdir` or
`TMP`/`TEMP`/`TMPDIR` cannot strand it, never a symlink or junction); a nested
pytest uses its own root. No manual wrapper is
needed; production signer policy is unchanged.

Integrity snapshots run outside the standard function-scoped `monkeypatch` lifetime.
The shared fixture declares the library/binding guards and `tmp_path` as dependencies,
so its own patches are restored before temporary cleanup and protected-state checks.
Tests still exercise patched stat/realpath/write behavior; do not disable snapshots or
undo another fixture's patches early to avoid teardown failures. A custom external
pytest launcher must protect its entry point for Windows spawn, isolate authority
before imports, and preserve per-phase results/captured output incrementally.

**Test temporaries stay in the system TEMP, and only failures keep them.**
`pyproject.toml` sets `tmp_path_retention_policy = "failed"`: a passing
test's `tmp_path` is removed when it finishes, and the session basetemp is
removed when every test passed. That does NOT remove `tmp_path_factory.mktemp`
directories before session end, files written outside `tmp_path`, or a
custom `--basetemp` (never removed at session end), so it is test hygiene,
not production cleanup. Never pass a permanent `--basetemp` under the
repository, `backend/var` or an evidence directory: a basetemp left under
`backend/var/diagnostics/` escaped retention entirely. A test that needs a
huge LOGICAL file must make it sparse before extending it (see
`test_smoke_sparse_history_uses_bounded_anchors`), and assert the allocated
bytes, because NTFS otherwise allocates every skipped byte.

Local gates are the sole ordinary authority. GitHub is source-code backup only;
hosted Actions is intentionally disabled and must not be treated as delivery
evidence.

Every new migration must pass the clean-database gate before commit:

```powershell
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_local_migration_gates.py
```

That gate creates temporary on-disk databases, exercises the sanctioned
`python -m rtb.api --db <temporary-path> --init-db` entrypoint, verifies the
migration ledger and integrity checks, and requires a fresh database to have the
same canonical latest schema as an upgrade from the immediately previous
version. It never migrates `research.db`.

Release evidence changes with every revision. Use the canonical, dated evidence
in `README.md` rather than copying counts here. Gated real-terminal results are
historical measurements, not a promise that the current machine can reproduce
them without the documented terminal and environment opt-ins.

**DO NOT ADD `--ignore=backend/tests/test_mcp_server.py` BY REFLEX.**
This line used to prescribe it, on the grounds that `mcp` was an
optional package that might be absent. It is not optional: `mcp>=1.28.1`
sits in `[project] dependencies`, so the venv this section tells you to
build always has it, and the `--ignore` silently skipped a whole test
module in the one environment where it would have run. Use it only if
you are on an interpreter that genuinely lacks the package, and say so
when you do. The frontend has its own suite:
`cd frontend && npm test` (Vitest), kept separate from `pytest`.

### Linting: `ruff check` is the gate, `ruff format` is NOT

The lint gate is `ruff check` (`select = ["E", "F", "I", "UP", "B"]` in
`pyproject.toml`). It passes clean on `main` and must stay that way.

**`ruff format` was never adopted by this project.** There is no
`[tool.ruff.format]` section and no CI workflow. Running
`ruff format --check` on `main` therefore reports a large "would be
reformatted" count — **330 files as of 2026-08-26**, up from the 155 this
section recorded on 2026-07-30 and the 127 before that, purely because the
codebase grew. That number
measures the codebase against a formatter it does not use, so it is
noise, not debt, and it is not a regression any individual change
introduced. Treat it as a measurement that drifts, never as a constant to
compare against.

Do not "fix" it. Reformatting every one of those files would rewrite safety-reviewed
engine/gate code, invalidate every content-bound review receipt, and
collide with in-flight work in other worktrees — all for zero enforced
benefit. Adopting a formatter is a deliberate project decision that needs
its own change (add `[tool.ruff.format]`, reformat once, land it alone),
not a cleanup folded into unrelated work.

## Phase status

See `docs/ROADMAP.md` for the authoritative table. Snapshot: **Phases 1-8
are complete and archived** (Foundation, Strategy Tester, Persistence &
Analytics, Campaign state machine + OOS lock, Robustness engines,
Approved-package freezing, System-B audit tooling, and Phase 8 —
web API + hardening + React shell + MLflow + skfolio). **Phase 9** is
likewise done and archived: **9a** (single-candidate System-A
orchestrator driver), **9b** (in-sample candidate-optimization engine +
`OPTIMIZED` gate, package `rtb.optimization` + migration 010), and
**9-front** (the `GENERATED -> COMPILED -> SMOKE_TEST_PASSED` compile +
smoke pipeline front). Phase 9's live-E2E path is no longer merely coded:
the whole `-m "mt5live or real_terminal"` selection now RUNS against real
terminals — see "The gated E2E backlog is closed" below.

**P3 product and observability — DONE.** The typed-design programmatic service
composes design registration, bounded generation, authoritative
minting, and the existing candidate driver with persisted-state resume and an
atomic handoff claim. Report sidecars, snapshots, `GET /reports`, and the index
carry validated search cost without recomputing attempt breadth. The React UI
ships complete candidate dossiers and a persisted Monte Carlo fan chart. The
database schema is defined by `rtb.storage.schema.latest_version()` and the
append-only `MIGRATIONS` tuple; never copy its current numeric value here.
Migrations 031-036 add durable jobs/ownership,
canonical tester profiles, professional evidence, causality/true WFO, and request
idempotency; 037-044 add profile provenance, authenticated attempts, causal
authority, resumable true-WFO checkpoints, generation authority, final-OOS
authority, and staged-optimization authority; 045-046 admit pre-OOS sensitivity
evidence and bind a campaign's single OOS dispatch to one owning candidate;
047 onward carry the durable operator-job half — frozen pre-OOS robustness
evidence, staged execution jobs, drive and profile-capture deadlines, staged
promotion lineage identity, failed-drive recovery and its rowid guard, the
real-tick admission policy, job progress/watchdog with its identity guards, and
the closed execution-fidelity funnel.
Rollback restores an offline,
verified backup and never down-migrates in place. The
React shell is now the unified interactive operator path and never authors.
It monitors MCP-authored request checkpoints and lineage through GET projections.
Direct MCP tools do not sequence their own calls; the server has not become
a client sequencer. For normal unattended use, the shared client
`backend/src/rtb/mcp/unattended_client.py` codifies the supported call order
and reuses the native driver. `AUTOMATIC` continues within existing authority
and policy; `STAGED` retains its durable checkpoints. Manual MCP calls remain
a compatibility/diagnostic path, not preferred LLM-authored choreography.
The separate `run_autonomous_design_pipeline()` surface begins from an
already-typed design, has no LLM interpretation or CLI, and receives
deterministic generation dependencies from its caller. Only the generic MCP
`compile`/`backtest`/`optimize` tools are declaration-only; the specific
authoring verification tools execute real gated work.
See the measured release baseline below; rerun the suites instead of treating
counts as permanent constants.

**RTB-Flow generation front — DONE (SDD change `rtb-flow-generation-front`,
package `rtb.flow`).** The previously-deferred `IDEA -> GENERATED` edge is
now built and on `main`, delivered as slices 1-4b-ii (contract + validator
+ audited MQL5 kernel; static validator + scaffolding + bounded loop;
semantic verification + traceability; `strategy_designs` table + minting
writer; and the research-mode MCP tool surface for authoring +
verify/`freeze_and_mint`). Codegen is **Model A** (Claude Code drives the
MCP tools; server side only, real MetaEditor/backtest gated). Added
migration **015** (`strategy_designs`) and three new NON-TRADE research-
only capabilities (`AUTHOR_STRATEGY`, `VERIFY_STRATEGY`, `MINT_CANDIDATE`);
the safety invariant holds (no trade capability, `AUDIT_READONLY`
unchanged, the write tool is sandboxed to the generation workspace).
**RTB-Flow is now COMPLETE (Slices 1-5).** Slice 5 adds an ADVISORY
structural `fingerprint` on `strategy_designs` (migration 017) for
anti-repetition — surfaced via `check_prior_attempts` + a `prior_attempts`
field on `register_strategy_design`; it never blocks. Two post-slice
**Judgment Day** forensic audits then hardened the whole front (round 1:
verification-pipeline bypasses; round 2: schema/minting integrity, adding
migration 016's `design_json`/`created_at` write-once triggers).

**Audit batch R2 — closed (2026-07-26/27).** Four findings from an
external review round were dated against `main` before any work started:
each was reproduced with a purpose-written control run against BOTH the
pre-fix commit and `main`, which separates a finding that was never real
from one that was real and is already closed. **R2-S1** (macro-indirected
`#include` invisible to the static scanner) and **R2-S3** (a negative lot
accepted when a `fixed_cash_risk` design declared no lot bounds) were
both real and both ALREADY closed by commit `ae23b82d`; the report simply
predated it. No code changed for either. The other two were live and are
now closed by two SDD changes:

- **`rtb-flow-condition-scale-declaration`** (R2-S2). The explicit
  `condition_tolerances` ceiling was a single proportional factor, and
  its justifying comment was off by 10x — it claimed ~22 pips at EURUSD
  scale for a window that actually granted ~217, letting a registrable
  design VERIFY a bar 100 pips from its own acceptance example. A single
  factor cannot serve both regimes the field exists for (~0.2% for FX,
  ~3.7% for one RSI unit), and magnitude cannot pick between them —
  USDJPY at 150.25 and RSI at 70.0 are the same size. So the scale is now
  DECLARED, not inferred: optional `AcceptanceExample.condition_scales`
  maps each condition key to `price` (0.2% relative, unit-invariant) |
  `indicator` (flat 1.0) | `zero_centered` (flat 0.1); an UNDECLARED key
  fails closed to the strict price grade. `StrategyDesign.schema_version`
  widened to `Literal[1, 2]`; registration requires `2` when any example
  declares scales. Admission-only — no stored design becomes
  unconstructible or newly refuted on read-back.
- **`rtb-storage-migration-attestation`** (R2-C7). `apply_migrations()`
  gated on `PRAGMA user_version` alone, so a database reporting version N
  asserted it had traversed 1..N while nothing attested the bytes
  executed were the ones this codebase defines. **Migration 019** adds a
  write-once `schema_migrations` ledger recording per-migration
  `script_sha256` and `schema_sha256`, written INSIDE the same
  transaction as the migration it attests. Existing databases adopt via
  verify-then-adopt; a schema mismatch is refused with zero mutation
  unless the caller passes an explicit `adopt_mismatched_schema=True`,
  which records the genesis as `'blessed'` so degraded attestation stays
  visible. `rtb.storage.attestation.verify_migration_attestation()` is
  the explicit audit entry point — never called from `db.connect()`.

The ledger's trust root is EXTERNAL, not self-certifying: its script-hash
rule is byte-identical to the golden pins already maintained in
`test_storage_schema_migration_006.py`, so ledger rows 1-6 cross-check
against constants kept independently of it. Bootstrap honesty is
structural rather than documentary — the CHECK `(source='executed') =
(version>=19)` makes it impossible for any row below 19 to claim
execution. Rows 1..18 are backfilled from schema equivalence and attest
NOTHING about execution history; 019's own row is self-reported.

The live SQLite schema version is `rtb.storage.schema.latest_version()`;
`schema.MIGRATIONS` is the authority and `docs/ROADMAP.md` its compact human
summary. Never copy the current numeric value into another narrative. The
ROADMAP's "Durable execution and supervision" section covers 047 onward, which
landed as folderless commits with no `openspec/changes/` folder. Read the
migration tuple, never a prose number, when the two disagree. Migrations 031-036 cover jobs
through research requests; 037-044 cover profile, attempt, causal, resumable-WFO,
generation, final-OOS, and staged-optimization authority; 045-046 cover pre-OOS
sensitivity evidence and OOS dispatch ownership; 047 onward cover pre-OOS
robustness results, durable staged execution jobs, drive deadlines, staged
promotion lineage identity, failed-drive recovery (and 054's rowid guard on it),
the real-tick admission policy, profile-capture deadlines, and operator job
progress/watchdog with 057's identity guards. Migration 058 adds the closed
execution-fidelity policy, Model1 selection-only results, decisive Model4
revalidation attempts, and calibration outcomes. Migration 059 records closed-bar
divergence incidents and one audited disposition; migration 060 adds the opt-in
screening checkpoint. Migration 061 is described under "Professional operator
flow and process ownership" above. Migration 062 adds `shortlist_position` and
`retry_ordinal` to `professional_stage_attempts` — the retry lineage a SECOND
decisive revalidation needs, with a partial unique index scoped to
`winner-revalidation` and the write-once triggers rebuilt around it; existing
rows adopt `shortlist_position=ordinal, retry_ordinal=1`. Migration 063
rederives the funnel calibration trigger's required attempt count from the
frozen shortlist's OWN width instead of a literal two, so a shortlist that
legitimately promoted one point can still reach a terminal verdict. Migration
064 pins a campaign's OOS promotion policy write-once at creation
(`campaign_oos_promotion_policies`), so the approval bar is chosen before any
measurement exists rather than from whichever `--config` a later drive happened
to pass; a campaign with no row keeps the pre-064 behaviour and nothing is
backfilled. Migration 030 has no
legacy backfill; candidate reads never reconstruct missing visualization evidence.

### Professional evidence HMAC authority

Personal/local operation requires no manually supplied key. On the first required
professional operation, RTB creates a random 256-bit HMAC authority, protects it
with Windows DPAPI for the current user, and reuses it from
`%LOCALAPPDATA%\RTB-MT5\professional-evidence-authority-v1.json`. Corrupt,
unreadable, or undecryptable local state fails closed instead of being replaced.

`RTB_PROFESSIONAL_EVIDENCE_KEY` is only an advanced external-custody override.
When configured, it must be lowercase hexadecimal with at least 32 bytes. The
API passes it only to the orchestrator and strips it before MT5/tester spawns;
never commit it or pass it in argv. Existing local authority remains available
to verify evidence created before the override was enabled.

### Professional operator flow and process ownership

The interactive capture/React path below remains available. For a new unattended
mission, use the shared entrypoint under "General unattended mission admission and
continuation" instead; do not combine its authorization with campaign creation here:

1. Doctor's professional capture creates the immutable tester profile, creates
   the campaign, binds them, and reports the existing `campaign_id`. Use measured
   terminal/symbol/dataset values, never copied fixture data. Pass `--screening`
   to opt that campaign into the pre-Model4 checkpoint; the flag also pins the
   `funnel-v1` `execution_fidelity` policy the checkpoint requires. **Decide it
   here or not at all** — `screening_opt_in` is write-once
   (`campaigns_screening_opt_in_immutable`), so a campaign captured without the
   flag can never be opted in, and recovery is a new campaign. OOS promotion is also
   selected write-once at campaign creation: `professional` is the current canonical
   profile, while explicit `none` records the legacy net-positive bar (distinct from a
   legacy campaign with no row). A drive with a mismatched profile is refused; recovery
   is a new campaign.
2. React opens that existing campaign, previews its write-once pin and binding,
   and the operator selects **Work on this campaign**. Do not create it again.
3. The session binds that campaign with its own `bind_campaign` tool: an
   open research session switches campaign in place and needs no restart.
   Compatible terminal/TUI LLMs can still submit typed requests and
   author/verify/mint through direct MCP tools. Those tools remain unsequenced;
   normal unattended sequencing lives in the shared client, not in the server
   or improvised LLM choreography. `AUTOMATIC` respects frozen authority and
   native gates; `STAGED` preserves checkpoint pauses. React monitors persisted
   request projections but cannot create or advance them. Direct MCP clients
   follow the same intent-confirmation expectation as every other path: the
   server does not sequence those calls and does not enforce the confirmation
   (`docs/AUTHOR_INTENT_CONFIRMATION.md`).
4. React reads candidate readiness and process inventory, then creates a
   durable drive only after the required OOS confirmation. It never kills MT5.
5. The standard driver composes staged optimization, authenticated tester
   receipts, causal authority and validation, true walk-forward, final OOS, and
   approval evidence against one profile-bound candidate identity. Missing or
   substituted evidence fails closed; fixtures are not production evidence.
6. An actually approved package can be exported by a closed `rtb.approved` job;
   the UI returns the confined path but never installs or operates it.
7. The human copies to demo and uses `POST /audits/run` for read-only audits.

`rtb.api` never imports `rtb.tester` and launches only the closed orchestrator
and approved composition roots. Owner Python exceptions and reconciliation's
observation that a named owner is absent are recorded best-effort beside the
database in `<db>.operator-job-diagnostics/`: bounded per-job JSON with only
structural schema/timestamp/job/event, exception module/type, and traceback
filename/function/line fields. It never serializes exception messages, argv,
environment, output, source, locals, or tokens; this allowlist construction
keeps professional-evidence and arbitrary environment secrets out. An absent
event is observation, not cause: forced/native termination cannot run owner
cleanup and leaves only absence evidence. Reconciliation is request-driven:
startup reconciles once and detail GET reconciles; list polling and MCP progress
are SELECT-only, with no background loop or periodic owner probes.

On Windows, each payload is created suspended,
given only explicit stdout/stderr handles, and assigned to a named machine-wide
kill-on-close Job Object whose IO completion port was associated while empty;
only then is it resumed. The owner retains verified observation handles for
every `NEW_PROCESS` member. Job accounting `ActiveProcesses == 0` is the
authoritative empty-tree condition; `ACTIVE_PROCESS_ZERO` is drained telemetry
whose absence is recorded. It combines every observed exit code with
`TotalProcesses` accounting. With complete coverage, an owner-specific exit
token on any member proves termination affected the tree and no token proves a
natural race. When termination was invoked, missing
handles/events, PID reuse, or an accounting mismatch make its effect
indeterminate and fail closed to `lost`. Without a termination invocation,
natural completion remains natural even if observation telemetry has a gap. A
successful `TerminateJobObject` call or the root exit code alone proves
nothing. No PID is ever used as a signalling authority.

Migration 032 tolerates overlapping active rows inherited from v31 but rejects
new terminal/campaign/candidate overlaps transactionally. Explicit offline
recovery (`python -m rtb.api --db <path> --recover-operator-jobs`) requires a
verified reboot boundary, refuses live/ambiguous evidence, binds preparation to
`user_version` plus the canonical schema hash inside `BEGIN EXCLUSIVE`, and
never signals a discovered PID. Direct CLI execution claims without an
operator-job environment remain permitted, but have no live owner binding and
recover only through this reboot-bound offline authority. Migration 061 records an
immutable attribution epoch for every claim: direct CLI claims are reboot-offline-only,
operator-job claims require their exact binding and named Windows Job authority, and
only a claim with no epoch or binding is strict legacy; timestamps never classify it. Recovery revalidates link count after mutex and
inventory boundaries, immediately before connect, and again inside
`BEGIN EXCLUSIVE` before DDL. Physical inode identity safely unifies the mutex,
but SQLite derives WAL/SHM sidecars from the opened path, so a filesystem race
can still create an alias between checks; hard-link aliases are not safe DB
entry points and any observed alias makes recovery roll back.

**Migrations 021-024 — closing the `INSERT OR REPLACE` bypass, then
`deals`, then `baselines`.** A write-once table protected only by `*_no_update` /
`*_no_delete` triggers was still overwritable: `REPLACE` is DELETE +
INSERT, and with `recursive_triggers` OFF — SQLite's DEFAULT, hence
every connection this codebase did not open — the internal
conflict-resolution DELETE fires no `BEFORE DELETE` trigger. A
`BEFORE INSERT ... WHEN EXISTS` guard fires while the old row is still
present and is therefore independent of the PRAGMA.

- **021** (`storage-write-once-replace-guard`) adds that guard to
  `schema_migrations`, `backtests`, `strategies` and `transition_log`.
- **022** (`storage-rowid-reinsert-guards`) closes the other conflict
  target. `REPLACE` overwrites on ANY uniqueness conflict, so a guard
  keyed only on a domain key admits a rowid-collision REPLACE; 022 adds
  eight `*_no_reinsert_rowid` triggers. Note the rowid alias is not
  always named `id` (`schema_migrations`' is `version`).
- **023** (`storage-deals-append-only`) makes `deals` append-only.
  Motivation, stated precisely because an earlier draft got it wrong:
  `audit_results.deals_sha256` does **not** hash this table — it hashes
  the live MT5 audit window. Stored deals matter because they are
  RECOMPUTED into decision evidence on both systems, every time
  (`compare_run_to_active_baseline` for System B; `montecarlo_gate` and
  `orchestrator.driver` → `extract_pnl_series` for System A), so one
  altered row silently moves a reference future verdicts are measured
  against.

- **024** (`storage-baselines-column-scoped-guard`) settles the other
  half, and the way it got there is the transferable part. 023 excluded
  `baselines` on a SHAPE mismatch — the risk was real (the active row
  decides which backtest an audit recomputes from, and
  `compute_audit_hash()` takes `active_baseline_identity` from
  `Baseline.backtest_id`, a value that is in no persisted
  `audit_results` column), but a blanket append-only rule would have
  refused `BaselineRepository.approve()`'s legitimate
  `UPDATE baselines SET approved = 0`. What discharged it was MEASURING
  the sanctioned surface rather than assuming it unbounded: across
  production and tests there is exactly one sanctioned `UPDATE baselines`
  and zero sanctioned deletes, and promotion is always a fresh INSERT —
  so the whole legitimate surface is one transition, `approved` 1 -> 0
  with every other column unchanged. 024 permits exactly that
  (`baselines_update_only_demotes`), refuses every DELETE, and covers
  BOTH re-insert conflict targets (the rowid alias `id` and the PARTIAL
  unique index on `(strategy_id) WHERE approved = 1`, whose arm must test
  both sides' `approved` because an INACTIVE append under an
  already-active lineage is legitimate). No table now carries a standing
  exclusion from this scope.

Two `baselines` details worth carrying because each cost a round: a NULL
CAN reach `baselines_update_only_demotes`' `WHEN` clause and the clause
does NOT catch it (`NOT NULL` constrains what may be STORED, not what
`NEW.*` holds in a BEFORE trigger) — such a write is still refused, but
by the column constraint, and
`test_a_null_is_refused_by_the_column_not_the_trigger` pins which one
speaks. And `NEW.id > 0` in the re-insert guard is load-bearing: see the
next paragraph.

**Migrations 025-026 — attributing a candidate's in-sample run, and
recording where the account started.** Both are additive `CREATE TABLE` +
`CREATE TRIGGER` on names no earlier migration uses, which is the shape
`_canonical_schema_sha256_after()` accepts; both carry the full
three-part write-once rule 021/022 established, rowid arm included.

- **025** (`candidate-backtest-provenance`) adds `candidate_backtests`.
  `oos_results.backtest_id` records WHICH backtest a campaign's one
  out-of-sample look was, because that backtest is evidence. The
  in-sample run is evidence in the same sense and NOTHING recorded it:
  `backtests` carries no candidate and no stage, so a candidate's own
  in-sample run was UNATTRIBUTABLE. Found by trying to build the
  approved-for-demo summary page, whose curve is meant to span both
  halves; the OOS half was reachable and the in-sample half was not.

- **026** (`storage-persist-opening-balance`) adds `backtest_openings`.
  `parse_report()` reads the tester's leading `type='balance'` deposit
  row into `opening_balance` AND `opening_balance_at`, and says why it
  keeps both: "the level is derivable from the first deal but the TIME
  is not". `ingest_report()` persisted neither, so a balance series read
  back out of `deals` started one deal late and every consumer had to
  derive the level and could not derive the time at all. Measured on the
  captured report: the approval page reported **0.027** days of
  stagnation where the backtest page reported **1.030** — a factor of
  38, over a 1444-minute gap between deposit and first trade.

  A NEW TABLE rather than two columns on `backtests`: the durable reason
  is an explicit backfill path for existing rows in that write-once table;
  the pair is meaningless split, so a row that exists or does not enforces
  "both or neither" structurally. At migration 026 design time,
  `_canonical_schema_sha256_after()` also refused `ALTER TABLE ... ADD
  COLUMN` as `extra_ddl`, because its then-current merge model would have
  duplicated the rewritten `sqlite_master.sql` row and persisted a wrong
  hash. Migration 028 later replaced that model with isolated live-copy
  execution, so this DDL limitation is historical rather than a lasting
  reason for the separate table.

  **INGESTION NOW REQUIRES SCHEMA >= 26**, deliberately. `db.connect()`
  always migrates to `latest_version()`, so a lower schema is not a state
  production can be in; what production DOES have is rows ingested before
  026, which fall back to deriving the level arithmetically and stamping
  it at the first deal.

  **THOSE ROWS ARE BACKFILLABLE, and a first draft of this paragraph said
  they were not.** The reasoning was that `backtests` is write-once and
  re-ingesting a report is an idempotent no-op -- both true, and the
  conclusion does not follow: `backtest_openings` is a DIFFERENT table
  with no row yet, so writing one is an ordinary insert. What was
  actually needed is the DATA, and it survives — every tester run leaves
  its `report.htm` under `backend/var/tester_jobs/<job>/`.
  `rtb.storage.opening_backfill.backfill_openings(conn, reports_root)`
  is (the parameter is `reports_root`; a keyword call spelled
  `jobs_root=` raises `TypeError`)
  the explicit entry point (never called from `db.connect()`, mirroring
  `rtb.storage.attestation` and `rtb.storage.rowid_audit`), with
  `dry_run=True` to look first — the table is write-once and there is no
  undo.

  THE MATCH NAMES THE ROW AND NOT THE FILE, and a first draft of this
  paragraph claimed otherwise. `run_hash()` covers the binding, the
  metrics and the full ordered deal list, and `backtests.run_hash` is
  UNIQUE, so a hash names at most one row; it never pairs by symbol,
  timeframe or proximity, and an unmatched report is reported and
  skipped. But the OPENING PAIR IS OUTSIDE THAT HASH —
  `parse_report()` keeps the leading `type='balance'` row out of
  `deals` — and `run_hash`'s own docstring says two runs identical on
  binding, metrics and deals are one identity "even if some other
  un-captured input (e.g. the tester's date-range window) differed". The
  deposit stamp IS that window's start.

  Not hypothetical: on the operator's tree THREE OF SIX backtests matched
  TWO files each. They agreed, which is luck. So a disagreement REFUSES —
  every matching file is collected, the pair is written only when they
  are unanimous, and an ambiguous row keeps the arithmetic derivation it
  already had. Read `ambiguous`, `unreadable_directories` and
  `unparsable` before trusting a pass: `clean` is False if any is
  non-empty, and false for a `dry_run` that would have written.

  The residual it CANNOT close: if the only file matching a row is not
  the one that produced it, nothing here can tell. That is the hash's
  scope, not a gap in the matching.

  Run on the operator's database: 694 reports scanned, all six matched,
  zero unparsable, zero ambiguous — and two of the six gained a
  materially different stagnation figure, 513.00 → 532.00 days and
  1.75 → **209.91**, because the derivation was seeding weeks after the
  deposit.

**`NEW.<rowid alias>` is `-1`, not NULL — and an unbounded guard can turn
that into an outage** (change `storage-nonpositive-rowid-detection`, module
`rtb.storage.rowid_audit`). The vulnerable `*_no_reinsert_*` arms from
migrations 011, 012, 021, 022, and 023 used `WHERE <alias> = NEW.<alias>`.
That evaluates `<alias> = -1` on sanctioned inserts because production
writers omit the rowid and SQLite 3.50.4 gives a BEFORE-INSERT trigger the
placeholder `-1` (measured by a probe, not asserted). Normally nothing
matches; SQLite nevertheless permits negative rowids, so one planted row
at `-1` could make the affected guard refuse every later legitimate insert.

Migration 028 repairs every vulnerable guard derived from the live schema
by adding `NEW.<alias> > 0`, then attests the resulting schema. A healthy
latest schema therefore classifies those guards as immune. Keep
`audit_non_positive_rowids(conn)` as an explicit audit (never call it from
`db.connect()`, mirroring `rtb.storage.attestation`) for pre-028 databases
and tampered schemas: it derives the affected set from the LIVE schema and
reports `clean` / `incomplete` / the offending rows. If an older or altered
database suddenly refuses every insert with "a row with this identity
already exists", this remains the first thing to check — it reads like
corruption and is not.

Two facts worth carrying, both measured rather than inferred: an FK
`ON DELETE CASCADE` **does** fire the child's `BEFORE DELETE` trigger
with `recursive_triggers` OFF (SQLite 3.50.4) — the opposite of
`REPLACE`'s implicit delete above, so reasoning by analogy between the
two gives the wrong answer; and from 019 onward the ledger hashes each
migration's raw text, so **editing any `_MIGRATION_0NN` constant breaks
attestation on every existing database**. Corrections live in
`schema.py`'s module docstring, never in the migration text.

**Escalated, now DECIDED (2026-07-27).** Judgment Day (two blind judges,
the applying model excluded from the panel) ran on both changes. R2-C7
came back APPROVED after two bounded fix rounds. R2-S2 came back
**ESCALATED** on two points, both of which are now resolved by change
`rtb-flow-indicator-domain-declaration` (its own Judgment Day: no
CRITICAL, two bounded fix rounds, both re-judgments CLEAN):

1. **`_INDICATOR_SCALE_CEILING` — RETIRED.** The flat `1.0` never
   consulted the reading, so an HONEST `indicator` declaration on any
   family outside 0-100 (a normalised 0-1 stochastic, a correlation in
   [-1,1]) bought a window wider than the reading's entire range. The
   judges split CRITICAL/WARNING, which is why it escalated. **Decided:
   the defect is an under-specified NAME on an over-specified CONSTANT** —
   "it is an indicator" says nothing about which bounded family. So the
   declared thing is now the DOMAIN, and the ceiling is DERIVED from it:
   `percent_0_100` [0,100] → 1.0, `unit_interval` [0,1] → 0.01,
   `correlation` [-1,1] → 0.02, each 1% of the domain's width, further
   clamped so the acceptance window stays INSIDE the domain. Domains are
   codebase-owned: an author picks a member, never a range, so the
   ceiling can never be widened by declaration. Magnitude is still never
   used to GUESS a scale — it enters only as the distance to a boundary
   the author explicitly declared. `indicator` is now LEGACY: still
   constructible forever (R2-B read-back safety), refused at
   REGISTRATION, and fail-closed at evaluation to the strict price-grade
   ceiling — never looser than the retired `1.0` (strictly stricter below
   `|expected| = 500`, exactly equal at and above, where the outer
   `_CONDITION_MAXIMUM_TOLERANCE` clamp meets it).
2. **`REFUTED -> VERIFIED` — INTENDED, and now pinned.** Decided: not a
   defect. A tolerance defines the SCOPE of an acceptance example's
   claim, so a bar outside the window is evidence for NEITHER side, and a
   bar dropped by a stricter clamp must leave BOTH roles. Using the
   retired wide window to refute while using the corrected narrow one to
   verify would make `tau` mean two different things depending on which
   way it cuts — the same incoherence R2-S2 exposed. The old `REFUTED`
   was a FALSE refutation. Safety is unaffected: `* -> REFUTED` remains
   impossible, and no verdict is persisted (`verification.py:787,917`
   each re-run a fresh diagnostic backtest, so the verdict is a pure
   function of design + observed records, never of ceiling history).
   `TestNoNewRefutedMonotonicity` now states the full reachability table
   and pins the two-bar counterexample it previously left UNPINNED.

**Both remainders CLOSED (2026-07-27)** by change
`rtb-flow-earned-ceiling-and-evidence-floor` (its own Judgment Day: no
CRITICAL, two bounded fix rounds).

1. **The misdeclaration residual — closed within the domain overlap.**
   The bounded-domain width term is now the narrowest codebase-owned
   domain the READING is consistent with, not the declared one. The
   domains are NESTED (`[0,1]` sits inside both `[0,100]` and `[-1,1]`),
   so a reading of 0.72 is consistent with three members at once and the
   declaration does not discriminate — a declaration therefore earns no
   more precision budget than the narrowest domain its own reading is
   compatible with. This is NOT the refuted magnitude heuristic:
   magnitude never chooses a family and never widens anything;
   `earned <= declared` is STRUCTURAL, since the declared domain always
   contains the reading. Measured: `0.99` misdeclared as `percent_0_100`
   went from buying `0.99` to buying `0.01`, identical to the honest
   `unit_interval` declaration. Honest readings outside the overlap are
   untouched (`70.0 -> 1.0`, `-0.5 -> 0.02`).
2. **Evidence quantity — closed.** `freeze_and_mint` now requires at
   least one VERIFIED example resting on **two or more DISTINCT bars**
   (`MINIMUM_VERIFIED_MATCHING_BARS`, `rtb.flow.semantics`). Two is the
   smallest count that requires the behaviour to REPEAT; the claim is
   exactly that and no more — it rules out minting on a single
   coincidental bar, it is NOT a claim of statistical power. Counting is
   by distinct `bar_time`, never by matched record: a `tick` design
   legitimately emits several records per bar. `rtb.flow.generation`'s
   bounded loop shares the SAME predicate so the loop gate agrees with
   the mint gate — audit finding **F8**'s own contract, which a
   mint-gate-only rule would have reopened. Lattice untouched (G2.3
   precedent).

Unbounded oscillators (CCI, MACD line) still get **no member**, and that
is the decision rather than an omission: a fabricated domain would be the
codebase making the same false declaration item 1 exists to neutralise,
and a hand-picked flat ceiling would reintroduce the retired
`_INDICATOR_SCALE_CEILING`. `price` (unbounded, away from zero) and
`zero_centered` (unbounded, crosses zero) already serve them; the enum
docs and both refusal messages now route there.

**The EXIT half of a design is now partly checkable (2026-08-03).** An
end-to-end EURUSD run surfaced a defect class the whole verification
pipeline was blind to: a position that outlives its own exit rule. Three
positions did, one across **545 bars**, and the semantic run returned
`VERIFIED` over 1557 records that contained the entire thing. Two gaps
are closed; the third is escalated, below.

- **`TRADE_RESULT_UNCHECKED`** (`staticcheck.py`). The module already
  owned the rule "a call in statement position discards its return value,
  and that is a defect" — and applied it to `CopyBuffer` alone. It now
  also covers the position-mutating wrappers `Trade_OpenLong`, `Trade_OpenShort`, `Trade_OpenLongChecked`, `Trade_OpenShortChecked`,
  `Trade_OpenLongPostFillBracket`, `Trade_TightenOwnStop`,
  `Trade_TightenOwnStopByTicket`, `Trade_CloseOwn`,
  `Trade_CloseAllOwn`, `Trade_PlaceOwnStop`, `Trade_CancelOwnStop`, and the
  settlement-capable `Trade_OwnStopStatus`,
  whose return is the caller's only IN-BAND answer about what the order
  actually did (the kernel also emits `trade_error` telemetry, and
  `Trade_CloseAllOwn`'s own return answers "am I flat?" by ownership
  recount rather than counting accepted orders — so "the only evidence"
  would be an overclaim). The
  failure mode is state desynchronisation, not a missed order:
  `Trade_CloseAllOwn(ctx); g_dir = 0;` clears the flag whether or not the
  close succeeded, and an exit rule reading that flag never fires again.
  `Trade_ResultIsSuccess` is deliberately OUT (discarding a pure
  predicate is dead code, not desynchronisation) and a test pins the
  omission. Every MQL5 fixture discarded these returns — `good.mq5`
  included — so all 17 were updated; the pre-change `good.mq5` survives
  verbatim as `bad_trade_result_unchecked.mq5`, because what is worth
  pinning is that the shape was the corpus-wide norm and passed clean.
- **`execution.max_continuous_exposure_bars`** + a continuous-exposure
  structural check (`semantics.py`), with its own traceability row.
  It bounds UNINTERRUPTED MARKET EXPOSURE, not the lifetime of one
  position, and the distinction is load-bearing: `SignalEvalRecord`
  carries the AGGREGATE `own_count` and no position identity, so
  overlapping or abutting positions merge into one run. An earlier draft
  called itself a per-position holding ceiling — a claim the telemetry
  cannot support, which falsely REFUTED designs whose every position
  honoured the bound. DECLARED, never inferred — a trend follower
  legitimately holds for months, a mean-reversion rule exiting at the
  first close above the previous high cannot, and telemetry alone cannot
  tell them apart. Undeclared leaves the check inert (R2-B read-back
  safety), and there is deliberately NO `schema_version` gate: that gate
  exists for `condition_scales` because a declared scale changes how an
  already-present field is interpreted, whereas this field interprets
  nothing that already exists. Measured in DISTINCT bars, never records
  (a `tick` design emits many per bar), and sorted by `sequence` first —
  the one structural check where input order is load-bearing.

**The EXIT side is now verifiable — change `rtb-flow-exit-verification`,
archived 2026-08-03.** This paragraph used to say the opposite and record
it as escalated; it is built and on `main`.

- **An OPTIONAL reserved `exit` key** on the SIGNAL_EVAL payload, in its
  own `_OPTIONAL_SIGNAL_EVAL_KEYS` tuple — deliberately NOT in
  `_RESERVED_SIGNAL_EVAL_KEYS`, which is the REQUIRED set and raises on
  absence. The separation buys two things: every Expert emitted before
  the change still parses, and an emitted `exit=1` is EXTRACTED rather
  than falling through to the unknown-key path, where it would have
  become a `conditions` float named `exit` and corrupted condition
  matching in silence instead of failing.
- **`AcceptanceExample.expected_exit`**, additive, plus
  `ExampleVerdict.EXIT_UNOBSERVED` and the FAIL-severity
  `EXIT_EXPECTATION_UNREFERENCED` static check. Fail-closed: a matching
  bar whose `exit` is present and contradicts REFUTES; a matching bar
  whose `exit` is ABSENT is evidence for neither side and can never
  verify. The evidence floor narrows to exit-bearing bars INSIDE the one
  predicate the mint gate and the generation loop share — a
  mint-gate-only rule would reopen audit finding F8.
- **Declared, never inferred**, and that is the whole design. Nothing
  pins whether `own_count` is the value before or after a bar's close
  executes (`Signal_Log` is a generic string emitter, so the emission
  point is each Expert's own choice), so reading a close out of
  `own_count` transitions is unsound. The trust model did not move:
  `own_count`, `lot` and `signal` were already EA-self-reported, so a
  self-reported `exit` is not a new assumption.
- Only HALF the old non-goal was superseded. `SignalDecision` stays
  `none|long|short` — the exit is a separate key, not a fourth decision
  value — and that surviving half is now `docs/NON-GOALS.md` entry 7,
  carrying the reversal condition it never had.

**`exit` is scoped to the RECORD, not to the bar, and this HAS bitten.**
It states what had happened when the Expert wrote the line, so `exit=0`
means "no release had occurred YET at that moment", never "no release
occurred on this bar". For any design whose actions span the bar — one
that retries an order the broker refused, say — the two differ.
Measured: an EURUSD D1 design whose close was refused at the session
boundary and landed on a retry inside the same bar emitted `exit=0` on
12 of 26 matching bars and was correctly REFUTED. The remedy is NOT to
loosen the example until it passes, which turns the gate into theatre.
It is to narrow the claim with an ORDINARY condition key the Expert
emits itself (`conditions` is free-form — no reserved vocabulary needed).
Measured again: narrowing on an `exit_blocked` key took the same example
from 26 matching bars to exactly the 14 that complied, and it verified.

**Residual that REMAINS, disclosed (not a defect, do not "fix" by
inference).** "Misdeclaration buys nothing" holds only WITHIN the domain
overlap. A reading STATED as `1.01` and declared `percent_0_100` still
earns the full `1.0`, because no narrower domain contains `1.01`. The
stated reading is itself a declaration and nothing checks it against
reality; closing that needs the magnitude inference obs #3352 refuted.

**Follow-up, not started.** Requiring EVERY VERIFIED example to be
non-singleton (today only ONE must clear the floor). Deferred
deliberately — the per-example distinct-bar counts now ship in both
`verify_semantic`'s and `freeze_and_mint`'s payloads, so tightening later
is a data-informed decision rather than a guess.

**Closed (2026-07-27; superseded by migration 028).**
`_canonical_schema_sha256_after()` originally merged predicted schema rows.
That model would have recorded a wrong `schema_sha256` into an immutable row
for `ALTER TABLE ... ADD COLUMN` (precomputed `c083bc1b…` vs live
`38cf98e9…`; the merged row set carried `strategy_designs` twice). Its first
fix failed closed with `UnsupportedMigrationShapeError` when DDL superseded
an object from the replayed prefix or created one already present live.

Migration 028 replaced merged-row prediction with isolated execution on a
copy of the live database. The helper now supports additive and superseding
DDL and hashes SQLite's actual resulting schema, including rewritten or
removed rows. Invalid or otherwise unreplayable DDL still fails closed; it
is not converted into a predicted schema result.

## The gated E2E backlog is closed

`pytest -m "mt5live or real_terminal"` now selects **10 tests** (measured
2026-08-26; the count moves when a gated test is added, so re-collect rather
than quoting this). The original
eight all RUN against real terminals: five green in the 2026-07-27 sweep (including
System B's `audit_readonly` read path), and the last three on 2026-07-29
— RTB-Flow's generation and verification E2E plus the optimization axis
probe. The ninth is the P3 full autonomous absent-design path, also executed
against a real research terminal with an honest APPROVED or REJECTED business
verdict as its acceptance condition. The tenth is
`test_production_path_integration.py::test_profile_bound_mcp_candidate_proves_
owned_research_infrastructure`, which drives the profile-bound MCP candidate
against owned research infrastructure. Full narrative is in `docs/ROADMAP.md`,
which covers the first nine only.
They
stay excluded by default via
`addopts`; run them with the opt-in environment variables each test
declares:

```
RTB_E2E_MQ5_PATH=C:/MT5/Research-01/MQL5/Experts/RtbSmokeTest.mq5
RTB_E2E_TERMINAL_ID=research_01
RTB_E2E_INPUT_NAME=InpLots  RTB_E2E_INPUT_VALUE_A=0.10  RTB_E2E_INPUT_VALUE_B=0.50
RTB_FLOW_E2E_OPT_IN=1
RTB_LIVE_E2E_MQ5_PATH=C:/MT5/Research-01/MQL5/Experts/RtbSmokeTest.mq5
RTB_FRONT_LIVE_MQ5_PATH=C:/MT5/Research-01/MQL5/Experts/RtbSmokeTest.mq5
RTB_LIVE_OPTIMIZATION_EX5_PATH=C:/MT5/Research-01/MQL5/Experts/optimization_axis_probe.ex5
RTB_FULL_PROGRAM_E2E_OPT_IN=1
```

Two facts that cost real time to establish, recorded so they are not
re-derived:

- The optimization live test's blocker was NOT that `RtbSmokeTest` is
  unprofitable — that test injects its own sign-agnostic objective. It
  needs an `.ex5` exposing an input literally named `period` whose value
  genuinely CHANGES the metrics, because the test asserts distinct grid
  points produce distinct measurements. The SOURCE is versioned here —
  `backend/tests/fixtures/mql5/optimization_axis_probe.mq5`, deliberately
  in-repo so it cannot be lost or silently edited the way
  `RtbSmokeTest.mq5` can. What the env var points at is the COMPILED
  `.ex5`, which necessarily lives in the terminal tree, compiled from that
  fixture and named after it (`optimization_axis_probe.ex5`) — that is the
  artifact already staged there, and the recipe above points at it. If you
  compile the fixture under a different name, point the variable at that
  name instead; do NOT author a second probe. One already exists, and a
  duplicate is how the next reader ends up unsure which one the test
  actually exercises.
- **The one remaining program-level gap is opposing-position (hedging)
  classification in `rtb.analytics.pairing`,** and it is NOT a gated
  test. The demo account IS hedging (`margin_mode = 2`, confirmed live)
  but has ZERO trades — its entire ten-year history is a single
  opening-balance credit — so the pairing logic still has no real hedged
  data. Coverage there is fake-only. Closing it needs a HUMAN to open
  simultaneously-opposing positions, because this codebase structurally
  has no trade capability and never will.

  Do not read `rtb.reporting`'s `concurrent_same_side_closes` as closing
  this. That counts the moments where FIFO attribution COULD be wrong and
  says so in the report; this entry is about whether the pairing logic
  itself has ever been measured against real hedged data. Detecting an
  ambiguity is not the same as validating the code that resolves it.

## Operator protocol — driving a strategy end to end

This section governs HOW a session drives work for the operator, not what
the code does. It is binding on any Claude Code session in this
repository.

### An operations session must not edit the program

A session DRIVING a campaign and a session CHANGING the code are different
jobs, and the first one editing source while a pipeline runs is how a
"fix" lands with no review and no test. Open Pi normally in this project: its trusted
project-local extension starts in research mode. Research uses native MCP/custom tools;
built-in shell routes remain blocked, so do not describe it as an unrestricted shell
session. The extension permits built-in writes only to the exact active binding and
top-level campaign strategy declarations; `backend/var`, shared configuration, and
program surfaces remain protected from built-in writes. Native MCP/backend tools handle
generation workspaces and operational artifacts under their independent confinement.
Its snapshot detects external drift but does not restore it. This is cooperative
prevention, not OS containment: a trusted extension or process started outside Pi keeps
host authority. The Python launchers are troubleshooting paths, not the ordinary start.

### Naming anything: date first

**Every public identifier a human chooses** — `campaign_id`, `design_id`
and `candidate_id` — is `YYYYMMDD-<symbol>-<period>-<idea>-<nnn>`, e.g.
`20260804-eurusd-d1-rsi2-connors-001`. The date is the CREATION day, not
a window bound, and it goes first so that every alphabetical listing is
also a chronological one: `ls backend/var/reports`,
`ls backend/var/generation`, a `GET /reports` response, a `SELECT`
ordered by any of the three. The rest of the id keeps the shape it
already had.

`design_id` matters most for the folder question, because it NAMES the
generation workspace directory. Before this, `backend/var/generation/`
listed `meanrev-z-h1-001` (1 Aug) above `rtb-sma-cross-h1-001` (28 Jul).

**ENFORCED, at the three production creation surfaces and nowhere
else.** `rtb.identifiers` owns the rule; `validate_identifier(value,
kind=...)` applies it at:

| Identifier | Gate |
|---|---|
| `campaign_id` | `POST /campaigns` (`CampaignCreateRequest`) |
| `design_id` | the `register_strategy_design` MCP tool |
| `candidate_id` | the `freeze_and_mint` MCP tool |

`mint_identifier("eurusd-d1-rsi2-connors-001")` builds one for an
in-process caller; the React campaign form prefills today's prefix.

`CampaignRepository.create()`, `rtb.flow.authoring` and
`rtb.flow.minting` all still accept any old slug, and that asymmetry is
deliberate rather than an omission: hundreds of existing tests name
their fixtures `camp-001`/`des-001`, and a refusal that fires on inputs
already correct for their purpose is an outage, not a guard. The two MCP
tools are the production authoring path under Model A, so they stand to
`rtb.flow.*` exactly as `POST /campaigns` stands to the repository.

**Current binding contract (the earlier auto-activation behavior is retired).**
`POST /campaigns` creates the row with `activated=false` and never writes
`config/active-research.json`. Only explicit
`POST /campaigns/{campaign_id}/bind` (React: **Work on this campaign**) writes
the next-start binding. `CampaignRepository.create()` also leaves the binding
unchanged. Without that explicit bind, the next MCP server can therefore come
up bound to the OLD campaign — the START succeeds, cleanly — and
it is `register_strategy_design` and every design-keyed TOOL that then
refuses the new campaign with `CampaignBindingError`.

That refusal is correct and says exactly what happened; what it cannot
say is that the campaign was created by a path which never activates.

Keep the two binding scopes apart. THE BINDING FILE decides which campaign
the next server start uses; React/HTTP publishes only that file. An OPEN
research MCP SESSION switches immediately through its own `bind_campaign`
tool, which derives and persists the complete binding before publishing the
in-memory authority. A failed `bind_campaign` retains the prior campaign.
Confirm the binding after either path; restarting is only the fallback for
applying the persisted next-start binding.

If you create a campaign in process, bind it explicitly and do NOT
hand-write the JSON:

```bash
./.venv/Scripts/python.exe scripts/dev.py --bind-campaign <public-campaign-id>
```

Only the id. `--symbol`/`--period` do not exist on that script and an
invocation naming them exits 2 without writing, which leaves the stale
binding intact — see entry 2 above.

That shares the binding rule rather than copying it, validates the
campaign against the database read-only, and derives the evidence window
from the campaign's own TRAINING period with `to_date` CLAMPED to
`min(train_end, oos_start - 1 day)` -- see entry 2 above for why the
clamp rather than a copy. That writes the binding a NEW server start
will read. A session already open needs no restart: `bind_campaign`
switches it in place through the same derivation.

This script stays the route for an operator who is not inside a research
session -- before the first one opens, or from a plain shell.

Two orderings inside those handlers are load-bearing and pinned. A
MISSING argument still outranks the shape check, so a call that is both
incomplete and badly named reports the more basic problem. And the shape
check precedes the campaign-binding check, because a malformed id
refused as "no such design in this campaign" is a true statement that
sends the reader hunting the wrong problem. `freeze_and_mint`'s
placement also means a refused name spends no diagnostic backtest —
counted by a test, not assumed.

`freeze_and_mint` validates only `candidate_id`, never `design_id`: that
one names a row that already exists, so re-checking it on a read path
would refuse every design registered before the gate landed.

The module is a LEAF at `rtb/identifiers.py`, and that is measured
rather than aesthetic — `rtb/campaign/__init__.py` eagerly re-exports
the gates, which reach `rtb.tester`, so importing a campaign-scoped
version from `rtb.api.models` broke the layering invariant in a real
subprocess. Same failure and same remedy as `rtb.serialization` and
`rtb.reports_root`.

ASCII is part of the rule, not a style note. It used to be load-bearing
against a DEAD LINK — `slug` was Unicode-aware while the serve route was
ASCII-only — and that half is now closed (below). What survives is that
the sanitiser REWRITES: `señal` becomes `se-al`, so two ids differing
only in accents would land in one directory. Refusing at creation keeps
the identifier and its directory the same string. The rule also excludes
`_`, which `_DESIGN_ID_PATTERN` permits, so one separator appears in
these ids: `a_b` and `a-b` land on opposite sides of every digit in
ASCII, and a mixture sorts as neither.

**What is NOT gated, deliberately.** `_DESIGN_ID_PATTERN` stays exactly
as it is — it is a path-containment check applied downstream and at read
time, and the date rule is a strict subset layered on top, never a
replacement. And nothing already on disk is renamed: `campaign_id` and
`design_id` are write-once, the generation directory is named after the
design id, so the ten existing folders keep their names. The new order
starts from the next thing created.

Two things to know, and the first is a limit on what the convention buys:

- **MOST REPORT DIRECTORIES ARE NOT NAMED AFTER THE CAMPAIGN.**
  `RunIdentity.slug` falls back candidate → design → campaign → symbol,
  and the orchestrator's `_report_identity()` supplies `candidate_id`,
  so every System-A report — smoke, in-sample, out-of-sample,
  walk-forward, sensitivity — lands in a directory named after the
  CANDIDATE. Only the MCP authoring adapters, which run before any
  candidate exists, produce a campaign-named one. Both shapes are
  visible in a real tree: `rsi2-connors-d1-c001` beside
  `eurusd-d1-rsi2-connors-001`. So the date prefix orders CAMPAIGNS, not
  the report tree; ordering the tree is the index page's job, and it
  sorts candidate groups by their most recent run.

- **KEEP THE ID ASCII.** The dead link this used to warn about is
  CLOSED (2026-08-05), and the paragraph is kept because the reason to
  keep ids ASCII changed rather than disappeared.

  What it was: `RunIdentity.slug` sanitised with `character.isalnum()`,
  which is UNICODE-AWARE, so it rewrote punctuation to `-` and passed
  `ñ`, `é` and every other Unicode letter through untouched, while the
  serve route gated on an ASCII class. So
  `20260804-eurusd-d1-señal-001` produced a directory `GET /reports`
  listed happily and `GET /reports/<slug>/<name>` then refused.

  What closed it: ONE rule, `rtb.reports_root.is_servable_segment` — the
  leaf `rtb.api` and `rtb.reporting` already share for the root path and
  the filename contract. `slug` sanitises against it, the route defers
  to it, and `ReportWriter._target` uses it for the report FILENAME's
  stage segment too. That last one is not padding: the filename half
  kept its own Unicode-aware copy after the directory half was unified,
  so `--stage señal` still minted a listed-then-404 file. `get_report`
  gates BOTH segments; `_listable` filters on the `.html` suffix alone.
  Nothing on disk was renamed — every existing id is ASCII and comes
  back byte-identical.

  WHY THE REFUSAL AT CREATION STAYS: the sanitiser REWRITES rather than
  refuses, so `señal` becomes `se-al`. Servable, and no longer the id
  the operator chose — and two ids differing only in accents would
  collide in one directory. Three earlier drafts of this paragraph got
  the case wrong in three different ways; it is written out in full so a
  fourth does not have to rediscover it.

- it is UNAMENDABLE once created. The row is write-once and there is no
  rename path anywhere in `rtb.storage`, so a campaign named the old way
  keeps that name for its whole life. Recovery is a new campaign, and
  for a name alone that is not worth it.

### Before authoring: ask the memory, and never silently repeat what was MEASURED

**Call `check_prior_attempts` BEFORE writing a design, and act on a
MEASURED answer** — `measured_count` non-zero, not merely a non-empty
match; the exact predicate is spelled out below and the taxative stop
list must name the same one, because a previous round changed the rule
in one place and left the other two saying something different. This is
the first act of work on an idea, ahead of `register_strategy_design`
and well ahead of any MQL5.

**Intent confirmation follows this check and precedes any MQL5 preparation.**
The prior-attempt memory stays the first act and is neither replaced nor
duplicated by it. A confirmed interpretation is required before source is
written for it and before a runner is launched for it — see
`docs/AUTHOR_INTENT_CONFIRMATION.md`.

The machinery has existed since migration 017 and was, in practice,
never used: `prior_attempts` arrived as a field in a payload that a
session could skim past, and nothing in this protocol obliged anyone to
look. That is the whole gap this rule closes — the data was there, the
discipline was not.

`register_strategy_design` returns the same two keys, computed BEFORE
its own row is drafted (self-exclusion by ordering), so a design never
counts itself. Calling the standalone tool first is still worth it: it
takes a rough design, needs no policy-clean shape, and costs nothing.

**When a prior attempt actually SPENT MEASUREMENT — `measured_count`
non-zero — report it. In `acompañado` mode, ask before continuing. In
`desatendido` mode, continue only when the operator explicitly authorized
this structurally matching rerun at campaign creation; otherwise stop because
the required decision was not declared.**

Read that field, not the others, and the reason is that both of the
obvious predicates are wrong in opposite directions.
`prior_trial_count` counts every registered design, so it stops the
session over its own failed compile from ten minutes earlier — work the
section below tells you to reuse freely. `rejected_count` +
`approved_count` count TERMINAL states only, so they miss an attempt
parked at `OUT_OF_SAMPLE_PASSED` or `MONTE_CARLO_PASSED` — which has
already spent its campaign's write-once holdout look and a full
optimization grid, and is the single most expensive thing this memory
can report. A draft of this rule used that pair and claimed "nothing was
measured" about exactly that population.

`measured_count` is the honest predicate: attempts that reached
`BACKTESTED` or beyond, by state or by the stage their rejection came
from. A design that never got past static checks is not in it.

**Then report it before proceeding.** Name the date, the prior `design_id`,
what the structure shares with the one at hand, how it ended, and the
windows already swept. In `acompañado` mode, stop for the operator's answer;
in `desatendido` mode, apply only the explicit creation-time decision described
above. Shape:

> El 2026-07-28 registramos `20260728-eurusd-h1-macd-rsi-001`, con la
> misma huella estructural que ésta (EURUSD H1, `evaluate_on=bar_close`,
> sizing `fixed_cash_risk`, mismos nombres y tipos de parámetros; la
> huella NO mira valores ni dirección). In-sample 2024-01-01 → 2025-01-01.
> Terminó en `CANDIDATE_REJECTED`, rechazada en el gate de Monte Carlo, y
> llegó a optimizar sobre los ejes fast_period y slow_period. ¿Seguimos
> igual?

**This IS a distinct operator decision, and it is listed as one** rather
than folded into an existing bullet. An earlier draft of this section
claimed it was an instance of "changing the operator's own declared
logic", which it is not — continuing with the operator's own idea is the
opposite of changing it. It is the fourth stop in `acompañado` mode, and
in `desatendido` mode it must be decided at creation. It earns its place
for the same reason the other three do: re-spending a campaign's budget
on a family the factory already rejected is a decision about what the
campaign is for.

**Two things the alert must say, because the fingerprint is coarse on
purpose.** It ignores parameter VALUES and it ignores trade DIRECTION
(`rtb.flow.fingerprint` documents the latter as an accepted collision),
so a genuinely new idea can match. Say "misma huella estructural", never
"misma estrategia", and give the operator the prior design_id and
in-sample window so they can overrule you in one line. A false match
costs one question; treating it as authoritative costs a real idea.

**What the memory will never tell you, and must never be asked to.**
`rtb.storage.attempt_memory` reads five tables and none of them holds a
measurement — `oos_results` above all, since the fingerprint lookup
spans campaigns and one campaign's single holdout look reaching an
authoring session would contaminate the next design. A test scans that
module's executable source for every result-bearing table name.

**And one COLUMN of a sanctioned table is off limits too:
`candidates.params_json`.** It looks like the design's mint-time
parameters, and a first draft of this feature read it to report each
axis's absolute window. `rtb.campaign.optimization_gate` overwrites that
column with the optimizer's SELECTED cell on `BACKTESTED → OPTIMIZED`,
so for every attempt past optimization the "centre" was the previous
search's answer. Two blind reviewers caught it; the module docstring
records it in full. Axis coverage is therefore RELATIVE only — name, step and step count,
and NOT the declared bounds, which were withdrawn later for the same
reason: a grid that RAN proves the generator's pre-flight passed, which
pins the base inside those bounds. No absolute position appears anywhere
in the payload.

The transferable lesson, since this repo keeps relearning it: a table
being safe to read does not make every column of it safe. Establish who
WRITES a column before trusting what it holds — "the repository that
creates the row writes it" was exactly the assumption that failed here.

So the memory answers **where the search has been**, never **what it
found there**. Do not close that gap by hand: reading a prior attempt's
report to find its winning parameters, and then designing near them, is
exactly the overfitting the whole structure exists to prevent. The
fingerprint deliberately ignores parameter VALUES for the same reason —
a match names the FAMILY, so "we tried this" can never degrade into
"try one step over".

**`declared_axis_names` and `swept_axis_names` are different questions.**
A campaign pins its axes before any candidate drives, so a design that
died at compile still DECLARES them. Quote the swept list at an
operator — telling them a window was "ya barrida" when the only attempt
naming it never ran a grid makes them skip work nobody did.

**`generation_failed_count` is the field to reuse freely.** A prior
attempt that died in static checks or compile tells you something about
the CODE and carries no market information at all.

`rejected_at_stage` is only PARTLY in that category, and this section
used to lump the two together. Its `compile`/`smoke` tokens are code
facts — note those are the only two, since `static` belongs to the
DIFFERENT vocabulary that types `failure_stage` and can never appear
here; `optimization` means every measured grid point was
unprofitable, and `oos`/`montecarlo`/`sensitivity`/`walkforward` are
verdicts on measurements. Those four are legitimate to REPORT to the
operator — they are why the stop exists — but they are not free
information to design against.

### The trial count is what makes a good-looking result honest

`family_memory.trial_count_for_deflation` (every parameter
CONFIGURATION the family has evaluated, plus the run being assessed) is
what an AUTHORING session reads — the MCP payload, where the design's
own row is not drafted yet.

THE REPORT PATH READS A DIFFERENT PROPERTY: `FamilyMemory.
configuration_count`, the same sum WITHOUT the `+ 1`, because by report
time that row exists and its breadth is already inside the sum. So a
printed count and the MCP one differ by one on purpose. Finding that
gap and reporting it as a bug is the mistake this paragraph exists to
prevent — an earlier version named only the first and said it fed the
report.

Both reach
`rtb.analytics.sharpe.deflated_sharpe_ratio(returns, trial_count=...)`.

A best result is a MAXIMUM over a sample, and a maximum rises with the
number of draws whether or not any edge exists. Measured on a five-trade
series: read once it reports 75.1% confidence; read as the fifth search
of the same family the selection bar is 0.596 against an observed 0.335,
and confidence falls to 29.8%. Same numbers, different claim.

Two rules on it:

- **Report both figures or neither.** `undeflated` is what a single-look
  analysis would have claimed; `deflated` is the same series charged for
  the search. The gap between them IS the multiple-testing cost, and
  printing one alone hides it.
- **Never wire it into a gate.** Gates in `rtb.campaign` are
  per-candidate and their verdicts are pure functions of that
  candidate's own measurements. The trial count is per-family and spans
  campaigns, so a gate reading it would make one campaign's verdict
  depend on another's history and give a different answer for the same
  candidate tomorrow. Freeze it as EVIDENCE at the moment of a decision
  instead — a fact about what was known when the decision was taken.

The statistic is an APPROXIMATION of the canonical Deflated Sharpe
Ratio, not the canonical statistic, and its docstring says so: the real
one estimates cross-trial dispersion from every trial's observed Sharpe,
which this project deliberately does not retain — retaining it would be
the leak the section above exists to prevent. It is per-trade, never
annualized. Say both wherever you print one.

**And its net bias is UNKNOWN, not conservative.** It over-corrects when
the current run is short and the prior ones were long, and over-corrects
on designs drafted and never measured. The largest effect used to point
the other way — one optimization pass over a whole grid counted as a
single trial — and counting configurations TRADED it for a new one
rather than closing it. `rtb.analytics.sharpe` refuses the pure-win
framing this paragraph used to adopt: `expected_maximum_sharpe()` models
INDEPENDENT draws, and neighbouring cells of one grid re-measure the
same price series under near-identical parameters, so a wide grid is
worth far fewer than its cell count in independent looks. The bar now
sits too HIGH for a wide grid where it used to sit too low.

Still on the flattering side: the run being assessed contributes 1 even
when it is itself a grid's selected point, because its own pass is not
recorded yet when the report is written. A design that swept nothing
counts as 1, so a family that never optimized reads as it always did. Treat the output as an
indicator that the search cost something, never as a calibrated p-value,
and never as a gate.

**It is now WIRED, and this paragraph said the opposite for one
commit.** `rtb.reporting.search_cost` renders a "Costo de la búsqueda"
block in the terminal after every backtest and a panel on the backtest
page; the orchestrator supplies the trial count from the attempt memory
at all three emission points. You do not compute or print any of it by
hand — the "do not hand-compute any of these" rule governs this exactly
as it governs the metric table.

**The aggregate path is wired too.** Backtest `.metrics.json` sidecars copy
the typed `SearchCostReport`, and an approval sidecar reuses the persisted
out-of-sample value when available. Optimization-grid sidecars intentionally
carry selected-point headline metrics and provenance without `search_cost`;
robustness and comparison reports do not emit metric sidecars. The generated
snapshot and `GET /reports` expose the same validated nullable search-cost
fields. The index renders Deflated Sharpe only beside its trial count,
undeflated confidence, and approximation caveat. A run reported through
`python -m rtb.reporting`, and every MCP smoke/semantic run, may still supply
no trial count; those pages and index rows state that the search context is
unknown rather than assuming one. Legacy or corrupt sidecars remain listable
with search cost unavailable.

### General unattended mission admission and continuation

**Normal shared entrypoint** (use the configured project interpreter for `python`):
`python scripts/run_unattended_mission.py --config <prepared-config.json>`,
backed by `backend/src/rtb/mcp/unattended_client.py`. Use this shared client and
the existing native driver instead of campaign-specific wrappers or asking an
LLM to invent the tool order.

**Preparation boundary:** the runner accepts both the original complete
`server`/`mission`/`output` document and a compact top-level `prepare` document.
The compact form reads explicit normalized bundle, authorization, and MQL5 source
files; selects an explicit research terminal, registry, and pipeline profile; and
normalizes them into the SAME `RunnerConfig` consumed by the shared client.
There is no second pipeline or alternate driver.

From the explicit mission `local_root`, compact preparation derives only the
isolated database, active binding, generation workspace, and evidence/stderr
paths. It derives the design and design id from the bundle, the source filename
from the typed design's strategy id (`<strategy_id>.mq5`), independently of the selected `.mq5`
input filename, whose content supplies the source; the idempotency prefix from the campaign id, and the
source kernel from `DEFAULT_KERNEL_ROOT` when no valid override is supplied.
The native write target is always `<strategy_id>.mq5`; complete authored configs
with a different `source_relpath` refuse before transport or artifact creation.
Explicit path overrides remain supported and confined. Contradictory terminal,
market, timeframe, risk, design, or identity declarations fail before stdio or
artifact creation.

The user or environment still supplies every material choice: candidate id,
terminal, registry, pipeline profile, stored `execution_profile_id`, strategy
logic/source, dates, risk and capital, permissions/capabilities, authorization
expiry, budgets, OOS consent, staging root, and polling limits. The pipeline
profile FILE and stored professional `execution_profile_id` are different
identities and neither is inferred from the other. Profile-only preparation
remains the existing Doctor CLI surface because it captures operational state;
the compact preparer never hides or performs that work. This is deterministic
configuration normalization, not a natural-language planner or budget estimator.

Registered precompiler continuation is default-off (`resume_existing_registration`),
for authored source only, under the same frozen mission authority. It requires the
exact ready request/design, a bound registered workspace with one wrong-name source,
no canonical source or EX5, and matching raw `source_sha256` plus normalized text
before writing; the canonical write is read back before compile. Public reads opt
into the raw-byte SHA with strict `include_sha256=true`; text remains universal-newline
normalized, from the same snapshot. Compact preparation preserves raw UTF-8 input;
full continuation configs must supply and recheck the digest. The old file stays.
These are bounded precompiler proofs, not zero-consumption or runtime proof: native
DRAFTED, fresh-budget, verification, replay and expiry guards remain unchanged.

Pi should translate the operator's intent into the normalized declaration files,
write one compact `prepare` config, and invoke the shared command above. Complete
legacy configs retain the same path and meaning. Native cost observation, Doctor
profile capture and the runner launch run in the parent session: they write under
`C:\MT5` and the MetaQuotes Common folder, so they cannot be delegated to a writer
subagent confined to repository edit surfaces.

**Intent confirmation sits at that boundary, before source preparation.** This
runner receives an already-written design and MQL5 source and has no confirmation
hook, so it neither checks nor enforces the human approval described in
`docs/AUTHOR_INTENT_CONFIRMATION.md`. Confirmation must therefore happen before PI
writes that source or launches this command for a new interpretation.

The shared client previews, authorizes, binds, checks prior attempts, authors,
verifies, and mints before mission-bound driving, polling, and native-evidence
submission. The driver selects stages from persisted state and gates. The table
below describes that existing contract, not a second manual orchestration recipe:

| Step | Authority and durable effect |
|---|---|
| Prepare | The existing Doctor CLI `--prepare-professional-profile <Path>` surface captures and validates only the professional profile, using its required inputs. It creates no campaign and is not full mission preparation. |
| Authorize | `preview_unattended_mission` is read-only; `authorize_unattended_mission` re-previews the exact typed bundle and is the sole campaign writer. It atomically commits one campaign, immutable request, and mission authority. |
| Bind and author | Bind the committed campaign, then use the existing author/verify/mint operations. The external PI/LLM remains the language/code provider; no backend model provider is introduced. |
| Admit and drive | Pull `PIPELINE_ADMITTED`; a mission-bound drive commits its job binding, final-OOS intent, and drive-admission budget before launch. |
| Submit and inspect | `submit_unattended_mission_result` accepts exact native evidence digests, not caller-supplied verdict strings. `get_unattended_mission_progress` exposes that digest only once the exact bound native job is terminal (`succeeded`, `failed`, `refused`, or `lost`); queued/running jobs cannot generate or submit it. `FINAL_OOS` remains native driver authority, not a coordinator action, so reconciliation ignores its dispatched intent. |

A content-bound `MissionAuthorization` may freeze explicit budgets for Model1 work,
Model4 revalidation, final OOS, drive admission, global transient retries, and elapsed wall
clock. Reservations consume capacity durably before dispatch, are shared by MCP authoring
and the native driver, survive restart and concurrent callers, and are never released when
work is uncertain. A reservation replay is not permission to replay external execution:
authoring and driver dispatch refuse it unless a higher-level operation returns its own
already-committed durable result.

Mission bundle digests locally sort request directions for new identities. A bounded
lookup of both direction orders preserves a unique existing frozen digest (including
expired/revoked identities); multiple existing variants refuse as ambiguous. Exact
authorization equality remains required. This is not a global request-hash fix.

Mission terminal outcomes come from native candidate, job, and OOS facts: `REJECTED`,
`INSUFFICIENT_EVIDENCE`, `NEEDS_DECISION`, or `APPROVED`. Unknown choices, exhausted
recovery, expiration, revocation, or uncertain execution remain actionable stops; approval
still requires acknowledged final-OOS evidence, and final OOS remains unique per mission.

New mission-bound drive jobs and their watchdog policies use the earlier of the
campaign runtime deadline and the exact bound mission's stored authorization expiry.
Admission refuses invalid or elapsed mission expiry; replay retains the existing
immutable job deadline. Missionless admission keeps its campaign deadline unchanged.

Legacy missionless paths remain compatible and unbounded. Historical missions with no
`execution_budget` are not retroactively bounded. This integration adds no live-trading or
order-mutation capability.

The selected stored execution profile deposit is the capital authority. A conflicting
`reference_capital` is rejected, and smoke/semantic adapter construction resolves the
CURRENT bound campaign profile after every live-session rebind. Strategy capabilities are
separate from terminal MCP permissions: supported entries map to implementation plus
required static/semantic evidence; an unknown entry returns `extension-required`. Extend
`rtb.mission.catalog` with a validated capability record rather than adding strategy-name or
symbol exceptions.

This surface validates contracts and deterministic transitions; it does not prove trade
count, profitability, broker coverage, generated-code quality or real MT5 behavior. A live
pilot still requires a compatible captured profile, historical coverage, ordinary readiness
and ownership checks, and separate authorization to spend Model4/final OOS. Controlled tests
use fake external/provider/compiler/tester boundaries and synthetic instrument contracts.

### One open research session can switch campaigns

Finishing a campaign — approved, rejected, or simply abandoned — requires
NO cleanup. An open research MCP session can carry the next campaign through
the same explicit sequence:

1. Create the campaign with `create_campaign`, or select an existing campaign.
2. Call `bind_campaign` in that open session. It derives and persists the
   complete validated binding before publishing the in-memory authority.
3. Work the campaign to its outcome, then repeat from step 1 without restarting.

A failed `bind_campaign` retains the prior campaign. **Work on this campaign**
and `POST /campaigns/{campaign_id}/bind` still publish the next-start binding
for operators using the React or HTTP path, but an already open research MCP
session switches through its own `bind_campaign` tool.

**Several sessions open at once is normal, not a leak.** Each agent
session runs its own `rtb.mcp` child and reaps it on exit; measured on
this machine, every such process had a live parent and there were zero
orphans. Judging them by age and killing them is how a live session loses
its tools — do not. If you need to know what is bound to what, look at
the PARENT process, never the start time.

**Every new or revisited campaign must be bound explicitly** with **Work on this
campaign**, `POST /campaigns/{campaign_id}/bind`, or:

```bash
./.venv/Scripts/python.exe scripts/dev.py --bind-campaign <public-campaign-id>
```

Only the id is supplied; the campaign supplies the rest. This command updates
the next-start binding; an open research MCP session instead calls its
`bind_campaign` tool to switch immediately. `POST /campaigns` always returns
`activated: false`; a later bind fails rather than guess missing
`symbol`/`timeframe`. `GET /research/binding` reports the next-start binding.

### Choose the operating mode at campaign creation

The operator declares one mode when the campaign is created. The mode is
write-once as an operating protocol: do not reinterpret or switch it later.
No program default changes here; the modes combine controls that already
exist (`screening_opt_in`, drive-time `oos_spend_confirmed`, and the
creation-time robustness and OOS-promotion pins).

- **`acompañado` is the default.** Preserve today's human checkpoints: opt
  into screening, require explicit confirmation on each drive, and honor all
  four stop-and-ask decisions below. This default is deliberate: silently
  spending the write-once OOS look is expensive to undo.
- **`desatendido` must be fully decided at creation.** Create it with
  `screening_opt_in=false`; omitted `execution_fidelity` resolves to the canonical
  funnel and is pinned at creation. Record OOS-spend
  authorization in advance; fix every other write-once pin; and record the
  operator's answers to every applicable decision below. Its predeclared
  pipeline configuration must declare `funnel-v1`. Do not edit that pipeline
  between campaign creation and its first drive. Immediately after creation, verify that the campaign has persisted the
  `funnel-v1` pin; a historical absent pin stops before tester dispatch and is
  never repaired by a drive. If something required is
  missing, do not create the campaign. Once valid, continue under its frozen
  authority and policy without routine midway questions; stop for a native gate,
  fault, budget/limit, or user-selected checkpoint and report the persisted state.

Intent confirmation is required in BOTH modes and is not part of that list. In
both, the session displays the exact identifier plus revision and obtains an
explicit affirmative response at the preparation boundary; neither a full
declaration nor the campaign's creation establishes that approval by itself. In
`desatendido` the approval is obtained before source preparation and runner
launch and is not a recurring midway question; if that exact approval is absent,
stop. It is one step, not a recurring checkpoint, and it adds no fifth stop to
the four below, which keep their count and content
(`docs/AUTHOR_INTENT_CONFIRMATION.md`).

A declared `desatendido` campaign still stops if an undeclared decision appears
at runtime. The alternative would be for the session to invent an operator
answer. Recovery is a new campaign with a complete declaration, never a mode
change.

### An isolated campaign database is created EMPTY. Always.

"Isolated" is not a judgement call, and it used to be one: a run seeded its
isolated database from a full copy of `research.db` so that
`check_prior_attempts` would not come back blind. The reason was legitimate
and the decision was not the session's to make, which is exactly why the rule
below is an assertion rather than prose.

**Before creating a campaign in an isolated database, assert it holds ZERO
campaigns.** One row means the database was seeded; stop there. This is one
line of verification, not an interpretation, and `desatendido` cannot run on
an interpretation.

Seeding contaminates one thing that cannot be un-contaminated:
`funnel_calibration_results` is GLOBAL across campaigns sharing a
`policy_sha256`, so a seeded run inherits another campaign's calibration
observations instead of starting at `CALIBRATING` with none. Once a drive
commits its own outcome the two are mixed for good, and recovery is a new
campaign on a new database.

**The prior-attempts check does not need to live inside that database.** It is
a READ, and `rtb.storage.attempt_memory` is read-only and coverage-only by
construction. Run it as a separate read-only query against `research.db`
(`sqlite3.connect('file:research.db?mode=ro', uri=True)` -- never
`db.connect()`, which migrates) BEFORE authoring, and keep its answer as an
artifact in the run's evidence directory. The tension between a clean
calibration and a useful memory is therefore false: take the memory as a
reading, and let the campaign's own database stay empty.

What an empty database genuinely blinds, measured: `prior_trial_count` and
`measured_count` report 0, no historical windows, no rejection stage, no
declared or swept axes, and `trial_count_for_deflation` reports 1. That last
one matters for honesty rather than for any verdict -- the trial count is
evidence and is never wired into a gate -- but a deflated Sharpe computed at
trial 1 understates the search cost, which is the permissive direction. The
separate artifact carries the true count, so quote it from there.

Market measurements are NOT lost, because that memory never held them:
`oos_results`, `backtests`, `deals`, optimization, Monte Carlo, walk-forward,
sensitivity and approved packages are excluded from it deliberately, and so is
`candidates.params_json`.

Know the cost being authorized: one unattended run can spend **two Model4
executions**, not one. The measured decisive `winner-revalidation` took 201
minutes (178 in the MT5 backtest), and final OOS took 66 minutes (55 in the
MT5 backtest). Grid exploration, sensitivity, walk-forward, full in-sample,
and smoke already use Model1.

### An EA is registered in the strategy library ONCE. A later RUN reuses one exact version.

Operator rule (2026-10-28): "la EA se debe registrar una sola vez". A generic
EA gets one library entry; every later RUN of it — another symbol, timeframe or
window — is evaluation evidence linked to that entry, never a new registration.
For an isolated mission this works through `library` mode on one explicitly
chosen version (below); the limits that still refuse are listed after it.

The catalogue can project a source-present `authored_draft` before mint when its
origin has an explicit validated workspace binding. This is not publication,
technical qualification or demo approval; no source means no generated draft.
`workspace_directory` is an optional validated original directory, never inferred
from a database path. Legacy or unusable authority leaves it unknown. A persisted
library-reuse reservation suppresses a new authored draft even before mint.
The native research MCP session indexes its explicitly configured origin/workspace
only after a successful source write. It accepts the native safe bare MQ5 filename,
not only the typed strategy's preferred filename. An indexing fault reports
`source_written=true` and `catalogue_visibility=unavailable`: the source was not
rolled back. Inspect the catalogue authority; do not repeat native evaluation to
repair metadata. Standalone contexts without that composition hook retain their
legacy behavior and must not claim automatic catalogue indexing.
The existing strategy list and version dossier show the validated original folder
as text, distinguish an authored draft from a published version, and refetch on
manual refresh or window focus. Do not restart the API for each new entry; an
already-running API may need a separately authorized restart to load code changes.
A refresh invalidates an old compatibility preview rather than preserving stale
qualification authority. No folder-opening or source-download action is added.
Every controlled runner closure also references retained EA authoring/publication
or materialization/candidate-link evidence, plus the existing `/strategies` route.
A requested version alone is unavailable evidence; source-written/index-unavailable
is not rollback. These references never establish qualification or driver execution,
and a reused version never implies a new authored entry.

The shared runner accepts `source_mode` `"authored"` (the default) or
`"library"`:

- **`authored`** writes new MQL5 source. `freeze_and_mint` then registers a
  library entry keyed `strategy-{design_id}`
  (`StrategyLibraryPublicationService.library_strategy_id`). A pending
  registration without operator-confirmed metadata still appears in
  `/strategies`. It is the path for a NEW interpretation or a materially
  changed revision, not for re-running a version the library already holds.
- **`library`** forbids `source_path`/source text and requires an exact
  `library_declaration` with these fields: `version_id`,
  `expected_manifest_sha256`, `symbol`, `timeframe`, `direction`, `profile_id`,
  `requested_capital`, `requested_inputs` and `evaluation_windows`. The client
  calls `materialize_strategy_version` on the immutable published version, and
  the mint must return `publication.status == "linked"` with
  `evaluation_link_id` `reuse-<design_id>-candidate-<candidate_id>`. No new
  library entry is created and no source is authored.

**Running a library EA by name on an isolated mission (verified with synthetic
fixtures, `backend/tests/test_strategy_library_name_selected_run.py`; not a live
or broker acceptance claim).**

1. Look up the exact display name: MCP `list_strategy_versions` with `name`, or
   HTTP `GET /strategy-library?name=...` (exact and case-sensitive). It returns
   EVERY matching strategy and version as a candidate, including versions only
   the durable authority holds, and selects nothing.
2. Choose ONE candidate explicitly. With several candidates (several strategies
   share a display name, or a strategy has several versions) ask the operator
   for the precise version; never pick one and never author again instead.
3. Put that candidate's `version_id` and `manifest_sha256` into
   `library_declaration` (`version_id`, `expected_manifest_sha256`) together
   with the RUN's OWN fields: `symbol`, `timeframe`, `direction`, `profile_id`
   (the campaign's stored execution profile), `requested_capital` (the
   request's reference capital), `requested_inputs` (the requested subset of target
   design parameters; the target design itself retains its complete signature) and
   `evaluation_windows` (inside the campaign horizon). Native materialization checks
   every effective input: an input omitted from the version's supported contract may
   be inherited only at its original same-typed pinned value; refusal stops the run.
   The runner validates all of these before its first MCP call.
4. The runner registers the target design, materializes the retained source
   into it, and the target then compiles, smokes, verifies and mints under its
   OWN campaign, profile and windows; the mint must report the link. The
   version's source proof is not this RUN's validation.

What produces a duplicate entry: re-running a published EA in `authored`
mode with only the per-run `RTB_DEPENDENCY ... PERIOD_<tf>` comment lines edited.
The edited bytes change the source digest (and with it the provenance), and the
re-run is registered as a NEW design: the library groups by
`strategy-<design_id>` (`StrategyLibraryPublicationService.library_strategy_id`),
and the design id is the one the run chose, not a digest of its content. So the
library receives a second, pending entry (`strategy-20261027-eurusd-h4-ema-lwma-macd-001`
beside the published `strategy-20261027-eurusd-h1-ema-lwma-macd-001`; the
earlier macd-rsi runs show the same pattern). Do not "fix" this by relaxing
`provenance_sha256`/`version_id`: they deliberately bind each publication to its
own native evidence. Library entries and pending rows are write-once; never
delete or rewrite them to tidy the list.

**What `library` mode still requires (each condition refuses on its own).**

- **A verified source (cross-origin reuse, T4b2a-T3b).** A published version lives in
  the database of the mission that minted it (an external catalogue origin),
  and seeding an isolated database is forbidden (see "An isolated campaign
  database is created EMPTY"). Since T4b2a the PREVIEW resolves ONE verified
  source (`rtb.strategy_library.source_resolution.ResolvedVersionSource`): the
  local records when this database holds the version's own native history (at
  least one technical evidence row), otherwise the durable version authority's
  default load (a pending intent, a tampered or missing proof, a foreign signer
  or a disagreeing local catalog row refuses with
  `StrategyLibraryPreviewRefusedError`; HTTP 409, MCP error). MCP previews
  through the session service's authority; HTTP builds one on its configured
  library root and previews by `version_id` plus `expected_manifest_sha256`,
  while an explicit `origin_key` is still refused with 409. Preview writes
  nothing. Since T4b2c `retain()` also attests, once, the account currency the
  version was validated under: the ORIGIN campaign's bound READY schema-v2
  Model-4 profile, derived from the origin's committed rows with the same rule
  the local preview uses (`rtb.strategy_library.authored_account`), in a
  write-once signed `<version_id>.account.<digest>.json` record bound to the
  version's identity. A durable preview compares that currency with the
  TARGET's own READY profile, so a qualified version can now be executable;
  without the record (an unbound or non-READY origin profile, or a store
  retained before T4b2c) `risk_currency` stays `unknown`, and a malformed or
  misbound record refuses. This RUN's campaigns are never consulted. Since
  T4b2b `materialize_strategy_version` (MCP, through the session service's
  durable authority) materializes such a version: it resolves ONE verified
  source, re-measures it, and in one owned transaction installs only the
  version's program-owned catalog identity (strategy and version rows, every
  non-key column verified) plus the pending-reuse marker, then writes the
  retained bytes into the target's DRAFTED design. A caller's open transaction
  refuses the durable path; nothing of the origin RUN (designs, campaigns,
  evidence, results, links) is copied, and the target still compiles, smokes,
  verifies and mints under its own context. Since T3b the library list and
  detail (MCP `list_strategy_versions`/`get_strategy_version`, HTTP
  `GET /strategy-library` with `origin_key` null and the version detail) also
  show versions only the durable authority holds, with the same verified source
  precedence as the preview, so a version stays discoverable after its origin
  is gone; nothing is imported. Detail evidence is the SOURCE's proof, not this
  RUN's validation; executability is still answered only by the preview. A
  version with a pending durable proof is listed with no current qualification;
  an authority record that cannot be authenticated fails the whole listing
  (path-free refusal) rather than disappearing. An optional EXACT,
  case-sensitive `name` filter (MCP list, HTTP catalogue) returns every
  matching strategy as a candidate and selects nothing: running one still
  requires its `version_id` and manifest digest. Another timeframe stays
  `unknown` for literal sources; U2 admits only verified chart-relative source
  portability as described below. Automatic choice among versions and a duplicate-authoring policy
  are optional future proposals, not missing safety features: the caller
  chooses explicitly.
- **Only a qualified version can be reused.** Preview refuses
  `qualified=false` (`rtb/strategy_library/preview.py`). A version whose smoke
  check is `stale` after mint instrumentation is unqualified.
- **An input `supported_inputs` omits runs only at its original pinned value.**
  Published metadata is immutable. Since T3a, materialization and the preview's
  volume check accept an omitted input (kernel-owned `InpRiskPerTrade`,
  `InpFixedLot`, `InpMaxPositions`, `InpDiagnosticMode`, or a declared parameter)
  only at the exact, same-typed value the version's ORIGINAL design pins (its
  default or kernel value); a different value, or a caller requesting an
  omitted input, is refused by name. Only listed inputs are configurable, so
  when proposing publication metadata, list every input a later RUN must vary.

**Chart-relative source contract and library reuse (U1/U2).**
A newly authored source may explicitly declare, for example,
`// RTB_DEPENDENCY iMA PERIOD_CURRENT g_ma_handle 0 1 20`.
`parse_mql_dependency_plan(source, run_timeframe=design.market.timeframe)`
resolves only relative declarations before generating the concrete probes,
manifest and observer; mixed literal dependencies stay fixed. Without a supported
RUN timeframe it refuses. For relative sources, public
`instrument_mql_lifecycle(..., dependencies=probes, run_timeframe=...)` requires
that same explicit RUN context and an exact match of every probe field; omitted,
empty or substituted plans refuse before observer generation. Static checks
validate the authored contract without
inventing an observed period. Authored source bytes/hash are unchanged per RUN;
generation, MCP verification, professional execution and origin publication bind
their own concrete context. Existing concrete proof readers and formats do not
accept an unresolved token.

Token-using sources opt into bounded strict syntax: each declared handle has one
global `int` initialization to `INVALID_HANDLE` and one direct indicator assignment
in `OnInit` (no shadowing or later reset). Other handle uses are limited to
`INVALID_HANDLE` comparisons, `CopyBuffer`, `BarsCalculated` and `IndicatorRelease`; unknown helper,
reference or alias uses and all other mutations refuse. Relative constructors use `_Period`,
`PERIOD_CURRENT` or `0`, fixed constructors use exactly their declared literal,
and a checked `Context_Init` in `OnInit` uses `_Period` (never `0`). Ambiguous or
reassigned handles, shadowing, indirect expressions, conditional preprocessing
and unsupported macros refuse; comments/strings do not establish bindings.
This is a conservative lexical contract, not arbitrary MQL semantic evaluation.
Literal-only sources retain their previous checks, bytes and proofs, including
the disclosed legacy declaration/handle mismatch limitation. The kernel stays
unchanged. Since U2, the preview's different-timeframe criterion can be
`compatible` only when the qualified version's retained blob is freshly verified,
the shared `timeframe_portable` classifier accepts it, and the requested timeframe
belongs to the existing concrete causal-pipeline set. Missing or altered bytes,
a token substring, unsupported periods and unqualified/pending proof never grant
compatibility. Indicator-free sources can also qualify through a bounded lexical
contract: complete lifecycle, checked chart-relative context, chart-relative
`CopyRates`, approved kernel includes and a restricted set of calls, including only the
exact read-only metadata query `SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE)`
for trade tick size. Other symbols, properties, overloads and indirect calls are not
admitted by this query. Fixed or
unproven bindings, unknown includes or calls, macros and indicator handles refuse;
this is not a general MQL semantic proof. Same-timeframe and no-timeframe criteria
keep their old meaning.

The criterion discloses source portability and the need for target-owned native
validation, not transferred qualification. Materialization copies the SAME
version/source bytes into the target design; its actual profile-bound compile,
smoke, semantic verification and mint produce its own generation authority and
concrete causal manifest/observer. The ordinary later native driver still owns
professional causality and its other gates; the preview does not execute them,
spend OOS or authorize dispatch. A synthetic H1-origin version was exercised
through real MCP materialization/validation and target mint/provenance at H1 and
M15, including fixed-H4 dependencies; only native process adapters were fake.
This is not MQL compilation or live MT5 proof, nor full-pipeline acceptance.

A version that cannot pass these checks — unqualified (for example a stale
smoke), an unverified timeframe (`unknown` for literal or nonportable source),
or an input outside its
contract — is refused; report the refusal to the operator. It is not a cue to
re-author the same strategy in `authored` mode: natural-language authoring is
for a new interpretation or an explicit strategy change.

**Durable version authority (T4a primitive; wired by T4b1b retention and used by T4b2/T3b).**
`rtb.strategy_library.authority.DurableVersionAuthority` keeps a version beyond
its mission database under the program library root, never in a RUN database.
`retain(conn, ...)` (live DB) and `adopt(origin_key=...)` (registered origin,
opened `mode=ro`) re-derive the provenance and refuse unless it equals the
pinned `provenance_sha256`. They store one immutable signed identity (verbatim
strategy/version rows, provenance, original design, origin identity) and then
append a complete signed evidence snapshot (technical evidence, the chain's
native smoke rows, semantic attestation; origin row ids kept). A named commit
`authority-commits/<version_id>.<sequence>.json`, created exclusively and
chained to the previous one, is the completeness boundary. An equal or stale
export writes nothing. `retain()` decodes the whole batch exactly as `load()`
will, so malformed or subject-less evidence, a changed committed row, another
identity, a missing blob or key, or tampering refuses before any write. Identity
is the digest of the signed payload, so a signer change under the existing
composite policy keeps it. `load()` re-reads the qualification with the
origin's own readers in origin row order, so a later CLAIM/FAIL still
supersedes a PASS and an uncaptured smoke stays unqualified. Signing uses the
existing evidence authority (required to write, never created by a read).
Signed head records (`<version_id>.head.<sequence>.json`, user decision
"acepto B"), write-once per commit and never replaced, are a lower bound: a
missing newest commit refuses instead of exposing an older PASS. Limits:
removing the newest commit together with its head record still rolls back to
an earlier complete commit (no external monotonic state, not whole-store rollback
resistance); no cross-machine verification without that authority. This
paragraph describes the T4a primitive; automatic retention (T4b1b), durable
preview, materialization and discovery (T4b2a-T3b) are wired as described in
this section, and artifact cleanup is not implemented.

**Pending intents (T4b1a, user decision "vamos con B"; the primitive, wired
by T4b1b below).** Before an origin write that may lower an exported version's
qualification (a native smoke CLAIM, a publication refresh), the caller must
call `DurableVersionAuthority.begin_intent(version_id, intent_key, purpose,
required)`: a signed `<version_id>.intent.<sha256 of version and key>.json`,
created exclusively, binding the latest durable commit and the exact origin rows
(`RequiredOriginRow(table, match)`) that complete the update. The same key again
is a replay that writes nothing (also after later commits); the same key with
other rows is refused, and existing intents are authenticated before any write.
If it raises, the origin write must not proceed in that call; the error says
whether the intent exists (a store failure after the exclusive create leaves a
complete, never-removed intent), and beginning the same key again is the replay
that confirms it. While any intent is
unresolved, `load()` raises `DurableVersionPendingError` instead of presenting
the possibly superseded PASS (`load(allow_pending=True)` only inspects).
Completion is proved by data, never declared: the latest retained snapshot must
contain each named row with an origin id newer than the bound base commit, so an
unrelated or stale retain, another intent, or an older row cannot resolve it. An
origin write that never happens or a failed retain keeps reuse blocked until
the exact rows are committed and retained. `retain()` now refuses an open caller
transaction before anything else (rolled-back row ids can be reused; `adopt()`
reads through its own read-only snapshot), and signer failures while signing
raise `DurableAuthorityError` with the cause kept. No cross-resource atomicity
is claimed; automatic wiring is T4b1b and the isolated-RUN consumer is T4b2.

**Automatic durable retention (T4b1b, wired in `rtb.mcp.session`).** The one
publication service a research session composes now carries
`DurableVersionAuthority(library_artifact_root)` (signed through the configured
evidence-authority policy); a service built without `durable_authority` behaves
exactly as before. After a publication commits, its version is retained; after
each native smoke phase, every version of that design and campaign is retained.
A reused-version mint is different: it records the target candidate link and its own
semantic attestation, then verifies the original version through the same signed
source resolver as preview. It never exports an imported identity from the target
RUN as though the target authored the original version. `durable_authority=retained`
then means the original source proof is verified and retained, not that target
validation refreshed the source qualification. Pending, unverifiable or conflicting
source proof is still reported as pending/unavailable; a caller transaction is
still deferred. Same-origin reuse retains its own local native history normally.
An origin-specific target catalogue row can remain unqualified: it describes that
origin's local evidence, whereas the primary durable version describes the source.
Neither reading transfers qualification to the target RUN or changes its result.
For an existing version, a smoke CLAIM or a publication refresh first
exports the version if no durable commit exists yet (its current rows, so a
concurrent session can never export the older PASS around an unheld write;
if that export fails the update is refused), then prepares its exact rows (`prepare_technical_evidence_row`,
`prepare_native_smoke_claim_row`, the same rows the writers insert), records a
signed intent naming them, and only then writes them. If that intent cannot be
recorded the mutation does not happen: the CLAIM is not `recorded`, so the
existing claim guard refuses to dispatch the run, and a refresh raises
`DurableAuthorityError`. A retain that fails after the rows commit leaves the
intent pending, so a default durable load refuses rather than exposing the old
PASS. The payloads carry `durable_authority` (`retained`, `deferred` for an
open caller transaction, `unavailable`, or `pending`) and, when not retained,
`durable_authority_code` (`durable_retention_deferred`, `durable_update_pending`,
`durable_authority_unavailable`); both are omitted without an authority, and a
pre-mint smoke with no version reports neither. Recovery is the ordinary next
call: before a new intent of the same purpose and design, a pending intent whose
exact row is missing from the origin is replayed from its signed record (an
origin write that never happened), then retained; nothing is deleted or
cancelled. A first publication's local rows are never undone by a durability
fault. No cross-resource atomicity is claimed.

### Default: run the whole pipeline, stop only at a real decision

Given a strategy idea, drive it as far as it will go without asking:
campaign creation, design registration, source authoring, compile,
static checks, smoke, semantic verification, and minting — the whole
RTB-Flow front, up to a candidate sitting at `GENERATED`. Do not narrate
a plan and wait for approval on steps that have an obvious correct
answer.

One approval is not a routine question and is never skipped: the exact strategy
interpretation is confirmed once at the preparation boundary before any MQL5
source is prepared for it (`docs/AUTHOR_INTENT_CONFIRMATION.md`). After that
approval this default resumes unchanged, and it never retroactively interrupts or
revokes already-authorized in-flight work: a new or materially changed
interpretation pauses before its own authoring.

In `acompañado` mode, stop and ask ONLY when the next action is genuinely
the operator's call:

- **A write-once, unamendable pin.** Chiefly the campaign robustness
  config (`campaign_robustness_configs`), which fixes the optimization
  axes for that campaign forever — recovery is a NEW campaign and nothing
  else (`docs/NON-GOALS.md` entry 6).
- **Changing the operator's own declared logic.** Tuning an undeclared
  parameter is the session's job; altering a rule the operator stated
  (an entry threshold, a stop distance, a filter they named) is not.
- **Spending the campaign's single out-of-sample look.** Write-once, and
  the whole campaign contract rests on it.
- **Re-running a structural family the factory already MEASURED**, when
  `check_prior_attempts` returns a `family_memory` whose
  `measured_count` is non-zero. NOT `prior_trial_count`, which counts
  every registered design including ones that never compiled, and NOT
  `rejected_count`/`approved_count`, which are terminal-only and miss an
  attempt parked past the out-of-sample look — the two ways this
  predicate has already been got wrong, in opposite directions. See
  "Before authoring: ask the memory" above for what to report and the
  caveat that the fingerprint is coarse. This is the newest of the four
  and the only one that is not write-once — it is here because
  re-spending a campaign's budget on a family already rejected is a
  decision about what the campaign is for, and because the alternative
  is the session silently repeating work the operator paid for once.

For `desatendido`, those are creation-time decisions rather than midway
questions. Proceed only through answers the operator recorded when creating
the campaign; an absent answer is the hard runtime stop described above.

**In `acompañado` mode, the third stop is a hard boundary on
`python -m rtb.orchestrator`, not a checkpoint inside it.** In
`desatendido` mode, the same boundary may be crossed only by the OOS-spend
authorization recorded at creation. `run_candidate_pipeline()` walks the candidate
state machine in ONE loop, and the real order is `BACKTESTED` →
`OPTIMIZED` → **`OUT_OF_SAMPLE_PASSED`** → `WALK_FORWARD_PASSED` →
`SENSITIVITY_PASSED` → `MONTE_CARLO_PASSED` → `APPROVED_FOR_DEMO`
(`rtb.campaign.states.CandidateState`). That STATE order is unchanged,
but the MEASUREMENT order is different. For the current closed
`funnel-v1` profile, `_step_backtested()` explores the grid with Model1
and freezes an ordered two-point, selection-only shortlist. Then
`_step_optimized()` runs Model1 robustness, sequentially revalidates the
first shortlist member under attested Model4 and tries the predeclared
second member only if the first fails. The accepted revalidation run also
supplies causal evidence, so performance and causality do not repeat the
same expensive window. If both points fail, the candidate is rejected
without touching OOS. Only a passing decisive revalidation can reach the
final Model4 OOS dispatch.

The shortlist is part of the search definition, not an after-the-fact
escape hatch. Every attempted member is charged to search cost, and the
second attempt cannot be added or reordered after seeing Model4 results.
Historical profile-bound campaigns without persisted `execution_fidelity`
stop before dispatch; do not describe an omitted policy as a Model4 legacy
true-walk-forward route.

**THE CONSEQUENCE FOR THE THREE POST-OOS STATES: THEY MEASURE NOTHING.**
`_step_out_of_sample_passed()`, `_step_walk_forward_passed()` and
`_step_sensitivity_passed()` load the pre-OOS evidence and transition
(`reason="walkforward:replayed-pre-oos-evidence"` and its siblings). So
the STATE order in the list above is not the MEASUREMENT order, and a
reader who assumes it is will look for the walk-forward run after the
holdout and not find one.

So the rule survives, and its justification changed. `run_candidate_
pipeline()` returns only on `CANDIDATE_REJECTED`, on
`APPROVED_FOR_DEMO`, or on an inconclusive stop — every other state
falls through to the next iteration. An invocation entering at
`GENERATED`, `COMPILED`, `SMOKE_TEST_PASSED` or `BACKTESTED` (all of them
`_ENTRY_STATES`) still walks straight into `_step_optimized()` in that
same call. What it does there now depends on measurements nobody has
taken yet, so: **any invocation on a candidate not yet past
`OUT_OF_SAMPLE_PASSED` MAY spend the look** — never "will", which is
what this line used to claim. Past that state it cannot, because a
completed write-once step is never re-executed.

In `acompañado` mode, ask BEFORE any such invocation. In `desatendido` mode,
verify the creation-time OOS-spend authorization and proceed without asking;
if it is absent, stop. For an opted-in screening campaign, the persisted
screening pause follows completed Model1 robustness and precedes Model4
shortlist revalidation and the possible final OOS dispatch. A `continue`
decision lets the next authorized drive resume from that pause; without it,
no Model4 or OOS work is dispatched. `desatendido` campaigns do not opt into
screening. Other campaigns retain the ordinary route, where a single
invocation that clears the gates can still spend the look.

#### The OOS window is PAST data. Never propose a future one.

**Before selecting any campaign window or creating the campaign, consult
`docs/DATA-COVERAGE.md` for the instrument.** Coverage is a property of
(instrument, BROKER, terminal, build) -- ticks live at
`bases/<Server>/ticks/<SYMBOL>/` -- so a measurement taken against another
broker does not carry over even when the symbol name matches. If a current
measurement exists for the broker, terminal and build in use, use its viable
start date.

If it does not, coverage measurement is part of the campaign mission: run the
audit and record the date, broker, terminal and build. Measuring needs no human
judgement -- the audit derives the viable start date on its own -- so what
follows depends on the declared mode. In `acompañado`, alert the operator with
the findings and wait BEFORE creating anything. In `desatendido`, adopt the
derived date, continue, and report the finding in the final report; stopping
there would void the mode over a value the machine resolves by itself.

IN BOTH MODES, stop and report when the measurement shows the declared window
is IMPOSSIBLE for that instrument -- too little real-tick history for the
requested geometry, say. That is not a machine's call.

Do not copy mutable coverage figures here.

**NEVER propose a campaign window, or any plan, whose evaluation requires
waiting for real time to pass.** This was proposed twice in one session
(2026-08-04, XAUUSD) — "set the OOS to 2026-08-05 → 2027-12-31 and drive
it when the data exists" — and it is a category error, not a
conservative choice.

The two things being confused:

- **Out-of-sample** is a slice of HISTORY, reserved and never looked at,
  used to decide whether a candidate reaches `APPROVED_FOR_DEMO`. It is
  bounded by `oos_start_utc`/`oos_end_utc` and it is always in the past,
  because a campaign that cannot be evaluated today is not a campaign.
- **Incubation** is the EA running on CURRENT data, and it happens
  AFTER approval. That is System B's job — a human moves an approved
  strategy to demo and audits it (`docs/ARCHITECTURE.md`). It is not the
  campaign's OOS and no campaign window expresses it.

System A is an unattended research FACTORY. Its whole purpose is to
decide, from data that already exists, which ideas earn a live look. A
plan that parks a candidate at `GENERATED` for one to three years
delivers nothing and blocks the operator from working. If the honest
answer is "this cannot be validated on available history", say exactly
that and close the idea — do not dress a dead end as patience.

**The root cause, and the rule that prevents it: RESERVE THE HOLDOUT
BEFORE EXPLORING ANYTHING.** Decide the OOS slice as the first act of
work on an idea, write it down, and then never run anything over it —
not a backtest, not a control, not a "quick diagnostic". Exploration
that sweeps every year of available history leaves nothing to hold out,
and no amount of later care recovers it. The XAUUSD session explored
2018 through 2026 across four timeframes before a holdout was ever
reserved; by the time a clean campaign was wanted, every candidate
window had been seen and the only untouched data was the future. That is
how the future starts looking like a reasonable OOS.

Corollary for a contaminated idea: the recovery is a DIFFERENT
instrument or a genuinely untouched historical period — never a wait.
And note that diagnostic runs contaminate exactly as much as
optimization runs do; "I only looked to debug it" still means the window
was seen.

Everything else — filling in an under-specified parameter, choosing a
warmup window, fitting a grid under its ceiling — is decided in-session
and reported, not asked.

If the operator instead asks for a specific ordering ("build the EA
first, then backtest, show me the results, then continue"), honour that
ordering exactly: run to the named checkpoint, present the metrics table
below, and only then resume the remaining stages.

### Old MT5 tester journals are pruned by the program

MT5 writes one tester journal per host-local day and never removes them; with
diagnostic EAs one day reaches gigabytes. Every `python -m rtb.orchestrator`
drive therefore calls `rtb.tester_log_retention.prune_tester_logs()` on the
approved research terminal (`_prune_tester_journals()`, right after the launch
guard approves it), so no machine needs a scheduled task or manual setup.
It runs only when the terminal is QUIET: no OTHER `rtb.orchestrator` process is
alive (this drive and its venv launcher excluded), no `terminal64.exe` inside that
terminal directory is running, and no journal was written in the last 120 seconds.
A professional attempt's `RotatingJournal` rereads every day since it began, its
post-exit probes have no time bound, and no terminal-wide lock spans mission
databases; every attempt lives inside an `rtb.orchestrator` process, so any busy,
recently written or uninspectable state (failed inventory, unreadable journal
directory, process without a readable path, python process whose command line
Windows did not disclose, identified by its image name from
`rtb.process_inventory.list_process_names()` even when its path is hidden) is
skipped, never pruned. With
back-to-back or concurrent drives, pruning therefore waits for a drive that starts
alone; that is intentional.

The rule is fixed and has no configuration: only regular files (never links or
reparse points) directly inside `Tester/logs`, `Tester/Agent-*/logs` or
`Tester/Agent-*/logs/archive`, named `YYYYMMDD.log` or `YYYYMMDD-<label>.log`
with a real date strictly earlier than today minus `KEEP_DAYS` (2). Today, the
two previous days and future-dated names are kept, and so is the most recently
modified `*.log` in each directory (the watchdog picks its tail by mtime). Every
directory from the terminal down must be a plain directory that resolves in place,
so a junction or link anywhere redirects nothing; on Windows each file is deleted
through a non-reparse handle whose final path must equal the scanned directory
plus its name, so a swap after the scan deletes nothing. The program only reads today
and its neighbours (`flow/adapters.py`, `orchestrator/producers.py`,
`operator_jobs/watchdog.py`). `Bases`, `MQL5`, reports and databases are never
touched. It is best-effort: errors are recorded, never raised; the drive's single
JSON stdout document, exit code and evidence are unchanged, and one stderr line
appears only when something was deleted or failed. Do not widen the patterns or
make the window configurable without moving the readers' window with it.

**The current day's journal is rotated, never waited out.** MetaTester replaces
today's agent journal with a new file once it nears ~1 GiB (observed repeatedly,
not documented). If that happens during a smoke/semantic/mint diagnostic capture,
the capture correctly refuses "log identity changed" and the RUN stops. Under the
same quiet guard, the same drive call therefore also runs
`rotate_oversized_current_logs()`: today's `YYYYMMDD.log` in `Tester/logs` and
`Tester/Agent-*/logs` (never `archive`) at or above `ROTATE_AT_BYTES` (512 MiB) is
RENAMED to `YYYYMMDD-rtb-rotated-<time>.log` in the same directory and MT5 starts a
fresh file. Nothing is deleted at rotation time: a LATER quiet drive deletes the
renamed file under the date rule above (its date strictly earlier than today minus
`KEEP_DAYS`, and never while it is its directory's most recently modified log). 512 MiB leaves room for one RUN's authoring
captures (about 3 x 35 MB on H1, 3 x 150 MB on M15) before the next drive. Outside a
drive, an operator may do the same by hand: with no `terminal64.exe`/`metatester64.exe`
running and no RUN in progress, move today's agent log aside (for example into
`logs/archive/<date>-pre-<campaign>.log`) and continue at once. **Never wait for
local midnight to get a fresh log;** that cost the operator hours on 2026-11-16.

Not covered, by design: `%TEMP%` scratch directories left by AI/agent sessions
(for example isolated repository copies made by verifiers). They are not program
output; review them by hand and delete only directories no running process uses.

### Every pipeline closure reports its state

On every completion, stoppage or gate decision, report the pipeline state,
measured IS and OOS when available, the retained reason and any necessary next
step. Follow the canonical closure guidance in `docs/GUIA_DE_USO.md`. Missing
or unreadable evidence is unavailable, never zero. Verification runs report
their verification outcome, not a performance table.

**Deliver the closure here, not only on the web.** The session that launches a
pipeline owns the user-facing closure in the same chat/terminal conversation.
On its background completion event, read the final stdout and deliver the stage
status table, available IS/OOS measurements, concrete retained reason and necessary
next step without waiting for a status question. An exit notification, a saved
artifact, a web link or "finished" alone does not satisfy this requirement.
Distinguish a technical stop from economic rejection and actual approval; runner
exit 0 only means the client completed its protocol.

If stdout was lost or truncated, recover the closure with
`./.venv/Scripts/python.exe scripts/run_unattended_mission.py --config <same-config.json> --summary-only`.
This inspection reads retained evidence and the existing database; it never starts
MCP, dispatches tester work, reconciles a job or writes evidence. It requires the
original valid config and final evidence. Missing evidence is not proof of a
stopped job: report it as unavailable, inspect persisted state read-only, and
never rerun research just to recover a summary. A standalone CLI prints stdout;
it cannot itself send a message into an unrelated or closed chat session.

### Measurement backtests report their numbers, unprompted

**Never report a gate verdict without the measurement behind it.** After
any measurement backtest, present this table in the same reply, without being asked.
Smoke and diagnostic verification runs are the exception described below:

| Field | Source |
|---|---|
| Net profit | `BacktestMetrics.total_net_profit` |
| Profit factor | `BacktestMetrics.profit_factor` |
| **Return / max drawdown** | `return_to_max_drawdown()` |
| Trade count (and deal count — they differ) | `total_trades` / `total_deals` |
| Max drawdown, absolute and percent | `BacktestMetrics.max_drawdown*` |
| **Stagnation — longest days without a new BALANCE high** | `max_stagnation_days()` |
| Mathematical expectation | `BacktestMetrics.expected_payoff` |
| Win rate | derived from closing deals |
| Average win / average loss | derived from closing deals |
| Final balance | last point of the balance series (the opening level itself, for a report with no deals) |
| Date range actually traded | first/last TRADE deal time |

**Do not hand-compute any of these, and do not re-extract them either.**
From a parsed tester report, call
`rtb.tester.performance.summarize_backtest_report(report)` — imported
from the SUBMODULE, not the `rtb.tester` facade, which deliberately does
not re-export it. It applies every extraction rule (which rows are
trades, which are closings, and that the opening deposit seeds the
balance series while never counting as a trade) and returns the whole
table as one `PerformanceSummary`. From primitives you already hold,
`rtb.analytics.summarize_performance()` is the same table one level down.
The two bold rows are its `return_to_max_drawdown` and
`max_stagnation_days` fields.

Both own the degenerate cases: a zero drawdown is `None`, never `inf`; a
negative drawdown, a non-finite level, an out-of-order series, a mixed
naive/aware timestamp series, and a `closing_profits` length disagreeing
with `trade_count` are all refused rather than silently used. An ad-hoc
recomputation bypasses every one of those and drifts between runs.

The win-rate field is `win_rate_percent` (`50.0`), spelled that way
because `DealAnalytics.win_rate` on the same package surface is a
FRACTION (`0.5`).

Two labels mean exactly what they say, because both have already been
got wrong here. **Stagnation is measured on the BALANCE curve**, the only
running level a tester report's deal rows carry — a strategy holding a
losing open position through a flat stretch will show LESS stagnation
than its true equity curve would justify. And the **traded** range comes
from real trade timestamps (`trade_times`), never from the balance
series' endpoints: an MT5 deal series opens with a `type='balance'`
deposit row at the test start, so using it would report the deposit date
as the first trade. `PerformanceSummary` reports the balance-series
range separately, under its own name.

Why this is mandatory rather than courteous: the pipeline is a GATE
MACHINE built for unattended operation, so every stage reduces a full
measurement to PASS/FAIL and discards the rest — `make_real_smoke_fn`
parses a complete `BacktestReport` and keeps only `total_trades`, and
`SmokeReport` carries three fields. That is correct for System A, which
decides without a human. It means a session relaying pipeline output
verbatim reports verdicts and never numbers.

### The report is now a capability of the program, not a session chore

`rtb.reporting` produces both outputs. Do NOT hand-assemble either.

```python
from rtb.reporting import ReportWriter, RunIdentity

writer = ReportWriter()                      # default root: backend/var/reports/
outcome = writer.emit_backtest(report, RunIdentity(symbol=..., candidate_id=...),
                               journal_text=diagnostic_log_text)   # both optional
print(outcome.cli_text)                      # the whole table + derived analysis
print(outcome.page_path)                     # the self-contained HTML
```

Wire it into a driven run instead of calling it by hand:
`TesterDeps(report_sink=ReportWriter())` makes the orchestrator emit at
smoke, in-sample, out-of-sample and — as ONE aggregate page, never one
per grid point — the optimization grid. That aggregate page now carries
per-point METRIC DETAIL (expectancy, hit rate, stagnation, gross
profit/loss) alongside net/PF/trades/drawdown. It does NOT carry a deal
table per point, and never will: retaining every point's deals is exactly
the cost the single-aggregate-page design exists to avoid, while the
metric table is a fixed handful of scalars. The detail arrives through
`run_optimization(on_point_report=…)`, a purely observational optional
callback whose exceptions are caught — `OptimizationPointResult` was NOT
widened, because it feeds the optimization gate's exact-equality evidence
guard and a presentation concern has no business inside a verdict. A
structure that does not supply the detail drops those columns entirely
rather than drawing them full of dashes.

**Walk-forward and sensitivity no longer emit that aggregate page at
all** — they have their own, below — so the optimization grid is now the
aggregate page's only producer. `grid_from_walk_forward` and
`grid_from_sensitivity` have NO production caller at all now: `python -m
rtb.reporting grid` reaches only `grid_from_optimization`, because its
`--result` takes an `OptimizationResult.to_json()` payload. They are kept
and tested for an in-process caller holding one of those results. Do not
restore the claim that the CLI reaches them — it does not, and this
paragraph said it did for one review round.

The column-dropping case is still very much REACHABLE, and a draft of
this paragraph claimed otherwise — a correction that overshot into a
second false statement. Both `python -m rtb.reporting grid` and the
driver's `_emit_unselectable_grid()` build a `GridSummary` with no
per-point summary, so `has_detail` is `False` and the columns drop. Only
`run_optimization(on_point_report=…)` fills them.

`run_research_pipeline()`,
`make_real_smoke_fn()` and `make_real_diagnostic_fn()` take the same
optional `report_sink=`. Every one of them defaults to `None` and is a
no-op without it, and a rendering failure is logged, never raised: the
measurement is already taken by then.

Pass the diagnostic log whenever you have one. It is what enables the
decision-vs-trade cross-check and the rejected-order appendix — the two
analyses that found the `[Market closed]` / disarmed-exit defect. Absent,
both sections say so explicitly rather than being omitted.

### The robustness stages have their own pages

Read the [Sensitivity Analysis guide](docs/SENSITIVITY-ANALYSIS.md) before
interpreting percentage OAT, joint optimization profiles or persisted SPP
in the existing grid/sensitivity Reports. It explains production order,
frozen controls, exact population accounting, formulas, provenance and limits.
This feature's deterministic path has no runtime-AI selection/statistics;
that is scoped software evidence, not global no-AI proof or a mission rewrite.

For dated completion and follow-up verification evidence, use the
[tracked task record](odd/tasks/optimization-profile-spp.md) and the guide's
[tested software scope and pending work](docs/SENSITIVITY-ANALYSIS.md#tested-software-scope-and-pending-work).
Historical suite counts are not fresh full-suite or operational proof.

`WALK_FORWARD_PASSED`, `SENSITIVITY_PASSED` and `MONTE_CARLO_PASSED` each
emit a dedicated page (`emit_walk_forward` / `emit_sensitivity` /
`emit_monte_carlo` on the sink, built by `rtb.reporting.robustness`'s
`*_view()` functions, rendered by `html_robustness`). The driver
calls them through `_emit_robustness_page()`, BEFORE the gate, like every
other emission point — so a gate that raises still leaves the operator
the measurement behind its verdict.

**The pre-OOS true walk-forward is a FOURTH such page** (`emit_true_
walk_forward`, `true_walk_forward_view`, stage `true-walk-forward`), and
this heading said "three" until migrations 045-046 landed. It is not
keyed to a `*_PASSED` state at all — it emits from inside
`_step_optimized()`, before that screen's own verdict is read, which is
the same "measurement before verdict" discipline one step earlier in the
chain. Do not count these from the state list; count them from
`rtb.reports_root.PIPELINE_STAGES`, which is the enumeration the
directory scanners actually use.

They REPLACED the generic aggregate grid page for the first two rather
than joining it. That page draws a structure of backtests as an
undifferentiated point cloud, and neither reading survives it: a fold's
subject is TIME, a perturbation's is DISTANCE FROM THE CENTRE. Emitting
both would also put two rows on the index for one measurement.

The spine is `rtb.reporting.criteria.Criterion`, and the one thing to
know about it is that **`margin` is DIRECTION-AWARE: positive always
means CLEARED, for `at_least` and `at_most` alike.** A plain subtraction
renders a breached ceiling as the most comfortable row on the page, and a
reader scanning a column of margins acts on it. `passed` is three-way —
`True` / `False` / `None` — and `None` is not `False`: a criterion the
INSTALLED GATE does not evaluate still shows its measurement rather than
being scored against a fabricated zero.

Read that phrasing precisely, because "the campaign declared no
threshold" is the weaker claim it replaced and two of these rows falsify
it. The ruin ceiling and the neighbour-degradation band ARE declared in
the campaign's config; they carry `threshold=None` because the criterion
the driver installs never reads them — the ruin ceiling is opt-in and the
driver does not opt in, and the degradation band scores what FRACTION of
points stay inside it, never the worst point alone. Scoring either one
failed the panel on a stage the pipeline passed, which is the same defect
as the omissions below, pointing the other way.

**`strict` exists for the two comparisons that EXCLUDE their boundary.**
`total_net_profit > 0` and `baseline_net_profit > 0` are fixed terms no
campaign can configure away, so a run netting exactly 0.00 is rejected
and a panel drawing that line inclusively would print `cumple` beside a
rejection.

**And the whole restatement is CHECKED, not trusted.**
`backend/tests/test_reporting_gate_agreement.py` runs the real criterion
the driver installs and the panel's own tally over the same result and
asserts they agree, on both sides of every boundary. It exists because
all three panels shipped a wrong restatement: walk-forward omitted
`total_net_profit > 0`, sensitivity omitted `baseline_net_profit > 0`,
and Monte Carlo compared the real drawdown to `dd_p95` while
`default_monte_carlo_criterion` uses `dd_p90` — each rendering a green
page for a candidate the pipeline had rejected. The Monte Carlo page's
own panel is checked separately (`drawdown_verdict`), because that page
does not use the tally and disagreed with the gate on the p90 boundary
after the first correction.

**`emit_approval()` is the third sidecar writer**, and this section
listed only two. It renders the APPROVED_FOR_DEMO expediente from the
database (`python -m rtb.reporting approval`, entry point 4) and writes
its sidecar from the out-of-sample summary — the run that decided the
approval. `approved-for-demo` is a member of `PIPELINE_STAGES`.

**And the index now carries a PROVENANCE badge per run.**
`rtb.reports_root` classifies every report as `PROVENANCE_PIPELINE` or
`PROVENANCE_EXPLORATORY` (`classify_report()`, `read_report_provenance()`)
so a gated measurement is distinguishable at a glance from a hand-driven
one. The motivating measurement is recorded in that module: sixty-six
reports on one candidate, exactly one of them a pipeline stage. Quote the
badge when you relay an index — "hay 66 reportes" and "hay 1 medición
del pipeline" are different statements about the same directory.

**No metric sidecar is written for these three**, so their index rows
show dashes in the metric columns. Note the boundary precisely, because
the neighbouring case goes the OTHER way: an optimization grid DOES write
one now, from its selected point, since that point is a real measured
backtest and it is what advances to the next stage. A robustness stage
has no such point — five folds, a sweep, a distribution — so it lands
with the grid that selected NOTHING, which is the case that still writes
none. Dashes here are the honest reading: the report exists, and it is
not the kind of report those columns describe.

**The generated Monte Carlo report page remains aggregate-only; the React
dossier has the persisted fan chart.** `MonteCarloResult` carries percentile
ladders, not the simulation matrix, so the self-contained report must not
interpolate a cone from it. New evaluations separately persist the bounded
artifact derived during the original seeded run: observed realized balance,
p05/p10/p25/p50/p75/p90/p95, and 20–25 representative paths. The UI reads that
artifact without recomputation. Those paths are a deterministic sample, not
all simulations, and the series is balance by closed trade, not intratrade
equity. For the aggregate page, `observed_percentile_label` remains a LABEL:
215.10 against `p90 = 208` and `p95 = 241` is “past p90”, never a computed 92nd
percentile.

`SCORING_KINDS` exists for the sibling error. `GridSurface`'s
`selectable_count` / `discarded_count` count points whose `score is
None`, which means "the objective rejected it" for an optimization grid
and means nothing at all for a walk-forward set — a healthy five-fold run
read "0 seleccionables / Descartados: 5". Those counts are now `None` for
a non-scoring kind, never `0`: a not-applicable count rendered as zero is
a false statement.

**The cross-check now runs from the MCP surface too, and the reason it
did not is worth carrying because the recorded reason was WRONG.** It was
filed as "the kernel version never reaches that root", implying a server
flag had to carry it. The version is a property of the DESIGN, not of the
server — it is read from that workspace's own copied
`Include/RTB/StrategyContext.mqh`, which is what the `.ex5` was actually
built against — so no flag could ever have supplied it correctly.
`make_real_diagnostic_fn` derives `design_root` from the `.ex5` path it
is already given and reads the version itself, through the public
`read_workspace_kernel_version()` alias. That alias is the ONE caller
allowed to read the version without first proving the kernel is the
audited one, and its docstring says why: an unverified version there can
only cost the cross-check (`parse_diagnostic_log` refuses and the report
declares it unavailable), never produce a wrong verdict.

**The FIFO limitation under hedging is now DETECTED rather than merely
disclosed.** A tester report carries no MT5 position id, so pairing
attributes each close to the OLDEST leg on its `(symbol, side)`; with two
same-side legs open, a close targeting the newer one lands on the older
and the trade shows the wrong entry price, time and duration.
*Resolving* that still needs data the report does not have. *Detecting*
it does not, so `count_concurrent_same_side()` counts the closes that
happened with more than one leg open on their own side, and the report
declares them (`IntegrityReport.concurrent_same_side_closes`). Zero is a
real guarantee, not an absence of evidence: with one leg per side, FIFO
and a position-targeted close cannot disagree.

Note what this deliberately does NOT do: widen `pairing_ok`.
`rtb.robustness.input` refuses to build a Monte Carlo input when that
flag is `False`, so flipping it in more cases would make the Monte Carlo
gate reject runs it accepts today — changing verdicts on already-recorded
data in order to report a presentation caveat. The detection lives in
`rtb.reporting`, which no gate consumes.

It counts remaining VOLUME, not legs, because `pair_deals()` does. A
partial close leaves its leg in the matcher's queue; a leg counter drops
it and then sees one candidate where the matcher still sees two — an
under-count, which for this number is the dangerous direction. `open 1.0
/ close 0.5 / open 1.0 / close 0.5` is the sequence that proves it.

**A finding counted by `has_findings` must be rendered on BOTH surfaces.**
This field shipped folded into `IntegrityReport.has_findings` and printed
by the CLI while the page's JS never read it, so a run whose only issue
was an overlap showed the clean panel and the terminal showed a warning —
for the same run. `TestThePageAndTheTerminalAgree` now pins that every
field `has_findings` counts is named in the page source, and pins its own
list against `has_findings`'s source so the check cannot silently narrow.
Add a finding to one surface and you owe it to the other.

**The report is served by this project, not by the harness.** The CLI
block prints TWO links and both matter:

- the `file://` path — the report as it exists on this machine. It opens
  with no server and no network, and still shows the same numbers in a
  year;
- the `http://…/reports/<candidate>/<stage>-<stamp>.html` URL — the same
  file through a running `python -m rtb.api`. That is the one an operator
  can send to someone else, and `GET /reports/index.html` lists every
  report generated so far, grouped by candidate.

Relay both. Do NOT publish reports as Claude artifacts as a matter of
course: the operator asked for a surface that belongs to this program,
and the `Artifact` tool is the harness's, not the library's. Publish one
only when the operator explicitly asks for a link they can open outside
this machine without running the API.

The program still cannot mint a `claude.ai` URL — there is no API to call
for that. Do not invent one and never fabricate a link.

**The index now carries four headline numbers per run, and they come
from a SIDECAR.** Profit factor, max drawdown %, stagnation days and
trade count sit in `<stem>.metrics.json` beside each report, written by
`ReportWriter.emit_backtest()` and read back by BOTH directory scanners
through `rtb.reports_root.read_report_metrics()` — the same leaf that
already owns the root path and the filename contract, for the same
reason (`rtb.api` may not import `rtb.reporting`, so a second reader
would be a second contract). The numbers are COPIED from
`PerformanceSummary`, never recomputed.

**A GRID PAGE'S SIDECAR IS ITS SELECTED POINT'S, and the rule it
replaced is worth recording because it was a deferral dressed as a
principle.** This section used to say a structure of backtests writes no
sidecar, "since it has no single profit factor and picking a point's
would be a fabricated number on the surface strategies are judged from".
The first clause is true and the conclusion skipped a step, which the
operator caught by looking at a real index: the optimization row showed
five dashes, and they asked why the results of the point that was
SELECTED were not there.

They were right. A grid does produce one thing — the point it chose —
that point is a real measured backtest, and it is what advances to every
later stage. What makes a number fabricated is standing for something it
did not measure, not being one of many; the row's stage column says
`optimization` and the index states once what an optimization row's
metrics are. So `emit_grid()` now writes a sidecar from
`GridSummary.selected_point`, and the two rows an operator most wants to
compare — the base's in-sample run and the winner — finally sit adjacent
with comparable numbers.

A structure that selected NOTHING still writes none, and now for the
reason rather than by convention: there is no chosen point for the
numbers to be about. So does a report written before 2026-08-04.

WHICHEVER OF THE FIVE THE POINT KEPT, and no more. An optimization whose
caller kept no per-point summary — which is what `python -m rtb.reporting
grid` produces from a serialised result — carries the trade count and the
return ratio and genuinely never measured the rest, so those stay `null`
and render as dashes. The orchestrator path keeps them
(`run_optimization(on_point_report=…)`), and `max_drawdown_percent` was
added to `builders._DETAIL_FIELDS` so that path fills all five: the point
result holds an ABSOLUTE drawdown, and turning it into a percentage needs
the account level, which lives only in the parsed report the observer
kept.

The columns are dropped PER CANDIDATE, not per row, and the difference
still shows up: a walk-forward or sensitivity page writes no sidecar at
all, so its row renders dashes while its neighbours render numbers. That
is the intended reading — the dash says "this row has no such number"
against a column its neighbours give meaning to. Dropping the columns for
the whole candidate because one row lacks them would hide real
measurements, which is strictly worse. Only a candidate where NOTHING
carries a metric loses the columns entirely.

Presence is "any of the four is non-null", never one nominated field.
`trade_count` looks like the natural signal — it is the only one
`PerformanceSummary` types non-optional — but that is a fact about what
the WRITER emits, not about what a READER finds: `read_report_metrics()`
drops unreadable keys one at a time, so a sidecar can legitimately yield
three good numbers and a null trade count.

**Two views the operator could not reach before, and one rule they
share.** The program could show ONE backtest. It could not show the
result of an OPTIMIZATION, and it could not compare a strategy against
its optimized self. Both now exist, both emit through the same
`ReportWriter` into the same tree and the same index, and both are
reachable without a driver via `python -m rtb.reporting` (root 4 above).

- **The optimization surface** (`rtb.reporting.surface`, rendered into
  the existing grid page). Points laid out on their own AXES instead of
  in measurement order, because the question a grid exists to answer is
  whether the winner sits on a ridge or on a lucky cell, and a ranked
  list cannot show a neighbourhood. Two axes give a matrix, one gives a
  strip, three or more give small multiples — capped at 12 panels, past
  which the layout is declared unavailable rather than silently
  truncated. Cells are coloured by NET, which every point has, and
  EXCLUSION is a second, separate mark: a point the objective set aside
  is hatched and outlined, never blanked. An earlier revision blanked
  them and erased 16 of the reference grid's 25 cells — the whole shape
  the section exists to reveal. The headline now carries the MEDIAN
  score and net and the SEARCH COUNT beside the maximum, because a best
  point is a maximum over a sample and rises with the number of draws.
  On the reference EURUSD D1 grid: best +155.30, median **−46.69**, 9 of
  25 profitable.
- **The comparison page** (`rtb.reporting.comparison`, page
  `comparison/`). All nineteen `PerformanceSummary` fields side by side
  with the delta, the two balance curves overlaid on ONE scale, the two
  per-trade distributions on ONE set of shared bins, and each side's
  sampling error. A test pins `METRIC_SPECS` against
  `dataclasses.fields(PerformanceSummary)`, so a field added upstream and
  forgotten cannot vanish from the page silently.

The shared rule is that **a delta has a DIRECTION and a SIZE, and the
page declares no winner.** Direction is declared per metric and never
inferred from a sign — more drawdown is worse, more stagnation is worse,
and a page painting every increase green states the opposite in the only
language a colour has. Size is reported twice, against the base value and
against the ACCOUNT (derived from `final_balance - net_profit`, a
measurement, in preference to any declared deposit): +92.45 on a 100 000
account over seven years is 0.09%. And nothing aggregates the per-metric
judgements into a verdict — on the reference run the "winner" more than
triples its return-on-drawdown ratio and its edge is still not
distinguishable from zero.

**Significance is now reported unprompted, on every backtest page and
both sides of a comparison** (`rtb.reporting.significance`). A hit rate
with no sampling error presents an estimate as a measurement: 66.9% over
130 trades and 66.9% over 13 are the same number and completely
different evidence. The block reports the payoff ratio, the breakeven
hit rate it demands, the margin, the standard error, the margin in
standard errors and the 95% Wald interval, and states the one
conclusion: **if the interval contains the breakeven rate, the edge is
indistinguishable from zero.**

Everything is computed on NET, for the reason `TradeExtremes` documents
at length. THE OPERATOR'S OWN WORKED EXAMPLE USED GROSS, and the
difference is worth knowing rather than papering over: 66.92% observed
against a 62.58% requirement, +1.05 standard errors, interval
[58.8%, 75.0%]. Those figures are reproduced exactly by
`TestTheOperatorsWorkedExample`, which is an independent check of the
ARITHMETIC and deliberately not an endorsement of the basis — the net
reading of the same run is 65.38% against 62.63%, +0.66 standard errors,
[57.2%, 73.6%]. Both cross. The conclusion is the same and the numbers
are not, so do not quote one set as the other.

**Costs are DECLARED, applied to slippage only, and always shown beside
the unadjusted figure** (`rtb.reporting.costs`). The tester already
charges the spread and the commission — measured at ~0.147 per trade on
~0.03 lots, which is exactly `2.5 x 2 orders x 0.03` — and
`PairedTrade.net` already carries both legs of the commission, so folding
the declared schedule into the per-trade cost would DOUBLE it.
`CostModel.commission_per_lot_per_order` and `declared_spread_pips` are
therefore disclosure only and nothing multiplies by either; a test pins
that by asserting a tenfold commission changes nothing. Slippage is
charged on both fills, scaled by each trade's own volume. On the
reference run 0.5 pips a side at 10 per pip per lot on 0.03 lots is 0.30
per trade, which consumes **25.8%** of the optimized run's +1.19 edge and
62.1% of the base's +0.50.

**Every generated page links back to the index**, with a RELATIVE
`../index.html` that resolves identically from disk and through
`rtb.api`. The comparison page additionally links to both reports it
compares; those URLs are computed by `ReportWriter.emit_comparison()`,
the only layer that knows where all three files landed, and passed into
the renderer as data so it stays pure. A report an operator cannot
navigate away from is a loose file.

**`stage` names the RUN, never the surface that launched it.** The MCP
launcher used to stamp every identity it built with a flat `"mcp"`, so a
smoke run and a semantic verification both landed as `mcp-<stamp>.html`
and the index's stage column could not tell apart the two things it
exists to tell apart. The adapters always knew — `stage="smoke"` /
`"diagnostic"` reached a log message and nothing else. The adapter is
now authoritative and the launcher declares nothing, because it hands
ONE identity to both adapters and any stage named there is wrong for at
least one of them. Same category error as the kernel version: a property
of the measurement, not of the server.

### A gate verdict and a measurement are separate facts

State them separately. A stage can fail its gate on healthy numbers, or
pass it on terrible ones. And note the envelope trap, which has already
caused one fabricated report: **every MCP tool payload carries `ok`, and
for a verdict-reporting tool `ok: true` means the TOOL RAN, not that the
gate passed.** `run_smoke` returns `{"ok": true, "status": "ok",
"passed": false, ...}` for a failing smoke. Branch on the named verdict
field (`passed`, `outcome`, `verdict`), never on `ok` or `status`, and
print the whole payload rather than a chosen subset — a summary printer
showing only preselected fields is how a misread survives.

### A VERIFICATION run is not a MEASUREMENT run

The third member of the same family, and the one that has actually
reached an operator as a false report (2026-08-04, campaign
`20260804-xauusd-m5-macd-rsi-001`). The two previous sections separate a
verdict from a number; this one separates a number from *the number the
operator asked for*.

**Every backtest a session runs belongs to exactly one of two classes,
and the reply must say which.**

- A **verification** run — `run_smoke`, `run_semantic`, and every
  diagnostic backtest behind them — exists to produce TELEMETRY that
  proves the design does what it claims. It runs over the MCP launcher's
  EVIDENCE WINDOW (`--from-date`/`--to-date`), which is chosen for
  iteration speed and evidence density and is bounded only by the
  requirement that it be DISJOINT from the campaign's OOS period. It is
  routinely a fraction of the in-sample and it is nobody's performance
  estimate.
- A **measurement** run exists to answer "is this strategy any good". It
  runs over the campaign's OWN declared window (`train_start_utc` ..
  `train_end_utc` for in-sample) at the operator's OWN declared capital.

The failure is not mislabelling — the window WAS stated. It is that a
`PerformanceSummary` table printed under a heading reads as the verdict
whatever the caption says, because that table is the artifact this
protocol mandates for exactly that purpose. **So do not print the
mandated metric table for a verification run at all.** Report what a
verification run is for: the gate outcome, the example verdicts, the
match counts, the structural violations. If a number from it is genuinely
useful (trade count, a skip rate the operator asked for), give that
number alone, in a sentence, never as the table.

Measured, on the same candidate and the same code, to show the size of
the gap: the 6-month evidence window reported PF 0.88 / net −2 813.54 /
DD 39.38% / stagnation 176 d; the real 2-year in-sample reported PF 0.91
/ net −8 661.87 / DD **9.63%** / stagnation **726 d**. Same strategy.
The drawdown moved by a factor of four and the stagnation by a factor of
four in the OTHER direction. Neither table is wrong; only one of them is
an answer.

**And the account is part of that gap.** `BacktestConfig.deposit`
defaults to **10 000** (`tester/pipeline.py`, `tester/backtest.py`) and
`rtb.flow.adapters` NEVER overrides it, so every smoke and diagnostic run
is on a 10 000 account no matter what the operator declared.
`StrategyDesign` has no `reference_capital` field at all — the one on
`StrategyRequest` (`flow/models.py`) is read by nothing downstream — so a
declared capital survives only as documentation in the campaign's
`spec_json`. With `fixed_cash_risk` sizing the lot, and therefore every
ABSOLUTE figure, is unaffected; every PERCENT is scaled by the ratio.
Pass `deposit=` explicitly on any measurement run and say what account
the percentages are against.

## A correction round is a change. Re-judge it before merging.

**Never merge a round of review fixes without judging the fixes
themselves.** This is not ceremony, and it is not a general principle
borrowed from somewhere — it was measured here, on 2026-08-05, across
five consecutive review rounds on one feature (the strategy attempt
memory and its deflated-Sharpe reporting).

**Four of the five rounds found a defect that the PREVIOUS round's
corrections had introduced.** Not a defect the corrections missed — one
they created. The pattern was consistent enough to name:

- Round 1 found a real leak. The fix for it introduced the same error
  inverted (a property answering `False` where it had answered wrong the
  other way).
- Round 3's fix over-corrected a predicate, so it stopped firing for the
  most expensive population it existed to catch.
- Round 4's fix moved a panel to a neutral colour and left its status dot
  on the critical one — the same defect one level down, inside the fix
  for it.
- Round 5 was the first to come back with no blocker. Severity had
  decayed from "leaks a measurement" to "prose is imprecise", which is
  what convergence looks like.

Two judges, blind to each other, agreed independently on the principal
finding in ALL FIVE rounds. That is the other half of why this rule is
worth its cost: the agreement rate says the findings were in the code,
not in one reviewer's imagination.

**The specific failure mode to watch for is a rule stated twice.** Three
of the five rounds turned up an explanation updated in one place and its
operative twin left stale — a section body corrected while its heading
and the taxative list below it still named the old predicate; a docstring
narrowed while the `CLAUDE.md` paragraph quoting it stayed absolute. When
you change a rule, grep for the name of the thing you changed AND the
name of what replaced it, across the whole file. Editing the passage you
happened to be reading is how the rule ends up meaning two things.

**A sixth round, on 2026-08-06, found the rule above being obeyed and
still failing — and the reason generalises. A HAND-WRITTEN ENUMERATION
IS A CLAIM, and a test full of them is a test that lies while passing.**
The fifth `SearchCostVerdict` state landed and, across two rounds, five
separate places kept saying "four": a module docstring, a sentence
deriving "two of the four produce no deflated figure" (three do), a
class named `TestTheFourStates`, a `cp1252` coverage loop whose comment
read `# Every state` above a four-entry tuple, and two prose copies of a
ten-entry pattern list that said four and then five. Each was corrected
by hand in the round that touched it, and each round's grep missed a
different one — because grep finds the WORD you thought of, and the
loop's omission was a missing tuple entry with no word to find.

The omitted entry was the state whose rendering code that very round had
ADDED, so the coverage guard was inverted with respect to its own
change. That is the tell: when a guard's enumeration is maintained
separately from the definition it guards, the newest case is the one it
misses, every time.

**So derive the enumeration, do not write it.**
`_ONE_REPORT_PER_VERDICT` in `test_reporting_search_cost.py` is the
shape: one reachable input per member, keyed BY the member, with
`set(mapping) == set(TheEnum)` asserted and a parametrized test proving
each input actually reaches the state it is filed under (without which
five keys can all resolve to one branch and the coverage loops exercise
it five times). Every exhaustive check then iterates the mapping.
Where deriving is impossible — a prose list in an assertion message, a
count in a docstring — **state no number at all** and point at the
definition. Both prose sites here now do that, and
`mcp/__main__.py`'s "roughly twenty" (a real 28) was deleted rather than
corrected, because a corrected hand-kept number is just a fresh one
waiting to drift.

## Which stages read M1 bars and which read real ticks

**MT5 tester `Model` is the whole distinction, and it is enforced rather
than conventional.** `TesterExecutionProfile.decisive_status` is
`PROFILE_ELIGIBLE` only when `model == 4`; `require_decisive()` refuses
anything else, and `rtb.tester.exploratory`'s receipt carries the
opposite assertion, `require_non_decisive()`. So "screening evidence" and
"approval evidence" are different types, not the same measurement run
with different care.

- **`Model=1` (1-minute OHLC)** replays from the terminal's M1 bar cache,
  `bases/<Server>/history/<Server>/<SYMBOL>/`. It is the default of
  `rtb.tester.backtest.run_backtest(model=1)`, which is what
  `TesterDeps.run_backtest_fn` defaults to.
- **`Model=4` (every tick based on real ticks)** replays from
  `bases/<Server>/ticks/<SYMBOL>/`. Decisive producers call
  `profile.require_professional_decisive()`; Model1 receipts cannot cross
  that boundary because `ExploratoryExecutionReceipt.require_decisive()`
  always raises.

| Stage | Model | Dispatcher |
|---|---|---|
| Smoke (`_step_compiled`) | 1 | `deps.run_backtest_fn` |
| MCP `run_smoke` / `run_semantic` | 1 | `rtb.flow.adapters` |
| Full in-sample (`_step_smoke_test_passed`) | 1 | `deps.run_backtest_fn` |
| Funnel exploration (whole grid) | 1 | `build_optimization_producer` → `run_funnel_selection` |
| Funnel robustness | 1 / none | sensitivity and classic walk-forward use M1; Monte Carlo resamples persisted deals |
| Funnel decisive revalidation (ordered shortlist) | **4** | `build_revalidation_producer`, stage `winner-revalidation` |
| Legacy true walk-forward (profiles without `execution_fidelity`) | **4** | `build_true_walk_forward_producer`, stage `WFO_SELECTION_MODEL4` |
| Sensitivity grid | 1 | `_measure_sensitivity` → `run_sensitivity` |
| Classic walk-forward folds | 1 | `_measure_walk_forward` → `run_walk_forward` |
| Monte Carlo | — | no backtest; resamples persisted deals |
| Funnel causality | **4** | supplied by the accepted `winner-revalidation` execution |
| Legacy causality | **4** | `build_causal_producer` |
| Final OOS | **4** | `build_final_oos_producer` |

**The funnel is the point of the split.** Exploration and robustness use
Model1 only to select and reject. Promotion freezes an ordered shortlist
of two (`promote_stable_diverse`, never the bare maximum). Model4 tests
the first member and only then the predeclared second; a pass supplies
both performance and causal evidence. Approval and OOS therefore always
rest on Model4 without charging every exploratory branch at Model4 cost.

This separation is structural. The exploratory receipt can never become
decisive, and migration 058 binds each decisive-revalidation row by foreign
key to a committed professional-stage attempt whose requested and observed
models are both 4.

Tick attestation uses evidence schema v2. Raw `flags` remain mandatory input and
fail closed when any bit falls outside `_ALLOWED_TICK_FLAG_MASK`, but flags are
deliberately excluded from the attested tick identity. MT5 can expose an opaque
service bit that Model4 omits while the price-bearing fields are identical; hashing
that transport metadata made equal market data appear different. The digest still
binds time, prices, and volumes. Validation and identity are separate guarantees.

The instrumented observer reports the design parameters AND, when the source passes
`run_static_checks()`, the five kernel-reserved inputs (`KERNEL_INPUT_TYPES`, equal to the
static contract, which then guarantees each is declared unconditionally with its type;
duplicates are not a static finding and fail MQL compilation instead). A statically
invalid source gets no kernel entries, so MCP mint keeps its
structured static rejection even though it instruments before that blocking check
(`rtb.flow.generation.observer_input_kinds`). Every input the dispatch
authority names must be observed with exactly its value; an observed kernel input the
authority does not name (an authored dispatch leaves it at the compiled default) is
accepted, and any other extra or missing key refuses. Before 2026-11-02 the observer
reported only the design parameters, so every attested Model4 dispatch of a linked
library reuse (whose authority adds the kernel inputs and target-owned magic) was
refused; mission `20261101-xauusd-h1-macd-rsi-003` spent one revalidation on it.
Previously compiled EX5s keep their old observer, and a minted candidate cannot be
recompiled into its frozen `code_sha256`: recovery is a NEW materialization and mint of a
fresh target design. Doubles are still serialized with `DoubleToString(value,17)`; MQL5
documents 0..16 digits, so a value needing more than 8 decimals may be observed rounded
and refused (pre-existing for design doubles; unverified natively; grid values are not
affected).

### What the funnel costs, measured on this machine (2026-08-27)

The campaign-15-equivalent sequential route was measured at about 43 hours.
Using the same observed windows and cost method, `funnel-v1` is about 7 hours
on the first-choice happy path. If the first shortlist member fails, the
predeclared second Model4 revalidation adds another full-window decisive run;
there is not yet enough operational calibration to publish an honest expected
average.

Do not copy a hand-maintained backtest count here. Derive dispatch breadth from
the active pipeline profile and the execution branches in `driver.py` and
`producers.py`. The authoritative current profile is
`config/pipeline-gbpjpy-h1-r2-breakout.json`; archived campaign profiles describe
their historical routes, not the current funnel.

## The production path (System A, end to end) — traps

The `IDEA -> APPROVED_FOR_DEMO` path was walked end to end for the first
time on 2026-07-30. Two of the defects it found were invisible to the
whole green suite AND to the gated live tests, for the same reason: two
well-tested halves had never been exercised TOGETHER.

**Historical boundary:** that walk predates migrations 033-035, so its captured
artifacts do not prove the newer profile-bound path. That limitation was
superseded on 2026-08-20: the current standard driver composes the complete
professional evidence chain. Preserve the 2026-07-30 walk below as defect history,
not as a description of current driver capability.
`backend/tests/test_production_path_integration.py` now walks it with
REAL wiring (real
`_bootstrap()`, real `RtbMcpServer.dispatch()`, real orchestrator to
`APPROVED_FOR_DEMO`), faking only the external boundaries. Its coverage
assertion is `set(results) == server.tool_names`, so EVERY tool the
research toolset registers must dispatch end to end — including the
declaration-only `compile`/`backtest`/`optimize`, asserted rather than
excluded. Do not "simplify" it by calling `rtb.flow.*` directly; going
through `dispatch()` is the whole point.

What that surfaced, and what an operator has to know:

- **`APPROVED_FOR_DEMO` used to be structurally unreachable for every
  minted candidate.** `mint_generated_candidate()` wrote
  `lineage_strategy_id = NULL`; `freeze_approved_package()` refuses NULL;
  and the column sits inside migration 002's candidate-immutability
  trigger, so it could never be backfilled. Each attempt reached the wall
  only after irreversibly spending the campaign's one write-once
  out-of-sample look. Fixed by writing `design.strategy_id` at INSERT —
  which also WOKE migration 014's `oos_results` provenance trigger, since
  that trigger is NULL-safe and had therefore never fired in production.
- **Research-mode `python -m rtb.mcp` connects to MT5 LAZILY, and must.**
  `MT5Connection.connect()` calls `mt5.initialize(path=...)`, which
  cold-starts `terminal64.exe`; `disconnect()` does not release it
  (measured: the PID survives disconnect + 15s). The tester launch guard
  tracks only PIDs `SubprocessRunner.run()` spawned, so it correctly
  refuses that terminal as FOREIGN — meaning an eager bootstrap connect
  made the server refuse its own `run_smoke`/`run_semantic`/
  `freeze_and_mint` tools, and orphaned a terminal that then blocked
  `python -m rtb.orchestrator` too. Research mode therefore BUILDS the
  connection without connecting; the three read handlers call
  `ensure_connected()`. `audit_readonly` keeps the eager connect, where
  the read tools are the entire surface. Residual, disclosed: invoking a
  read tool in research mode still attaches a session and re-creates the
  collision — now caller-initiated and warned, not unconditional.
- **Kill every `C:\MT5\*` terminal between runs.** Following from the
  above: any already-running terminal this process did not spawn makes
  the launch guard refuse, fail-closed, with no override. A leftover
  terminal is the single most common cause of a run that looks broken.
- **`write_project_file(relpath=...)` takes a BARE FILENAME.** Not
  `Experts/<name>.mq5` — write resolves under `design_root/Experts` while
  `list_project_files`/`read_project_file` resolve under `design_root`,
  so a directory component lands the bytes at `Experts/Experts/...`,
  where nothing reads them, and reports success. Any relpath carrying a
  directory component is now refused (both path flavours, so a Windows
  backslash cannot slip through). A generated project is one single
  statically-analysed translation unit; a subdirectory has no legitimate
  use.
- **The research-mode launcher REQUIRES `--campaign-id`, and the
  evidence window must be DISJOINT from that campaign's OOS period.**
  `[oos_start_utc, oos_end_utc]` is closed and checked at startup;
  overlap is refused. Disjointness is required, containment in the
  in-sample period is not — a window entirely before `train_start` or
  after `oos_end` leaks nothing, and refusing it would be an outage
  rather than caution. The reason is not the `oos_results` row (that is
  already write-once) but the INFORMATION: without this, every
  `run_smoke`/`run_semantic` iteration could show OOS behaviour to
  whoever is authoring the strategy, before the campaign's single
  sanctioned look was ever spent. Every design-keyed tool
  (`list`/`read`/`write_project_file`, `compile_project`,
  `run_static_checks`, `run_smoke`, `run_semantic`, `freeze_and_mint`)
  additionally refuses a design whose own `strategy_designs.campaign_id`
  is not the bound campaign's — the check is SERVER-SIDE, no tool's input
  contract widened. `check_prior_attempts` is deliberately out of scope:
  it is keyed by structural fingerprint and spans every campaign on
  purpose.
- **One campaign = one parameter family.** The campaign robustness config
  (`campaign_robustness_configs`, migration 013) bundles the
  `walk_forward`/`sensitivity`/`monte_carlo`/`optimization` JSONs, and
  `OptimizationConfig.axes` — the parameter grid itself — is inside it.
  The row is write-once per campaign and never amendable
  (`docs/NON-GOALS.md` entry 6), so the first pin fixes which parameters
  that campaign can ever search. It can now be DECLARED at campaign
  creation (`CampaignRepository.create(robustness_config=...)`, exposed as
  `POST /campaigns` — the first production caller `create()` ever had;
  every campaign route before it was a GET) instead of being pinned by
  whichever candidate happened to drive first. That does not make it
  amendable: what changed is that the operator chooses knowingly and up
  front instead of discovering afterwards that a pin happened. A campaign
  pinned to an unusable config is recovered by creating a NEW campaign,
  and by nothing else.
- **A wholly unselectable candidate now reaches `CANDIDATE_REJECTED`.**
  `AllPointsUnprofitableError` (a subclass of `NoSelectablePointError`,
  so every existing catcher keeps working) splits a losing VERDICT —
  every grid point at `net_profit <= 0`, which the factory genuinely
  measured — from missing evidence (degenerate drawdown, insufficient
  trades, non-finite score), which stays INCONCLUSIVE. Before it, a
  definitively unselectable candidate sat at `BACKTESTED` forever under
  unattended operation. A MIXED grid stays INCONCLUSIVE; the trades floor
  in the predicate is load-bearing, since a zero-trade point reports
  `net_profit == 0.0` and would otherwise read as unanimous failure.
- **Every MCP tool payload carries a uniform `ok` boolean.** Strictly
  additive — every existing `status` value is preserved verbatim, and
  `"error"` was always a reliable failure marker, so no failure was ever
  readable as a success. It exists because `status` carried five
  unrelated vocabularies: a consumer testing `status == "ok"` reads
  `register_strategy_design`'s SUCCESSFUL `"DRAFTED"` as a failure.
  Branch on `ok`. Note `freeze_and_mint`'s `"rejected"` is `ok: false`
  (nothing was minted), while a diagnostic reporter returning a NEGATIVE
  verdict is `ok: true` (producing a verdict is what it exists to do).
