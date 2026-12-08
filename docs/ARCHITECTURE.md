# Architecture

For the full professional campaign and pipeline, start with the
[single-view diagram](diagrams/campaign-complete.html), then follow the
[visual atlas](diagrams/pipeline-atlas.html) and the
[interactive module and gate explorer](diagrams/pipeline-explorer.html). The
[overview](diagrams/strategy-journey.html) and
[intermediate view](diagrams/strategy-journey-detailed.html) remain available
for a faster introduction. Each Archify workflow HTML (unlike `pipeline-atlas.html`
and `pipeline-explorer.html`) has an editable `.workflow.json` source beside it.

## Two-system model

RTB-MT5 is greenfield and built around two systems that share MT5 as
their single source of truth for account, history, and market data, but
never share write access to trading.

### System A — automatic research factory

Research pipeline: `IDEA -> ... -> terminal verdict`. Runs strategy
compilation, backtesting, and optimization against `research`-mode
terminals. Never touches a demo or real account. **Built (Phases 2-9):**
the Strategy Tester runner (`rtb.tester`), the campaign state machine
with a **structural out-of-sample (OOS) write-once lock** (once OOS
results are recorded for a campaign, they cannot be silently overwritten/
re-run — Phase 4), walk-forward/sensitivity/Monte-Carlo robustness
engines (Phase 5), approved-package freezing (Phase 6), and the
single-candidate orchestrator driver + in-sample optimization engine +
compile/smoke front (Phase 9). The driver
(`rtb.orchestrator.driver.run_candidate_pipeline()`) re-reads a
candidate's persisted `state` each iteration and drives it through the
  existing gate chain, so persisted state *is* the resume marker. The standard
  driver composes every profile-bound professional producer through the final
  approval gate; see "Professional evidence composition" below.

The **generation front (`IDEA -> GENERATED`)** is now BUILT too — the
**RTB-Flow** generation front (SDD change `rtb-flow-generation-front`,
package `rtb.flow`): a typed strategy contract + validator, an audited
MQL5 kernel (under `backend/mql5/`, outside `src/rtb`), a scaffolding +
bounded generate→compile→static→smoke→semantic loop, semantic
verification by diagnostic-log replay, the `strategy_designs` table
(migration 015) + a sanctioned minting writer, and a research-mode MCP
tool surface (`rtb.mcp.authoring`/`rtb.mcp.verification`) an operator
drives to author MQL5, verify it, and `freeze_and_mint` it into a
`GENERATED` candidate. Codegen is **Model A**: any compatible terminal/TUI
LLM client drives the MCP tools; this codebase validates and executes the server-side steps, and the real
MetaEditor/backtest operations remain gated. So a design can now go
from `IDEA` all the way to an honest terminal classification.

The P3 typed-design runner closes the deterministic handoff after authoring.
`run_autonomous_design_pipeline()` starts from a caller-supplied, validated
`StrategyDesign`, runs bounded generation, verifies and mints through the
authoritative writer, then hands the resulting candidate to the same driver
above. It re-reads persisted design/candidate state on resume and uses an
atomic, design-scoped handoff claim so concurrent invocations create at most
one candidate and one active dispatch. It does not interpret natural language,
select a provider/model, or expose an autonomous CLI.
The public candidate CLI remains a separate one-candidate composition root.

#### Two composition properties of the research-mode MCP launcher

Both were established by driving the production path rather than by
reading the code, and both are structural rather than stylistic:

1. **The MT5 IPC connection is LAZY for `research` mode only.**
   `MT5Connection.connect()` calls `mt5.initialize(path=...)`, which
   cold-starts `terminal64.exe`, and `disconnect()` does not stop it. The
   tester launch guard (`rtb.tester.process`) tracks only PIDs its own
   runner spawned, so a terminal started inside the MetaTrader5 C
   extension is correctly FOREIGN and every tester launch refuses it
   fail-closed. An eager bootstrap connect therefore made the server
   refuse its own `run_smoke`/`run_semantic`/`freeze_and_mint` tools.
   Research mode now BUILDS the connection without connecting; the three
   read handlers call `MT5Connection.ensure_connected()`.
   `audit_readonly` keeps the EAGER connect, because there the read tools
   are the entire surface. The guard is deliberately not weakened to
   accommodate this — registering the MT5-launched PID as our own would
   turn a fast refusal into a timeout.
2. **A research-mode server is bound to at most one campaign.**
   Binding values come from the flags or `config/active-research.json`;
   a research server with all binding values omitted starts unbound for
   mission preparation only, and `bind_campaign` binds it later.
   `--campaign-id` is REFUSED for `audit_readonly`. The launcher refuses at startup when the declared
   evidence window overlaps that campaign's closed
   `[oos_start_utc, oos_end_utc]` interval, and every design-keyed tool
   refuses a design whose own `strategy_designs.campaign_id` is not the
   bound one. This closes an INFORMATION channel the storage lock cannot
   reach: the write-once OOS lock protects the `oos_results` row, not
   what the design-iteration loop shows the author before the campaign's
   single sanctioned look is spent.

**Tick-data pinning is now BUILT** (SDD change
`campaign-tick-data-pinning`, migration 020): `rtb.tester.tickdata`
content-addresses the price-cache files a declared terminal data
directory holds for a symbol (a deterministic, canonical JSON snapshot
+ sha256), and `CampaignTickDatasetRepository.put_once()` pins it
write-once per `(campaign, symbol)` — the same write-once-per-campaign
shape `campaign_robustness_configs` (migration 013) already established.
This is an ATTESTATION, not a lock: it proves the bytes a campaign
replays against are the bytes it started with, or it refuses; it cannot
stop MT5 from re-downloading or revising its own price caches, and
nothing here makes the underlying `bases/` tree immutable. The driver
requires `tick_pin_terminal_dir: Path`, and the CLI requires
`--tick-pin-terminal-dir`; there is no ambient or omitted-source path.
The first declared drive still self-certifies the canonical dataset for
its `(campaign, symbol)` pair, and every later drive must match it.

**The gated real-terminal E2E runs are no longer deferred.** The original eight
`mt5live`/`real_terminal` tests run green against real terminals, and on
2026-07-30 the whole `IDEA -> APPROVED_FOR_DEMO` path was driven end to
end for the first time — which found, and closed, two defects that made
the terminal state structurally unreachable in production (see
`docs/archive/roadmap-history.md`, "The production path, walked end to end"). Those tests
remain GATED by default because they need a real MT5 install; gated and
unexecuted are different words. RTB-Flow is COMPLETE (Slices 1-5,
including the generation-memory anti-repetition fingerprint). That 2026-07-30
walk predates migrations 033-035: it is valid historical integration evidence,
not proof that the current standard driver produces the newer profile-bound
professional evidence required for approval.

A ninth gated test starts with an absent design and exercises the complete
autonomous service against a real research terminal. Its success criterion is
an honest business terminal result (`APPROVED_FOR_DEMO` or
`CANDIDATE_REJECTED`), not finding a profitable strategy. It remains excluded
from default pytest and requires explicit environment opt-in.

A separate program-level coverage gap survives: hedged,
simultaneously-opposing position classification in `rtb.analytics.pairing`
has fake-only coverage, because the hedging demo account has zero trades
and this codebase structurally cannot open any. See
`docs/archive/roadmap-history.md`, "Standing follow-ups".

### System B — user-controlled demo/real trading

A human reviews strategies that reached `APPROVED_FOR_DEMO` and runs
them on demo or real accounts. This codebase provides **on-demand
audits** only (read-only inspection of account/history/market state via
`audit_readonly`-mode terminals) — it is not an always-on monitoring
loop and does not auto-deploy or auto-trade. **Built:** the on-demand
audit tooling (`rtb.audit`, Phase 7) yielding a fail-closed
PASS/FAIL/BLOCKED verdict against the frozen research envelope, and
**immutable frozen packages** (a promoted strategy's exact code/config is
frozen, checksummed, and never mutated in place — `rtb.campaign.manifest`
+ the write-once `approved_packages` table, Phase 6). The audit is
library-triggered (`run_audit()`) and via the Phase-8a web API
(`POST /audits/run`). A dedicated MCP audit tool is **DECIDED AGAINST**
— see "Why System B's audit is not an MCP tool" below.

#### Why System B's audit is not an MCP tool

This was carried as "deferred" from Phase 7 until 2026-07-28, when the
MCP stdio launcher (`python -m rtb.mcp`) landed and made the question
answerable with real data. It is now a decision, not a backlog item.

The original objection — an MCP audit tool would be unreachable, since
nothing launched `RtbMcpServer` — no longer applies. Three constraints
still do; the former event-loop objection is recorded separately because
the transport architecture has since changed:

1. **The serialization does not cross processes.** `POST /audits/run`
   guards its whole connect → `run_audit()` → disconnect section with
   `_MT5_EXECUTION_LOCK`, a `threading.Lock`, because the MT5 IPC channel
   is a single shared resource. An MCP audit tool would live in the
   launcher process and could not participate in that lock, so two audits
   against the same terminal could interleave — the exact race the lock
   was added to close.
2. **It would mean two processes writing `audit_results`.** Phase 7's
   archive report already flags this: migration 009's `one_per_id`
   trigger is deterministic "in the current single-connection reality",
   and distributed audit recording "may need revision". That is a schema
   question, not a tool addition.
3. **The old event-loop objection is CLOSED, not a current reason.**
   MCP SDK calls now send synchronous `dispatch()` through
   `asyncio.to_thread` and serialize each server's terminal/SQLite
   connection. An audit would no longer freeze the loop merely because
   its implementation is synchronous. That change does not provide the
   cross-process lock in (1), repair the multi-writer question in (2),
   or grant the capability in (4).
4. **It would be the first non-read capability on `audit_readonly`,**
   requiring a `terminal-permissions` spec delta: that spec's scenario
   "darwinex_demo has only read tools" is asserted by an EXACT set
   equality in `test_mcp_server.py`, so the tool cannot be added without
   a spec change — which is the intended friction, not an obstacle to
   route around.

Meanwhile the operator surface already exists and is hardened across ten
fix rounds: the endpoint above, plus the React shell over it.

### Professional operator surface

React now supplies one operator path without becoming a second author:

```text
guided campaign -> next-start binding -> in-session MCP bind_campaign
-> MCP author/verify/mint -> readiness -> durable drive -> terminal verdict
-> [only with complete professional evidence] confined export -> manual demo -> audit
```

The backend remains authoritative for campaign validation and returns the
creation schema used by React. React/HTTP binding changes only
`config/active-research.json`, the next-start binding; an open research MCP
session switches immediately through its own `bind_campaign` tool and confirms
the binding. React never authors. It only reads persisted request checkpoints,
ambiguities, evidence, and lineage. In this interactive flow, any compatible
terminal/TUI LLM submits and advances typed requests, then performs authoring,
compile, static/smoke/semantic verification, and minting through MCP.
`AUTOMATIC` means that external agent continues until a durable stop; `STAGED`
means it pauses after each committed checkpoint. The server never sequences
those calls. `run_autonomous_design_pipeline()` begins from an already-typed
design and is not an LLM authoring surface. Only the generic MCP tools named
`compile`/`backtest`/`optimize` are declaration-only; the specific authoring
verification tools execute real gated work. React reads their evidence but does
not reimplement them.

The API closed mutation policy includes POST
`/candidates/{candidate_id}/tick-divergences/{incident_id}/decision`. It requires
scoped bearer-principal authentication and records an audited `continue` or
`reject` only; it does not drive, rerun, or alter the committed attempt. There is no PUT/PATCH/DELETE surface. Drive/export accept closed
arguments and launch existing composition roots; `rtb.api` still cannot import
`rtb.tester`, does not run pipeline logic inside a request, and never installs a
bundle or operates a terminal.

#### Pre-Model4 screening checkpoint

Campaign creation may explicitly opt into a pre-Model4 checkpoint; it is off by default. The persisted order is full in-sample M1, selected optimization point, M1 sensitivity/classic walk-forward/Monte Carlo, then the scoped bearer-principal-authenticated operator `continue` or `reject`. This replay is idempotent: a subsequent authorized drive reuses persisted robustness evidence rather than rerunning it. `continue` only permits the frozen Model4 shortlist; `reject` dispatches no Model4 run and creates no calibration row. M1 supports selection or discard and never approval. Calibration is global by `policy_sha256`; it compares M1 with Model4 subject to current-swap drift and exposes rates only when the backend has sufficient evidence.

#### Professional evidence composition

The standard `rtb.orchestrator.driver.run_candidate_pipeline()` composition
writes the complete profile-bound evidence set. Under the closed `funnel-v1`
policy, Model1 exploration freezes an ordered shortlist (up to the policy's two
members) during optimization, before pre-OOS robustness runs on Model1. Model4
revalidates the first member and tries the predeclared next one only after a
failure; the accepted revalidation supplies causal evidence in the
same execution. If neither passes, the candidate is rejected without OOS. Final
OOS and approval remain Model4. Canonical receipts, every attempted shortlist
member, final OOS binding, approval-summary lineage, and package freezing remain
in the persisted search-cost and evidence chain. The
API and CLI require a valid evidence authority before professional mutation or
process spawn. Personal mode creates and reloads a per-Windows-user
DPAPI-protected authority automatically; `RTB_PROFESSIONAL_EVIDENCE_KEY` is an
optional externally managed signer. A new profile-bound campaign can therefore
reach `APPROVED_FOR_DEMO` through the normal production path when every gate
passes.
For a claimed staged dispatch with no authenticated outcome, receipt, or matching
professional attempt, `SEALED` recovery is impossible because there is nothing
to authenticate. The append-only recovery is `ABANDONED`: exact process-death
and no-report proof is signed, and the recovery plus its next-ordinal replacement
dispatch are committed atomically. The original dispatch, claim, and search-cost
charge remain immutable.
Maintainers invoke that transaction only while the API is offline with
`python -m rtb.orchestrator.staged_recovery --db <db> --candidate-id <public-id>
--dispatch-id <dispatch-id> --failed-job-id <job-id> --authorize-abandon --json`.
Modern recovery requires the bound failed `staged_execution` job; legacy uses
`python -m rtb.orchestrator.staged_recovery --db <db> --candidate-id <public-id>
--dispatch-id <dispatch-id> --registry <registry> --terminal-id <id>
--config <pipeline> --authorize-abandon --json`. It requires migration 48 and a
post-claim reboot; both paths authenticate the pipeline root and require
process/report absence, exact scope, and zero OOS.
Missing, malformed, or substituted evidence remains a fail-closed refusal or
`INCONCLUSIVE` projection with no invented proof. Historical campaigns created
before migration 033 retain only the explicitly implemented legacy
compatibility behavior.

The fidelity boundary is structural rather than conventional.
`ExploratoryExecutionReceipt.require_decisive()` always raises, while migration
058 requires each `decisive_revalidation_attempts.professional_attempt_id` to
reference a committed `professional_stage_attempts` row whose requested and
observed models are both 4. `rtb.fidelity` accepts only its exact canonical
`funnel-v1` policy; the Model assignments, shortlist width, and calibration
threshold are not tunable profile values.

**Closed-bar market divergence workflow.** A valid market divergence is handled
only for `evaluate_on=closed_bar`: if conservative analysis finds no potentially
exposed operation records, the incident is recorded/notified and automatically
continues. If it finds potentially exposed records, the driver pauses for an
audited operator `continue` or `reject`; a later sanctioned drive resumes the
exact committed attempt without rerunning it. “Potentially exposed” is a
conservative upper bound, not proof that a result changed. Its non-OOS weights
are fractions of net profit, gross profit, and gross loss—not operation counts.
Invalid or incomplete divergence evidence remains a hard block, and
`evaluate_on=tick` remains strict rather than becoming deferrable. While a final
OOS decision is pending, the server hides performance derivations to preserve the
write-once look; CandidateDetail shows the incident and decision surface without
those values.

Tick attestation uses schema v2. It validates raw `flags` fail-closed against
`_ALLOWED_TICK_FLAG_MASK` but excludes flags from the identity digest. MT5 can
report an opaque service bit that Model4 omits while all price-bearing fields
are identical; binding that transport metadata would create false dataset
drift. Time, price, and volume fields remain canonical identity inputs, so this
separates input validation from the market-data identity rather than weakening
either guarantee.

There are exactly six backend `__main__.py` composition roots: `rtb.api`,
`rtb.approved`, `rtb.doctor`, `rtb.mcp`, `rtb.orchestrator`, and `rtb.reporting`.
`rtb.doctor` owns readiness diagnosis and exclusive tester-profile capture. Its
professional capture service derives evaluation windows, streams real `CopyTicksRange`
observations through the owned MT5 lease, builds the canonical v2 manifest, and persists
the immutable profile. `python -m rtb.doctor --prepare-professional-profile` is the
profile-only preparation route: it creates no campaign. The existing combined capture path
remains compatible; for an unattended mission, `authorize_unattended_mission` is the sole
campaign writer. Doctor, repository selection, campaign creation, and the driver reuse one
professional acceptance verifier; manual dataset declarations remain non-professional. The
dev launcher and React/Vite remain process launchers outside that root count.

### Unattended mission production integration

The supported path is **prepare professional profile → preview/authorize one campaign →
bind → author/verify/mint → pull `PIPELINE_ADMITTED` → mission-bound drive → submit native
evidence → read progress**. Preview is read-only. Authorization is content-bound and
atomically persists the one campaign, immutable request, and mission authority; workspace
creation remains a later external effect.

| Concern | Architectural rule |
|---|---|
| Budget | Authorization may freeze explicit Model1, Model4 revalidation, true-walk-forward Model4, final-OOS, drive-admission, global transient-retry, and elapsed-wall-clock limits. Opted-in funnel true walk-forward requires `true_walk_forward_model4_dispatches` covering `n_windows * (shortlist size + 1)`; insufficient or unavailable budget pauses before OOS with `true-walk-forward-budget-unavailable`. Reservations are durable pre-dispatch consumption shared by MCP authoring and the native driver; they survive restart/concurrency and uncertain work is never released. |
| Replay | Reservation replay is not execution replay. External authoring/driver dispatch refuses it unless a higher-level operation returns its own committed durable result. |
| Drive | Mission-bound admission commits the job binding, final-OOS intent, and admission budget before launch. FINAL_OOS is native-driver authority, not a coordinator action, so reconciliation ignores it while preserving coordinator-effect uncertainty handling. |
| Outcome | Callers submit exact evidence digests, never verdict strings. `get_unattended_mission_progress` exposes the digest only after the exact mission-bound native job reaches `succeeded`, `failed`, `refused`, or `lost`; queued/running jobs cannot generate or submit one. Native candidate, job, and OOS facts determine `REJECTED`, `INSUFFICIENT_EVIDENCE`, `NEEDS_DECISION`, or `APPROVED`. |
| Compatibility | Missionless paths remain compatible and unbounded; historical missions without `execution_budget` are not retroactively bounded. |

This integration introduces no live-trading or order-mutation capability.

Operator jobs are durable and exclusive by active terminal, campaign, and
candidate. On Windows the payload is created suspended, assigned to a
machine-wide named Job Object configured kill-on-close, given an explicit
stdout/stderr handle allowlist, and only then resumed. Before assignment, the
empty Job is associated with a dedicated IO completion port. Each
`NEW_PROCESS` event retains a handle after verifying identity and Job
membership; handles are observation-only and a discovered PID is never a
signalling authority.

Job accounting `ActiveProcesses == 0` is the authoritative empty-tree
condition. The supervisor then drains ready completion messages, records a
missing `ACTIVE_PROCESS_ZERO` notification as a telemetry gap, checks exit
codes for the full observed tree against an owner-specific termination token,
and verifies coverage with lifetime `TotalProcesses` accounting. With complete
coverage, a token on any member means termination affected the tree and the
durable job becomes `lost`. Complete
coverage without a token proves a no-effect natural race and preserves the root
outcome. When termination was invoked, missing events/handles, PID reuse, and
accounting mismatch make its effect indeterminate and fail closed to `lost`.
Without a termination invocation, natural completion remains natural even when
observation telemetry is incomplete. Neither a successful `TerminateJobObject`
call nor the root exit code alone is evidence. Image-name kill remains
forbidden.

Migration 031 introduced `operator_jobs`; migration 032 added persisted owner
identity and conflict-tolerant triggers. It preserves overlapping active v31
rows so upgrades can finish, but those rows block new overlapping admission.
The existing `rtb.api` root provides explicit offline recovery. Recovery proves
a reboot boundary and absence of the legacy tree, verifies the prepared
`user_version` and canonical schema hash again inside `BEGIN EXCLUSIVE`, and
preserves prior evidence. It rechecks link count after mutex/inventory, before
connect, and inside the exclusive transaction before DDL. Inode identity safely
unifies the machine-wide mutex, while SQLite WAL/SHM filenames still depend on
the opened path. A hard link may race between filesystem checks, so observed
aliases are refused and rolled back rather than claiming sidecars are
structurally impossible.

**Reopen condition:** System B needing an operator surface the web API
genuinely cannot serve. Revisit it then TOGETHER with (2)'s schema
question and (1)'s cross-process serialization — never as a standalone
"just add the tool".

### MT5 as single source of truth

Both systems read from MT5 terminals directly (`MetaTrader5` package,
`mt5.initialize(path)`). There is no separate mirrored database of live
account/market state — reads go to the terminal itself. Persistence for
research artifacts is the SQLite store `rtb.storage` (Phase 3+, stdlib
`sqlite3` only — WAL, foreign keys, append-only migration history,
with its live version derived by `rtb.storage.schema.latest_version()`). The
executable migration authority is the
append-only `schema.MIGRATIONS` tuple in `backend/src/rtb/storage/schema.py`;
`docs/archive/roadmap-history.md` keeps the historical migration narrative. Deal
analytics remain deterministic in
`rtb.analytics`. It persists research artifacts (strategies, candidates,
backtests, robustness evidence, approved packages, audit results), never
a mirror of live terminal state.

### Persisted Monte Carlo visualization evidence

Migration 030 adds the STRICT, one-to-one
`monte_carlo_visualization_artifacts` table beside
`monte_carlo_results`. During the original seeded evaluation,
`run_monte_carlo_with_visualization()` derives a versioned compact
artifact from the SAME simulation matrix as the unchanged aggregate
result: observed realized balance, p05/p10/p25/p50/p75/p90/p95 curves,
and 20–25 representative paths selected deterministically by final-balance
rank with simulation index as the tie-breaker. Visualization refuses
fewer than 20 simulations before allocating the matrix; 20–24 simulations
store one path per simulation and larger runs store 25. Trade-slot zero is the
starting balance; dropout slots remain flat and are never compressed.

The artifact is immutable, hash-bound to canonical input/config bytes,
and bounded to 4,096 axis points, at most 25 representative paths, 135,168
numeric points, and 2 MiB canonical UTF-8 JSON. Result, artifact, and
state transitions commit atomically. Migration 030 is additive and has
NO legacy backfill: older rows remain valid and report
`legacy_absent` while their aggregate Monte Carlo ladder stays visible.

`GET /candidates/{candidate_id}/monte-carlo-visualization` is a
candidate-bound SELECT-only projection. It returns persisted supported
bytes or a typed `legacy_absent`, `malformed`, or `unsupported` outcome;
it never invokes the robustness engine, repairs evidence, writes, or
recomputes curves. The React dossier validates the same bounds before
rendering a responsive accessible fan chart and textual tables. Missing
values are not interpolated, and representative paths are not an equity
cone. This path is covered by deterministic computation, SQLite,
FastAPI TestClient, and Vitest/jsdom tests; no live-MT5 execution was
required or claimed for this visualization-only addition.

### Search-cost observability

The individual report computes one `SearchCostReport`; its HTML/terminal view
and `.metrics.json` sidecar receive that same value. The sidecar stores trial
count, per-trade Sharpe, undeflated confidence, selection bar, Deflated Sharpe
confidence, verdict, and approximation/status flags separately from headline
metrics and provenance. Writers do not query attempt history or infer breadth
after emission.

`rtb.reports_root` is the shared reader for the generated index and
`GET /reports`. It validates fields independently and fails soft: legacy,
unreadable, or malformed search cost does not hide a valid report. The UI
requires the complete paired claim—trial count, undeflated and deflated
confidence, and approximation caveat—before presenting the correction.

`user_version` alone says which migrations a database CLAIMS to have
traversed, not which bytes actually ran against it. Migration 019 (audit
finding R2-C7) therefore adds a write-once `schema_migrations` ledger
recording each migration's script and canonical-schema hashes, written
inside the same transaction as the migration it attests, so the two
cannot diverge. Databases predating it adopt by schema equivalence —
which proves the schema matches what this codebase would produce, and
proves nothing about execution history; the ledger's CHECK constraints
enforce that distinction structurally rather than asserting it in a
comment. `rtb.storage.attestation.verify_migration_attestation()` is the
explicit audit call and is never reached from `db.connect()`.
Migration 028 extends that model to a superseding DDL recipe: historical
script bytes remain immutable, while the derived trigger replacements
and their exact post-migration schema are both attested.

### Measurement is separate from decision

Every stage of System A is a GATE: it answers PASS/FAIL against a
threshold and discards the measurement it answered from.
`rtb.flow.adapters.make_real_smoke_fn()` is the clearest case — it parses
a complete `BacktestReport` and returns three fields, one of them a trade
count. That is the right shape for a factory that decides unattended, and
it is deliberately not changed.

The consequence is that a HUMAN watching a run sees verdicts and no
numbers, so the operator-facing measurement is a separate concern with
its own surface: `rtb.analytics.performance.summarize_performance()`
returns the full metric table as one frozen `PerformanceSummary`, and
`rtb.tester.performance.summarize_backtest_report()` is the adapter from
a parsed report.

The dependency direction is deliberate. `rtb.analytics.performance` takes
plain floats, ints and `(datetime, float)` pairs — never a model — so it
serves both a freshly parsed tester report and persisted deals without
`rtb.analytics` importing `rtb.tester`. The adapter lives in `rtb.tester`
because that package owns `BacktestReport`, and it is NOT re-exported
from that package's `__init__`: importing it loads the whole
`rtb.analytics` package (Python runs a parent `__init__` before any
submodule, and that one is eager), which brings `pandas`, `numpy` and
`rtb.storage.repositories` with it. Keeping it off the facade is what
stops every caller who only wanted `run_backtest()` from paying that.

The balance series a drawdown or stagnation walk consumes must START at
the account's opening level. `parse_report()` validates the Deals table's
leading `type='balance'` deposit row and keeps it out of `deals` — it is
not a trade — so `BacktestReport` carries it separately as
`opening_balance`/`opening_balance_at`. Without it the running peak seeds
at the first deal's post-commission balance, already below where the
account began, and a decline from the real start is invisible; on this
repo's captured real report that understated the stagnation span by
roughly 38x.

A windowed live audit also supplies the maximum reconstructed balance
before its first in-window trading deal as `prior_peak_balance`. That
level seeds drawdown only: the window's deal hashes, counts, profits, and
other analytics still contain only real in-window trading deals. A peak
before the window is therefore preserved without inventing a deal row.
Only history returned by MT5 can be reconstructed. Deals that MT5 no
longer returns are unavailable, and their intermediate peaks are
unknowable. The current-balance cross-check can validate the returned
chain, but it cannot recover a missing deal or a peak that chain does not
contain.

Degenerate values are reported as `None`, never as a substituted `0.0` or
`inf` — a zero drawdown makes the return/drawdown ratio genuinely
undefined, and an `inf` would sort a never-drawn-down one-trade candidate
above every real one in any ranking. Stagnation is measured on the
BALANCE curve, the only running level a tester report carries, so it
understates a strategy sitting on a losing open position; closing that
needs an equity series the report does not provide.

### Terminal isolation

Each MT5 terminal installation is one entry in the registry
(`config/terminals.yaml`), identified by `id`, `path`, and `mode`:

| Terminal id | Mode | System |
|---|---|---|
| `research_01`, `research_02` | `research` | System A |
| `darwinex_demo` | `audit_readonly` | System B (demo) |
| `darwinex_real` | `audit_readonly` | System B (real) |

A terminal's `mode` is the only input to what tools/capabilities get
built for it (`permissions.factory.build_toolset(cfg)`, Phase 4).
Terminals are isolated by MT5 data-path (`path` in the config); the
registry does not require the path to exist on this machine to load
(dev machines commonly lack some terminals installed).

## Measurement is reported, not just gated

The pipeline above is a gate machine: each stage reduces a backtest to
PASS/FAIL so System A can decide unattended. That is correct, and it is
also why an operator watching a run used to be handed verdicts and never
numbers — the measurement was computed, consulted, and dropped.

`rtb.reporting` closes that without touching the gates. It is a pure
presentation layer hanging off an OPTIONAL injectable seam
(`report_sink`), defaulting to `None`, wired at the points where a human
expects a result: the research pipeline, the driver steps that run one
complete backtest, and the MCP smoke/diagnostic adapters. A structure of
backtests — an optimization grid, walk-forward folds, a sensitivity
sweep — emits ONE aggregate page, never one per point, because a grid
runs a backtest per point and a page per point would multiply run time
to produce files nobody opens.

Three outputs: the operator metric block for the terminal, a
self-contained HTML report per run, and an index of every report
generated. The reports are ARCHIVAL — everything inlined, no network,
readable years later from a copied directory — which is why the
presentation assets live as real files under `frontend/report/` and are
inlined at generation time rather than linked.

Serving them is `rtb.api`'s job (`GET /reports`), and it does so WITHOUT
importing `rtb.reporting`: the API may not load `rtb.tester`, and the
reporting package reaches it. The two share `rtb.reports_root`, a leaf
importing nothing from `rtb`, which owns the directory location and the
filename contract. That is the whole coupling, deliberately — the
reports are static HTML on disk precisely so that serving them needs no
knowledge of what produced them.

The separation of measurement from decision (above) has a reporting
corollary: a report states the VERDICT and the MEASUREMENT apart, and
carries an integrity panel that says how far the numbers can be trusted.
A run whose exit rule was disarmed for half the window still produces a
well-formed metric table; the panel is what stops that from reading as a
healthy result.

## Key guardrails (the safety invariant)

**No trade/order-mutation tool is ever constructed for a `research` or
`audit_readonly` terminal.** This holds across every phase currently on
the roadmap — System A never gets execution capability and System B
only ever gets read/audit capability from this codebase.

Enforcement is structural, not a runtime check:

1. **Structural absence in the client.** `mt5client` (Phase 2) is
   selectively adapted from `ariadng/metatrader-mcp-server` — only
   connection, account, history, and market reads are ported. Trade
   methods are never written into this codebase, so there is nothing to
   disable.
2. **No trade capability can even be represented.** The `Capability`
   enum (Phase 4) has no trade/order-mutation member. `MODE_CAPABILITIES`
   maps every mode to a subset of read (and, for `research`, compile/
   backtest/optimize plus the RTB-Flow generation capabilities
   `author_strategy`/`verify_strategy`/`mint_candidate`) capabilities
   only. Every RTB-Flow capability is NON-TRADE and `research`-only —
   `audit_readonly` (demo/real) stays read-only. RTB-Flow's one
   write-capable tool (`write_project_file`) is sandboxed to the
   generation workspace (`backend/var/generation/<design>/Experts/`) and
   can never touch a terminal/order surface or the sha256-pinned audited
   kernel; a standing test proves the new capability names are not trade
   symbols and that `rtb.flow`/`rtb.mcp` are trade-literal-free.
3. **Single factory, no override path.** `build_toolset(cfg)` is the
   only function that registers MCP tools, and it derives the set
   strictly from `MODE_CAPABILITIES[cfg.mode]`. There is no flag,
   override, or config field that can add a capability outside that set.
   An unmapped mode raises `ConfigError` — it never silently falls back
   to a permissive default.
4. **Proof, not trust.** A structural source-scan test (Phase 4) asserts
   forbidden MT5 symbols (`order_send`, `order_check`, `order_calc_*`,
   `Buy(`, `Sell(`) appear nowhere under `backend/src/rtb/`. A
   parametrized test asserts zero trade-tool objects exist across all 4
   registered terminals.
5. **Structural integrity guardrails (built, Phases 4-6):** the OOS
   write-once lock (Phase 4) and immutable frozen packages (Phase 6)
   extend the same "make the unsafe thing impossible to construct"
   principle to research-campaign integrity and to promoted-strategy
   deployment. Both are enforced at the DB layer by `BEFORE UPDATE/INSERT/
   DELETE` triggers (not by discipline), hardened across migrations
   002-014 into a bidirectionally forge-resistant robustness chain —
   every gate-guarded state (`OUT_OF_SAMPLE_PASSED`, the three
   `*_PASSED` robustness states, `OPTIMIZED`, `APPROVED_FOR_DEMO`) is
   reachable ONLY via its own sanctioned gate, and the identity/evidence
   tables are append-only even against a raw connection with
   `foreign_keys`/`recursive_triggers` OFF. The whole-tree structural
   source-scan test extends to every package added since (`rtb.audit`,
   `rtb.api`, `rtb.orchestrator`, `rtb.optimization`, `rtb.portfolio`,
   `rtb.tracking`).

## Toolchain verification (PR1 / superseded in PR2)

PR1's original interpreter decision (venv from Python 3.12, fallback
3.13) was **revisited and settled by the user in PR2**: the project now
runs Phase 1 on the installed **Python 3.14** interpreter, because
`MetaTrader5` ships `cp314` wheels (confirmed below) and no 3.12/3.13
interpreter is installed on this development machine.

Verification performed during PR1, using the host interpreter purely to
query PyPI:

```
python -m pip download MetaTrader5 --no-deps -d <temp-dir>
```

Result: `MetaTrader5` 5.0.5735 (latest on PyPI at verification time)
publishes wheels for `cp310` through `cp314` — including `cp314`. `mcp`
(Python MCP SDK) latest is `1.28.1`, `requires_python >= 3.10` — also
satisfiable, and pinned in `pyproject.toml` as `mcp>=1.28.1`.

**Settled decision (PR2):** `.python-version` is pinned to `3.14`,
`pyproject.toml` requires `>=3.14,<3.15`, and `.venv` is created via
`py -3.14 -m venv .venv`. This trades the original "pin to the oldest
verified interpreter" preference for "pin to what is actually
installed and verified-available", since `cp314` wheels exist for every
Phase 1 runtime dependency (`MetaTrader5`, `mcp`, `pydantic`, `PyYAML`).

**ANALYTICS-STACK cp314 GATE — EXECUTED AND PASSED (Phase 8c).** The gate
documented here was run before adding the analytics stack:
`pip install --only-binary=:all: mlflow` (and `skfolio`) resolves fully
on the 3.14 venv — `cp314` wheels exist for `mlflow`, `scikit-learn`,
`scipy`, `pyarrow`, `cvxpy`, `clarabel`, and the rest of the transitive
tree. `pandas`/`numpy` (Phase 3) and `fastapi`/`uvicorn` (Phase 8a) were
likewise confirmed `--only-binary=:all:`. **No re-pin to 3.13 was
needed**; the project stays on Python **3.14**. (`quantstats-lumi`/
`optuna`/`plotly` were not adopted — MLflow + skfolio cover the shipped
tracking/portfolio scope.) The original pre-gate warning is preserved
below for the historical decision record.

> _Historical (pre-gate):_ before adding the analytics stack, re-verify
> `cp314` wheel availability for each package via `pip download <pkg>
> --no-deps`; if any lacked a `cp314` wheel, provision Python **3.13**
> and re-pin `.python-version` / `pyproject.toml` before that phase — do
> not assume 3.14 coverage carries forward to the analytics deps.

## Professional product proof

A profile-bound candidate uses one evidence identity from MCP mint through
approval. MCP freeze instruments and recompiles authored source before hashing,
then persists the generation attempt, seed, plan, EX5 authority, and selected
candidate binding. The standard funnel routes owned Model1 selection, Model4
shortlist revalidation with combined causality, and final OOS through the same
`OwnedMt5ProfessionalBoundary`; each dispatch is reserved, claimed, receipted,
and committed before a gate can consume it. The candidate transitions are
therefore exercised on one candidate row, not inferred from independent tests.

`GET /candidates/{candidate_id}/dossier` is a SELECT-only projection. It
revalidates authenticated attempts, causal evidence, checkpoint-derived true
walk-forward evidence, and approval-summary lineage. Missing, substituted, or
malformed evidence is projected as `INCONCLUSIVE`; neither FastAPI nor React
repairs evidence or launches a decisive terminal run while reading a dossier.
See the historical [professional proof record](archive/professional-proof.md) for the producer/persistence/verifier matrix.

### Screening fidelity declaration

Every new campaign pins the canonical `execution_fidelity` `funnel-v1` object
in the same creation transaction. Omitting the field resolves to that canonical
policy; explicit `null`, malformed input, or a conflicting profile is refused
before dispatch. Historical campaigns without a persisted policy are not
repinned or migrated: a later drive stops before tester dispatch.
