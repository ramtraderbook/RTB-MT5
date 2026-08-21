# RTB-MT5

RTB-MT5 is a local, safety-constrained research factory for MetaTrader 5.
System A takes one strategy design through bounded generation, authoritative
minting, evaluation, and either `APPROVED_FOR_DEMO`, `CANDIDATE_REJECTED`, or
an inconclusive stop. System B lets a human inspect approved evidence and run
read-only audits against demo or real terminals. This repository never exposes
a trade/order-mutation capability.

## Quick start

```powershell
py -3.14 -m pip install uv==0.12.5
uv lock --check
uv sync --locked --all-extras
Push-Location frontend
npm ci
Pop-Location
.\.venv\Scripts\python.exe -m rtb.api --db research.db --init-db
.\.venv\Scripts\python.exe scripts\dev.py
```

Open the operator UI at <http://localhost:5183/>. The API and generated report
index are available at <http://127.0.0.1:8010/> and
<http://127.0.0.1:8010/reports/index.html>. `scripts/dev.py` is the preferred
development launcher because it replaces only processes whose command line is
anchored to this checkout; it never kills an unrelated process merely because
it owns one of the ports. Normal startup requires no model, provider, external
API key, or application-side LLM composition. A professional candidate drive
does require the local evidence authority described below. Strategy instructions
belong in any terminal/TUI LLM client that supports MCP.

## Professional evidence authority

Before starting the API or running `python -m rtb.orchestrator` for a
profile-bound campaign, inject `RTB_PROFESSIONAL_EVIDENCE_KEY` into that parent
process. The value must use lowercase hexadecimal (`0-9a-f`) and contain at
least 256 bits (64 hex characters). Prefer the protected secret manager's cryptographically secure
generator: create 32 random bytes encoded as 64 lowercase hexadecimal characters and keep
the value inside that manager. If the manager cannot generate hexadecimal
secrets, generate the value once with the locked Python environment and save the
output immediately:

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```

Immediately store the output in a protected password/secret manager, keep a
separately protected backup, and inject it through that manager's process or
service integration. Do not commit it, write it to `.env`, put it in command
arguments, or persist it as a Windows User/Machine environment variable; those
registry-backed scopes are not encrypted secret storage. Restart RTB processes
after injection so the API can pass the same authority explicitly to an
orchestrator job. RTB removes it at every MT5/tester child-process boundary.

Treat the value as persistent authority, not a routinely rotated password.
Changing or losing it makes existing professional evidence unverifiable. Until
evidence records carry key versions and RTB supports a keyring, restore the same
backed-up key with its database rather than rotating it. A suspected compromise
requires preserving the old database and key offline and treating prior evidence
as untrusted; substituting a new key does not re-authorize old records.

## Operator path

1. Prepare the professional campaign and profile declarations described in the
   [operator guide](docs/GUIA_DE_USO.md), then run Doctor with
   `--capture-professional ... --json`. Doctor captures the canonical tester
   execution profile, creates the campaign, binds them, and reports the created
   `campaign_id`; the profile is write-once and must describe the real terminal,
   symbol contract, costs, sessions, and exact dataset snapshot.
2. Open **Campaigns** in React, find that `campaign_id`, review its immutable
   limits, robustness axes, historical OOS window, and profile, then select
   **Work on this campaign**. Do not create the campaign again in React.
3. Reopen the MCP client session. The binding written by **Work on this
   campaign** applies only to the next MCP start.
4. Use the MCP session for authorship: check prior attempts, author, compile,
   run static/smoke/semantic verification, then mint one `GENERATED` candidate.
5. In the candidate dossier, select the research terminal/profile, check
   readiness, close any terminal identified as foreign, and drive the durable
   job. A pre-OOS drive requires explicit confirmation of the one-time look.
6. If complete professional evidence has been produced and the candidate reaches
   `APPROVED_FOR_DEMO`, prepare the confined bundle from the UI, copy it manually
   to a demo terminal, and run on-demand read-only audits from React.

React is the unified interactive operator surface, not a strategy author. It
monitors MCP-authored requests, checkpoints, ambiguities, evidence, and lineage
through read-only HTTP projections. In the human-operated flow, an MCP session
performs the real request submission, authoring, compile, smoke, semantic
verification, and minting work. `AUTOMATIC` means the external terminal agent
continues the MCP sequence until a durable stop; `STAGED` means it pauses after
each committed checkpoint. The server and browser never continue the sequence
themselves. The programmatic `run_autonomous_design_pipeline()` accepts an
already-typed design and deterministic generation dependencies; it is not an
LLM or natural-language authoring surface. Only the generic MCP tools named
`compile`/`backtest`/`optimize` are declaration-only; the specific authoring
verification tools execute real gated work. The API has five sanctioned mutating
POST actions: campaign creation, next-start binding, drive-job creation, confined
approved-bundle export, and audit execution. One additional POST evaluates
profile compatibility without mutation. It exposes no PUT/PATCH/DELETE route and
never installs a bundle or operates MT5.

For terminal registration, candidate execution, UI interpretation, resume
semantics, and troubleshooting, follow the [operator guide](docs/GUIA_DE_USO.md).

## Current capabilities

- Deterministic programmatic service from an already-typed design through the
  existing candidate driver (`run_autonomous_design_pipeline`); generation
  dependencies remain caller-injected. There is no autonomous CLI or embedded
  LLM provider.
- One-candidate CLI (`python -m rtb.orchestrator`) with persisted-state resume,
  required tick-data pinning, machine-readable outcomes, and optional MLflow
  tracking.
- React evaluation dossiers and read-only request monitoring with lifecycle,
  checkpoint, ambiguity, action/evidence, lineage, attempts, reports,
  search-cost/Deflated-Sharpe evidence, comparisons, persisted Monte Carlo fan
  charts, guided campaign creation, readiness, durable drive progress,
  next-start binding, and confined approved-bundle export.
- SQLite schema version 44 with attested, forward-only migrations, immutable
  Monte Carlo visualization artifacts, and durable exclusive operator jobs.
  Windows payloads start suspended, enter kill-on-close Job Objects before
  execution, inherit only their output handles, and are reconciled without PID
  discovery or image-name termination. Completion-port events, retained
  observation handles, and final accounting prove termination across the full
  owned tree; when termination was invoked, missing evidence needed to
  attribute its effect fails closed. A naturally completed tree needs no
  termination attribution.
- API reads are projections except `GET /operator-jobs/{job_id}`: its
  reconcile-on-read step may persist `lost` or append an active-job diagnostic
  before returning the current job.
- Ten gated real-terminal tests, excluded from the default suite; the full
  autonomous path has been exercised against a real research terminal and
  accepts either honest business verdict, not profitability as a prerequisite.

## Professional production path

The standard production candidate driver composes canonical execution profiles,
attested tester receipts, staged trial accounting, causal validation, true
walk-forward evidence, final OOS evidence, and the fail-closed approval gate end
to end. A profile-bound campaign can therefore reach `APPROVED_FOR_DEMO` through
the normal UI/driver path when every gate passes. Missing, malformed, or
substituted evidence still produces an honest rejection or `INCONCLUSIVE`
outcome without inventing proof or repairing it from the UI. The mandatory
`RTB_PROFESSIONAL_EVIDENCE_KEY` authority is validated before professional
mutation or process spawn as described above.

## Verification

The commands below are the ordinary verification authority. GitHub Actions keeps
the same gates as a manually dispatched, reproducible backup; pushes and pull
requests do not start it automatically.

```powershell
uv lock --check
uv sync --locked --all-extras
uv run --locked --all-extras python -m pytest -q
uv run --locked --all-extras ruff check backend/src backend/tests
uv run --locked --all-extras pyright --project pyproject.toml
Push-Location frontend
npm ci
npm test
npm run lint
npm run build
npm run test:e2e
npm audit
Pop-Location
```

Release evidence for this revision (2026-08-20): **6,099 backend tests passed,
10 gated tests deselected; 398 frontend tests passed; Ruff, scoped Pyright,
Oxlint, TypeScript, Vite, and 3 Playwright journeys passed; one controlled
professional proof remained explicitly skipped; `npm audit` found 0
vulnerabilities.** The controlled same-candidate proof reached
`APPROVED_FOR_DEMO`; the separate Research-01 proof exercised the real owned
profile/pin boundary and ended in an honest `CANDIDATE_REJECTED` verdict without
claiming trading edge. See [Professional approval proof](docs/PROFESSIONAL_PROOF.md)
for the exact production, fixture, and external-boundary distinctions. These are
measured revision facts, not a substitute for rerunning the commands after a
change.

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
