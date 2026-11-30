# RTB-MT5

**Evidence-first strategy research for MetaTrader 5.** RTB-MT5 turns a trading idea into a
typed, verified Expert Advisor (EA), measures it through a fixed chain of honest gates on
historical data, and keeps every measurement as persisted, auditable evidence. MetaTrader 5
is the single source of truth for account, history and market data.

![Final results catalogue](docs/images/02-final-results.png)

> RTB-MT5 is research software. It is **not financial advice**, it never trades live, and an
> approval is a statement about historical evidence, not a promise of future profit.

## Two systems, one boundary

| | System A - research factory | System B - human-controlled trading |
|---|---|---|
| Purpose | Run authorized research from an idea to `APPROVED_FOR_DEMO`, a rejection or an actionable stop | A human reviews approved strategies, runs them on demo/real accounts and requests audits |
| Terminals | `research` MT5 terminals only | `audit_readonly` MT5 terminals only |
| Automation | Unattended within frozen authority, budgets and policy | On-demand, read-only audits |

**Safety invariant.** No trade or order-mutation tool exists for research or audit terminals.
This is structural, not a runtime flag: the MT5 client defines no order method, the
capability enum cannot represent one, the MCP server builds tools only from a terminal's
declared mode, and a source-scan test forbids MT5 order symbols anywhere in the Python
backend (`backend/src/rtb/`). The MQL5 kernel that generated EAs run inside the Strategy
Tester is separate and lives in `backend/mql5/`.

**Responsibility split.** The user owns the idea, asset, timeframe, risk and windows; the AI
translates that intent into a typed design and MQL5 subject to native validation; the
program owns stage selection, execution and calculated outcomes.

## How a strategy is evaluated

1. **Authoring (RTB-Flow).** A typed design is registered, the MQL5 source is generated
   against an audited kernel, then compiled, statically checked, smoke-tested and
   semantically verified against acceptance examples before a candidate is minted.
2. **Model1 exploration.** In-sample backtests and a bounded optimization grid on
   1-minute OHLC data select an ordered shortlist of up to two points.
3. **Pre-OOS robustness.** Sensitivity, walk-forward and Monte Carlo resampling with a
   frozen risk policy and mandatory cost stress.
4. **Model4 revalidation.** The shortlisted point is re-measured on real ticks.
5. **One final out-of-sample look.** A single, write-once Model4 run on a reserved slice of
   past data decides `APPROVED_FOR_DEMO`, `CANDIDATE_POSITIVE_INCONCLUSIVE` or rejection.

Measurements are stored as evidence in SQLite with append-only migrations and an
attestation ledger; measurement stages also emit self-contained HTML reports
(best-effort, and optional with `--no-report`). See the
[pipeline diagrams](docs/diagrams/pipeline-atlas.html) and
[backtesting reference](docs/BACKTESTING.md).

## Research results

The [research ledger](research/README.md) lists every evaluation in the persisted
final-results catalogue: **32 final out-of-sample evaluations - 5 `APPROVED_FOR_DEMO`,
3 positive but inconclusive, 24 rejected** (catalogue snapshot at 1.0.0, 2026-11-30), plus links to the
run-by-run closures of ideas rejected earlier. EA sources are published under
[`strategies/`](strategies/), [`research/approved-sources/`](research/approved-sources/)
and [`backend/mql5/`](backend/mql5/); the ledger links each result to its source.

## Screenshots

| Campaigns | Strategy library |
|---|---|
| ![Campaigns](docs/images/01-campaigns.png) | ![Strategy library](docs/images/03-strategy-library.png) |
| **Operator jobs** | **Generated reports** |
| ![Operator jobs](docs/images/04-operator-jobs.png) | ![Reports index](docs/images/06-reports-index.png) |

## Features

- Typed strategy designs, audited MQL5 kernel, static and semantic verification.
- Model1/Model4 execution-fidelity funnel with a single reserved OOS look per campaign.
- Walk-forward, parameter sensitivity and Monte Carlo with versioned risk policy and cost stress.
- Versioned strategy library with verified source reuse across campaigns.
- Unattended mission runner bound to explicit authorization and budgets.
- React operator UI, candidate dossiers, final-results catalogue and self-contained reports.
- Read-only System B audits against a frozen approved envelope.
- MCP server so an LLM client can author and verify strategies under the same gates.

## Requirements

- Windows (MT5 and Windows Job Objects are required for native research).
- Python 3.14 and [uv](https://docs.astral.sh/uv/); Node.js 24 or newer for the frontend.
- An installed MetaTrader 5 research terminal (for example `C:/MT5/Research-01`) declared in
  [`config/terminals.yaml`](config/terminals.yaml). Without MT5 you can still run the test
  suite and explore the UI on an empty database.

## Quick start

From the repository root in PowerShell:

```powershell
py -3.14 -m pip install uv==0.12.5
uv sync --locked --all-extras
Push-Location frontend
npm ci
Pop-Location
.\.venv\Scripts\python.exe -m rtb.api --db research.db --init-db   # create the database once
.\.venv\Scripts\python.exe scripts\dev.py                          # start API + UI
```

Open the operator UI at <http://localhost:5183/>. The API listens on IPv4 loopback port
8010 and the UI on port 5183. The report index at
<http://127.0.0.1:8010/reports/index.html> exists once the first report has been generated
(it returns 404 on a fresh installation).

Before preparing or driving research, read the operator guide.

## Documentation

| Document | For |
|---|---|
| [Documentation index](docs/README.md) | Everything, grouped by audience |
| [Operator guide](docs/GUIA_DE_USO.md) (Spanish) | Preparing campaigns, permissions, running and reading results |
| [Backtesting reference](docs/BACKTESTING.md) | IS/OOS semantics, metrics, Monte Carlo policy and costs |
| [Architecture](docs/ARCHITECTURE.md) | System design and module boundaries |
| [Roadmap](docs/ROADMAP.md) | Delivered phases and status |
| [Non-goals](docs/NON-GOALS.md) | What the project deliberately does not do |
| [CLAUDE.md](CLAUDE.md) | Guidance for AI coding sessions in this repository |

## Project structure

```text
backend/src/rtb/   Python backend: MT5 client, tester, storage, gates, orchestrator, API, MCP
backend/mql5/      Audited MQL5 kernel and authored strategy sources
backend/tests/     Backend test suite (pytest)
frontend/          React + Vite operator UI and report assets
config/            Terminal registry, pipeline profiles and strategy declarations
strategies/        Portable versioned EA exports
research/          Research results ledger
docs/              Guides, references, diagrams and archive
openspec/, odd/    Capability specifications and development history
```

## Testing and local quality gates

The commands below are the sole ordinary verification authority. GitHub is used as
source-code backup only; hosted Actions is intentionally disabled.

```powershell
uv lock --check
uv sync --locked --all-extras
uv run --locked --all-extras python -m pytest -q backend/tests/test_local_migration_gates.py
uv run --locked --all-extras python -m pytest -q
uv run --locked --all-extras ruff check backend/src backend/tests
uv run --locked --all-extras pyright --project pyproject.toml
Push-Location frontend
npm ci
npm test
npm run lint
npm run build
npm run test:e2e
Pop-Location
```

`npm run test:e2e` covers the Vite shell. The final-results report suites need their own
server: run `F3 controlled` against the tracked preview fixture, and `FRC-05` against an
isolated API with registered real sources, as described in
[`frontend/report/README.md`](frontend/report/README.md).

The migration gate is mandatory before committing a new migration: it creates temporary
on-disk databases and proves that a clean bootstrap and an upgrade converge on the same
attested schema. Tests that need a real MT5 terminal (`mt5live`, `real_terminal`) are
excluded by default and require explicit opt-in.

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Changes must never
break the safety invariant above. Release notes are in [CHANGELOG.md](CHANGELOG.md).

## License

[GNU AGPL-3.0-only](LICENSE). Use at your own risk: trading involves substantial risk of
loss, and operating any trading account remains the account holder's responsibility.
