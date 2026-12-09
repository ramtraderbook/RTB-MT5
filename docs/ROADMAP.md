# Roadmap: current release

## Purpose

This page is a concise index of the phases and capabilities delivered by
RTB-MT5 1.0.0 (2026-11-30). It is not an active implementation plan or
an authorization to run research or trading operations.

## Delivered phases

All entries below were delivered by 1.0.0. Detailed delivery evidence and
subsequent corrections belong to the historical log, not this table.

| Phase | Delivered scope | Status at 1.0.0 |
|---|---|---|
| 1 | Foundation, read-only MT5 access and safety substrate. | Delivered |
| 2 | Guarded strategy tester execution, compilation and report parsing. | Delivered |
| 3 | SQLite persistence, deterministic analytics and baselines. | Delivered |
| 4 | Campaign state machine and write-once out-of-sample lock. | Delivered |
| 5 | Walk-forward, sensitivity and Monte Carlo robustness engines. | Delivered |
| 6 | Approved-package freezing. | Delivered |
| 7 | On-demand demo/real audit tooling. | Delivered |
| 8 | FastAPI and React surfaces, experiment tracking and portfolio selection. | Delivered |
| 9a | Single-candidate research-factory driver. | Delivered |
| 9b | In-sample candidate optimization and selection. | Delivered |
| 9-front | Compilation and smoke-test pipeline front. | Delivered |
| RTB-Flow | Typed strategy authoring, verification and candidate minting. | Delivered |
| P3 | Typed design-to-verdict orchestration and search-cost observability. | Delivered |
| UI | Evaluation dossiers and persisted Monte Carlo visualization. | Delivered |
| Operator flow | Guided campaign and durable operator jobs. | Delivered |
| Professional fidelity | Profiles, receipts, causal validation and approval evidence. | Delivered |
| Durable execution and supervision | Supervised jobs and execution-fidelity funnel. | Delivered |

## Capabilities in 1.0.0

The [1.0.0 changelog](../CHANGELOG.md#100---2026-11-30) is the release
summary. In particular, the release includes:

- System A's persisted, resumable single-candidate research driver.
- Typed strategy designs, the audited MQL5 kernel, static checks, compilation,
  smoke and semantic verification, and minting.
- Model1 exploration, an ordered shortlist, Model4 revalidation and one
  write-once final out-of-sample look.
- Walk-forward, sensitivity and Monte Carlo robustness with a versioned risk
  policy and validated cost stress.
- Immutable strategy-library versions and an unattended mission runner bounded
  by explicit authorization, budgets and expiry.
- FastAPI, React, candidate dossiers, final-results catalogues and HTML reports.
- MCP authoring and verification, approved-package export and read-only audits.
- Append-only storage migrations, attestation and write-once guards.

Research and audit terminals expose no trade or order-mutation capability.

## Capabilities added since 1.0.0

Later work includes walk-forward policy recommendations and opt-in funnel true
walk-forward, measured optimization grids and `zone-median-v2` selection for
newly pinned campaigns. Final-results detail adds a stage rail, summary tabs,
realized-balance terminal, trade breakdowns, optimization profiles and
sensitivity and walk-forward views. These present retained evidence, not new
approval gates; existing frozen campaign pins remain unchanged. See
[report presentation assets](../frontend/report/README.md) for the UI and
[backtesting](BACKTESTING.md) for interpretation.

## Current status and decisions

- [Deferred work](DEFERRED_WORK.md) is the current register for open deferrals
  and other project-status decisions.
- [Non-goals](NON-GOALS.md) records deliberately excluded scope and its
  reversal conditions.
- [Changelog](../CHANGELOG.md) records releases and their notable changes.

## Schema and migrations

`rtb.storage.schema.MIGRATIONS` is the executable, append-only migration
source; `rtb.storage.schema.latest_version()` determines the latest version.
Consult them directly rather than copying a schema version number into docs.

## Historical delivery log

The complete original roadmap is preserved in the
[archived phase-by-phase delivery log](archive/roadmap-history.md). It is
frozen at 1.0.0 and is historical evidence, not current guidance.
