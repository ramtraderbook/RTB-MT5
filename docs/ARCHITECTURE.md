# Architecture

## Two-system model

RTB-MT5 is greenfield and built around two systems that share MT5 as
their single source of truth for account, history, and market data, but
never share write access to trading.

### System A — automatic research factory

Unattended pipeline: `IDEA -> ... -> APPROVED_FOR_DEMO`. Runs strategy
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
full gate chain, so persisted state *is* the resume marker.

The **generation front (`IDEA -> GENERATED`)** is now BUILT too — the
**RTB-Flow** generation front (SDD change `rtb-flow-generation-front`,
package `rtb.flow`): a typed strategy contract + validator, an audited
MQL5 kernel (under `backend/mql5/`, outside `src/rtb`), a scaffolding +
bounded generate→compile→static→smoke→semantic loop, semantic
verification by diagnostic-log replay, the `strategy_designs` table
(migration 015) + a sanctioned minting writer, and a research-mode MCP
tool surface (`rtb.mcp.authoring`/`rtb.mcp.verification`) an operator
drives to author MQL5, verify it, and `freeze_and_mint` it into a
`GENERATED` candidate. Codegen is **Model A** — Claude Code (a research-
mode MCP client) drives the tools; this codebase is the server side, and
the real MetaEditor/backtest steps are gated. So a design can now go
from `IDEA` all the way to `APPROVED_FOR_DEMO`.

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
nothing here makes the underlying `bases/` tree immutable. The seam is
opt-in at the driver (`run_candidate_pipeline(tick_pin_terminal_dir=...)`,
`None` by default — byte-for-byte today's behaviour when omitted), for
the same reason the `tracking` seam is: no campaign-creation-time
declared terminal-data-directory source exists yet.

**Still deferred:** the gated real-terminal E2E runs (see
`docs/ROADMAP.md` "Standing follow-ups"). RTB-Flow is otherwise COMPLETE
(Slices 1-5, including the generation-memory anti-repetition
fingerprint).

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
(`POST /audits/run`); a dedicated MCP audit tool remains deferred.

### MT5 as single source of truth

Both systems read from MT5 terminals directly (`MetaTrader5` package,
`mt5.initialize(path)`). There is no separate mirrored database of live
account/market state — reads go to the terminal itself. Persistence for
research artifacts is the SQLite store `rtb.storage` (Phase 3+, stdlib
`sqlite3` only — WAL, foreign keys, append-only `PRAGMA user_version`
migrations, currently at `user_version` **20**; see `docs/ROADMAP.md`
for the per-migration ledger), with deterministic deal analytics in
`rtb.analytics`. It persists research artifacts (strategies, candidates,
backtests, robustness evidence, approved packages, audit results), never
a mirror of live terminal state.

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
