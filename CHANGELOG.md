# Changelog

All notable changes to this project are documented here, following
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
[Semantic Versioning](https://semver.org/).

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
