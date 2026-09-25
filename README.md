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
API key, application-side LLM composition, or evidence-key setup. A professional
candidate drive creates or reuses the protected local evidence authority
described below. Strategy instructions belong in any terminal/TUI LLM client
that supports MCP.

## Professional evidence authority

Personal/local use needs no manual key setup. On the first professional
operation, RTB creates a random 256-bit HMAC authority and protects it with
Windows DPAPI for the current Windows user at:

```text
%LOCALAPPDATA%\RTB-MT5\professional-evidence-authority-v1.json
```

The file contains only DPAPI-protected material, never the plaintext key. RTB
reloads the same authority on later sessions, refuses a corrupt or unreadable
store, and never silently replaces it. Back up this file together with
`research.db`; normal recovery requires the same Windows user and machine
context. Losing it makes locally signed professional evidence unverifiable.

### Advanced: external authority

`RTB_PROFESSIONAL_EVIDENCE_KEY` is optional. Configure it only when you need
external custody or automation across a deliberately managed authority domain.
It must contain at least 64 lowercase hexadecimal characters (`0-9a-f`). When
present, it signs new evidence; RTB also accepts the existing local authority
when verifying history, so opting in later does not invalidate earlier local
records.

RTB reads the process environment only and does not load `.env` files. Do not
commit an external key, place it in command arguments, or persist it as a
Windows User/Machine environment variable. A password manager such as KeePassXC
is optional for this advanced mode. RTB removes the external key at every
MT5/tester child-process boundary.

Current evidence has no key identifier. If an external authority has signed
records, preserve that original key with the database: losing or replacing it
does not authorize the old records. A suspected compromise requires
quarantining the affected database and authority rather than pretending a new
key repairs historical evidence.

## Operator path

1. Prepare the professional campaign and profile declarations described in the
   [operator guide](docs/GUIA_DE_USO.md), then run Doctor with
   `--capture-professional ... --json`. Doctor captures the canonical tester
   execution profile, creates the campaign, binds them, and reports the created
   `campaign_id` and immutable `real_tick_admission_policy`. Omission preserves
   explicit `legacy-unspecified`; new real-tick campaigns declare
   `real-ticks-only`. The profile is write-once and must describe the real terminal,
   symbol contract, costs, sessions, and exact dataset snapshot.
2. Open **Campaigns** in React, find that `campaign_id`, review its immutable
   limits, robustness axes, historical OOS window, and profile, then select
   **Work on this campaign**. Do not create the campaign again in React.
3. In an already-open research MCP session, call its `bind_campaign` tool to
   switch immediately, then confirm the binding. **Work on this campaign**
   publishes the next-start binding for React/HTTP operators.
4. Use the MCP session for authorship: check prior attempts, author, compile,
   run static/smoke/semantic verification, then mint one `GENERATED` candidate.
5. In the candidate dossier, select the research terminal/profile, check
    readiness, close any terminal identified as foreign, and drive the durable
    job. A pre-OOS drive requires explicit confirmation of the one-time look.
    The current `funnel-v1` profile explores and runs robustness with Model 1,
    freezes an ordered shortlist of two, revalidates it sequentially with Model 4,
    and spends OOS only after a decisive pass. Profile-bound candidates that
    require staged Model-1 screening also
   require exactly one positive `[Charts] MaxBars` in the selected owned
   terminal's `Config/common.ini`. Set it through **Tools > Options > Charts >
   Max bars in chart** before readiness; RTB reports the declared and campaign-derived
   required M1 capacity and refuses insufficient or ambiguous declarations
   before creating a job. The requirement is calculated from the frozen
   training start through the exclusive OOS start, not from a hard-coded value.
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
verification tools execute real gated work. The API has a closed policy of 11
sanctioned mutation routes, covering campaign/binding, operator decisions, staged
execution, research requests, recovery, export, and audit; one additional POST is
read-only compatibility evaluation. `backend/src/rtb/api/route_policy.py` is the
authority. It exposes no PUT/PATCH/DELETE route and never installs a bundle or
operates MT5.

For terminal registration, candidate execution, UI interpretation, resume
semantics, and troubleshooting, follow the [operator guide](docs/GUIA_DE_USO.md),
including its [new-author and pinned-reuse handoff examples](docs/GUIA_DE_USO.md#8-registrar-y-construir-el-candidato).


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
- SQLite with an attested, forward-only schema whose live version is derived
  from `rtb.storage.schema.latest_version()`, immutable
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
owned Model1 selection and robustness, an ordered two-point shortlist,
sequential Model4 revalidation with causality from the accepted run, final
Model4 OOS evidence, and the fail-closed approval gate end to end. Both shortlist
attempts are predeclared search cost; two failures reject before OOS. A
profile-bound campaign can therefore reach `APPROVED_FOR_DEMO` through
the normal UI/driver path when every gate passes. Missing, malformed, or
substituted evidence still produces an honest rejection or `INCONCLUSIVE`
outcome without inventing proof or repairing it from the UI. The local or
optional external evidence authority is validated before professional mutation
or process spawn as described above.

## Verification

The commands below are the sole ordinary verification authority. GitHub is used
as source-code backup only; hosted Actions is intentionally disabled.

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
npm audit
Pop-Location
```

The migration-specific gate is mandatory before committing any new migration.
It creates temporary on-disk databases and proves that clean bootstrap and
upgrade from the immediately previous version converge on the same attested
canonical schema. It never migrates `research.db`.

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
