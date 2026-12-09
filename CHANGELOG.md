# Changelog

All notable changes to this project are documented here, following
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
[Semantic Versioning](https://semver.org/).

## [1.2.0] - 2026-12-09

### Added

- Final-results Resumen with in-sample, OOS and comparison evidence, per-run trade metrics, and read-only sensitivity and Monte Carlo reference tables.
- Equity terminal with balance and drawdown panes, trade exploration, stagnation rankings, ruler, export, fullscreen and keyboard controls; results breakdowns and trade ledger.
- Optimization plateau surface and decision dossier, sensitivity stability matrix, and richer classic walk-forward fold tables and charts.
- Timeframe-aware walk-forward recommendations and opt-in funnel true walk-forward before OOS, with explicit Model4 budget admission.
- Funnel trial counts and deflated significance as visible search-cost evidence, not an OOS promotion gate.
- Portable EA31337 Stochastic research EA, with preparation tests and recorded mission closures.

### Changed

- New terminal mission preparation defaults to zone-median-v2; measured optimization grids and supported finalists are reported while existing campaign pins remain unchanged.
- Derived trade metrics are persisted after ingest, exposed read-only and backfilled through verified upgrade paths.
- Refreshed the pipeline atlas, interactive module explorer, report documentation and design references.

### Fixed

- Corrected trade metric session, position and month calculations; hardened write-once storage, upgrade handling and operational backups.
- Profile-bound Model1 dispatches use the captured account and reject conflicting account requests; funnel re-drives no longer re-emit the initial in-sample report.
- Retried the specific transient PowerShell thread-start failure during process inventory while retaining fail-closed behavior.
- Corrected final-results equity readings, drawdown and stagnation labels, fold identity and missing-value handling, and improved precision, responsive layouts and CSP-compatible rendering.

## [1.1.0] - 2026-12-06

### Added

- Cross-mission prior-attempt checks across configured isolated databases, with unresolved sources handled fail-closed.
- Portable research EAs: EA10 RSI2, EA11 BBRevert, EA13 HAStoch, EA31337-style RSI, DEMA and Pinbar, and chart-relative Asian range breakout.

### Changed

- Redesigned final-results reports with a stage rail, one panel per stage, a narrow-screen stage bar, and compact notes and chart statistics.
- Refreshed the pipeline atlas and added a modules and phases guide to the README.

### Fixed

- Corrected final-results stage synchronization, combined-period in-sample selection and stage-panel presentation.
- Retried transient tester IPC failures during market-data reads.
- Fixed the privacy pre-push scan to examine the commits being pushed and run as a plain script.

## [1.0.0] - 2026-11-30

First public release. It packages the capabilities developed privately since the project
started; detailed history lives in [docs/archive/roadmap-history.md](docs/archive/roadmap-history.md),
[openspec/changes/archive](openspec/changes/archive) and [odd/tasks](odd/tasks).

### Added

- **System A research factory**: single-candidate driver that walks a candidate from
  `GENERATED` to `APPROVED_FOR_DEMO`, `CANDIDATE_POSITIVE_INCONCLUSIVE` or rejection, with
  persisted state and resumable execution.
- **RTB-Flow authoring**: typed strategy designs, audited MQL5 kernel, static checks,
  compile, smoke and semantic verification with acceptance examples, and minting.
- **Execution-fidelity funnel**: Model1 exploration and optimization, ordered two-point
  shortlist, Model4 (real ticks) revalidation and a single write-once final OOS look.
- **Robustness**: walk-forward, parameter sensitivity and Monte Carlo resampling with a
  versioned risk policy, retained distributions and mandatory validated cost stress.
- **Strategy library**: immutable versions, durable verified source authority and reuse of
  one exact version across campaigns, symbols and timeframes.
- **Unattended mission runner** bound to explicit authorization, budgets and expiry.
- **Operator surfaces**: FastAPI backend, React operator UI, candidate dossiers, final-results
  catalogue across isolated databases and self-contained HTML reports.
- **MCP server** so a compatible LLM client can author and verify strategies under the same gates.
- **System B**: approved-package export and read-only audits against a frozen envelope.
- Storage with append-only migrations, attestation ledger and write-once guards.
- Public [research results ledger](research/README.md), documentation index and archive.

### Security

- Research and audit terminals structurally expose no trade or order-mutation capability.
- Professional evidence is signed with a locally protected HMAC authority.

### Changed

- Licensed under GNU AGPL-3.0-only.
- Documentation reorganized: current references in `docs/`, completed records in `docs/archive/`.
