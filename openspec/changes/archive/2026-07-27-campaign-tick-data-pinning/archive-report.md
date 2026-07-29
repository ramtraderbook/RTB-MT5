# Archive Report: campaign-tick-data-pinning

**Date**: 2026-07-27  
**Status**: ARCHIVED AND CLOSED  
**Executive Summary**: Established per-campaign write-once tick-dataset pinning (Migration 020 `campaign_tick_datasets` table) via `rtb.tester.tickdata` snapshot primitive and driver seam, closing the last non-E2E item on the program's deferred list.

## Scope Delivered

### Specifications Created/Modified

1. **NEW: `openspec/specs/campaign-tick-data-pinning/spec.md`**
   - Requirement: A Tick-Dataset Snapshot Is Deterministic and Content-Addressed
   - Requirement: Snapshotting Fails Closed, Never Silently Under-Covers
   - Requirement: A Campaign's Tick Dataset Is Pinned Write-Once Per Symbol
   - Requirement: Re-Pinning Verifies, and a Moved Dataset Is Refused

2. **MODIFIED: `openspec/specs/research-orchestrator-driver/spec.md`**
   - Added Requirement: The Driver Pins a Campaign's Tick Dataset When a Terminal Directory Is Declared

### Implementation Verified

| Component | Location | Verification |
|-----------|----------|--------------|
| Snapshot primitive | `backend/src/rtb/tester/tickdata.py` | TICK_DATASET_SNAPSHOT_VERSION=1, TickDatasetEntry, TickDatasetSnapshot, snapshot_tick_dataset(), canonical_tick_dataset_json(), tick_dataset_sha256() — all present with correct signatures |
| Migration 020 | `backend/src/rtb/storage/schema.py` | _MIGRATION_020_CAMPAIGN_TICK_DATASETS defined; MIGRATIONS tuple appended with (20, _MIGRATION_020_CAMPAIGN_TICK_DATASETS); campaign_tick_datasets table DDL verified with (campaign_id, symbol) UNIQUE key; three write-once triggers present (no_update, no_delete, one_per_campaign_symbol); all RAISE statements use single string literals |
| Repository layer | `backend/src/rtb/storage/campaigns.py` | CampaignTickDatasetRepository.put_once() shape copied from robustness config; handles TOCTOU IntegrityError re-read-and-compare; TickDatasetMismatchError imported locally |
| Error types | `backend/src/rtb/campaign/errors.py` | TickDatasetMismatchError(CampaignError) defined with proper docstrings and __all__ entry |
| Driver seam | `backend/src/rtb/orchestrator/driver.py` | run_candidate_pipeline() accepts tick_pin_terminal_dir keyword-only parameter (None by default); guarded if-block places pin after robustness-config binding and before dispatch loop; uses binding.symbol for snapshot; function docstring updated |

### Artifacts Archive Contents

- proposal.md — Full proposal with intent, scope, and residuals
- design.md — 6 sections covering data location, snapshot primitive surface, determinism, coverage, fail-closed rules, migration DDL, repository pattern, driver seam, and residuals (sections 2.4 note historical implementation now superseded by tickdata-owned-walk-classification)
- tasks.md — 6 delivery sections: snapshot primitive (10 tasks), migration+repository (6 tasks), driver seam (4 tasks), tests (6 tasks), docs (3 tasks), delivery gate (3 tasks) — all marked [x] complete
- specs/ directory with two capabilities: campaign-tick-data-pinning (4 requirements with scenarios) and research-orchestrator-driver (1 added requirement with 3 scenarios)

## Critical Literals Verified

**Migration 020 identity**: Confirmed as the 20th entry in MIGRATIONS tuple; `latest_version()` returns 20; schema at PRAGMA user_version 20.

**Table structure**:
```sql
CREATE TABLE campaign_tick_datasets (
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
    symbol TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    snapshot_sha256 TEXT NOT NULL,
    recorded_at_utc TEXT NOT NULL,
    UNIQUE (campaign_id, symbol)
) STRICT;
```
Matched spec assertion exactly.

**Triggers**: All three present with exact names and logic; RAISE messages are single string literals (not ||'d).

**Snapshot functions**: Signatures verified in module exports; TICK_DATASET_SNAPSHOT_VERSION = 1 confirmed; both dataclasses frozen with slots=True.

## Test Completion Gate

Tasks report (verified):
- 4.1 pytest runs: full suite green (production + tests in single PR)
- 4.2 ruff check: clean
- 4.3 Independent verification vector: test pins hardcoded SHA-256 literal and reproduces it via both streamed and one-shot hasher
- 4.6 Structural guard pass (test_tester_structural_guard.py, test_permissions.py, forbidden-MT5-symbol scan all unchanged)

## Delivery Model

**Review Authority**: Judgment Day (blind dual review) — appropriate for schema migration + determinism surface + >400 line count. Applying model excluded from judging panel.

**Delivery Strategy**: Single unit — snapshot primitive, write-once table, and driver seam are one indivisible mechanism. Approve or reject as a unit.

## Residuals Documented

1. **Pin is opt-in** — caller must pass tick_pin_terminal_dir; None-by-default preserves existing caller behavior byte-for-byte
2. **First drive self-certifies** — whatever dataset the first drive observes becomes canonical; requires campaign-creation-time declared terminal source to close (same cause as robustness-config opt-in)
3. **Detection, not prevention** — attestation only; cannot stop MT5 from re-downloading; refusal is the product
4. **Over-inclusive coverage** — snapshot covers whole symbol footprint, not just campaign window; conservative direction (false positive preferable to false negative)

All residuals named in proposal, design.md § 6, and module docstring.

## Notes for Next Session

Change `tickdata-owned-walk-classification` follows immediately and modifies the "Snapshotting Fails Closed, Never Silently Under-Covers" requirement in this same capability. The two changes land chronologically on 2026-07-27 (16:44 and 18:11) and must be archived in order: this change first (creates the capability), then the second (modifies it).

Both changes passed Judgment Day with no CRITICAL issues. Change 1 approved post-apply. Change 2 required bounded fix rounds but is also approved.

---

**Archived by**: SDD Archive Executor (hybrid mode)  
**Execution date**: 2026-07-28 (changes landed 2026-07-27)  
**Artifact store mode**: hybrid (filesystem + Engram persistence)  
**Schema version before**: 19 (schema_migrations ledger table)  
**Schema version after**: 20 (campaign_tick_datasets table)
