# RTB-MT5

RTB-MT5 is a local, safety-constrained research factory for MetaTrader 5.
System A takes one strategy design through bounded generation, authoritative
minting, evaluation, and either `APPROVED_FOR_DEMO`, `CANDIDATE_REJECTED`, or
an inconclusive stop. System B lets a human inspect approved evidence and run
read-only audits against demo or real terminals. This repository never exposes
a trade/order-mutation capability.

## Quick start

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Push-Location frontend
npm ci
Pop-Location
python -m rtb.api --db research.db --init-db
python scripts/dev.py
```

Open the operator UI at <http://localhost:5183/>. The API and generated report
index are available at <http://127.0.0.1:8010/> and
<http://127.0.0.1:8010/reports/index.html>. `scripts/dev.py` is the preferred
development launcher because it replaces only processes whose command line is
anchored to this checkout; it never kills an unrelated process merely because
it owns one of the ports.

For terminal registration, candidate execution, UI interpretation, resume
semantics, and troubleshooting, follow the [operator guide](docs/GUIA_DE_USO.md).

## Current capabilities

- Provider-neutral autonomous service from design registration through the
  existing candidate driver (`run_autonomous_design_pipeline`); provider and
  generation dependencies remain caller-injected. There is no autonomous CLI.
- One-candidate CLI (`python -m rtb.orchestrator`) with persisted-state resume,
  required tick-data pinning, machine-readable outcomes, and optional MLflow
  tracking.
- React evaluation dossiers with lifecycle, lineage, attempts, reports,
  search-cost/Deflated-Sharpe evidence, comparisons, and persisted Monte Carlo
  fan charts.
- SQLite schema version 32 with attested, forward-only migrations, immutable
  Monte Carlo visualization artifacts, and additive durable operator jobs.
- Nine gated real-terminal tests, excluded from the default suite; the full
  autonomous path has been exercised against a real research terminal and
  accepts either honest business verdict, not profitability as a prerequisite.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check backend/src backend/tests
Push-Location frontend
npm ci
npm test
npm run lint
npm run build
Pop-Location
```

Last recorded release evidence on `main` (2026-08-13): **5,538 backend tests
passed, 9 gated tests deselected; 347 frontend tests passed; Ruff, Oxlint, and
the TypeScript/Vite build passed.** These are historical verification numbers,
not a substitute for rerunning the commands after a change.

## Repository map

```text
backend/    Python package `rtb`, MQL5 kernel, tests, and runtime artifacts
frontend/   React operator UI plus self-contained generated-report assets
config/     Credential-free terminal registry
docs/       Architecture, roadmap, non-goals, and operator guide
openspec/   Canonical capability specifications and archived change evidence
scripts/    Development launcher and operator utilities
```

Start with [CLAUDE.md](CLAUDE.md) for contributor rules,
[architecture](docs/ARCHITECTURE.md) for system boundaries,
[roadmap](docs/ROADMAP.md) for delivered history, and
[declared non-goals](docs/NON-GOALS.md) before treating an omission as a bug.
