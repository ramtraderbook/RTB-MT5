# Architecture

## Two-system model

RTB-MT5 is greenfield and built around two systems that share MT5 as
their single source of truth for account, history, and market data, but
never share write access to trading.

### System A — automatic research factory

Unattended pipeline: `IDEA -> ... -> APPROVED_FOR_DEMO`. Runs strategy
compilation, backtesting, and optimization against `research`-mode
terminals. Never touches a demo or real account. Forward phases (not
built yet) add: Strategy Tester runner, campaign state machine with a
**structural out-of-sample (OOS) write-once lock** (once OOS results are
recorded for a campaign, they cannot be silently overwritten/re-run —
Phase 4), walk-forward/sensitivity/Monte-Carlo analysis, and **tick data
pinned per campaign** (a campaign's backtests always replay against the
exact tick dataset it started with, not a moving/latest dataset — no
tooling built yet, documented as a forward constraint per the Phase 1
proposal).

### System B — user-controlled demo/real trading

A human reviews strategies that reached `APPROVED_FOR_DEMO` and runs
them on demo or real accounts. This codebase provides **on-demand
audits** only (read-only inspection of account/history/market state via
`audit_readonly`-mode terminals) — it is not an always-on monitoring
loop and does not auto-deploy or auto-trade. Forward phases add audit
tooling (Phase 7) and **immutable frozen packages** (a promoted
strategy's exact code/config is frozen and never mutated in place once
deployed — Phase 6, not built yet).

### MT5 as single source of truth

Both systems read from MT5 terminals directly (`MetaTrader5` package,
`mt5.initialize(path)`). There is no separate mirrored database of
account/market state in Phase 1 — reads go to the terminal itself.
Persistence for research artifacts (SQLite, deal analytics) is deferred
to Phase 3.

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
   backtest/optimize) capabilities only.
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
5. **Forward guardrails, documented now, built later:** structural OOS
   write-once lock (Phase 4) and immutable frozen packages (Phase 6)
   extend the same "make the unsafe thing impossible to construct"
   principle to research-campaign integrity and to promoted-strategy
   deployment, respectively.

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

**DOCUMENTED PHASE-3 GATE:** before adding the analytics stack
(`mlflow`, `skfolio`, `quantstats-lumi`, `optuna`, `plotly`) in a later
phase, re-verify `cp314` wheel availability for each of those packages
via `pip download <pkg> --no-deps`. If any package lacks a `cp314`
wheel at that time, provision a Python **3.13** interpreter and re-pin
`.python-version` / `pyproject.toml` before starting that phase's work
— do not assume 3.14 coverage carries forward to the analytics
dependencies.
