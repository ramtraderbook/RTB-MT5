# Automatically Register Isolated Final Results

## Objective

Expose every repository-confined isolated campaign database in the graphical final-results catalogue once it contains an approved or rejected final evaluation, without copying evidence into `research.db` or mutating tracked configuration at runtime.

## Decisions

- Preserve one database per isolated campaign.
- Keep `research.db` unchanged; catalogue sources are read-only.
- Extend the existing explicit source registry with confined catalogue-time discovery under `backend/var/pilots`.
- A discovered database becomes visible only through the existing final-result qualification rules: approved with final OOS/package evidence, or rejected with failed final OOS.
- Preserve manually curated sources and deduplicate their database paths.
- Target the graphical multi-source final-results report used by the current five-result catalogue. The root-only React catalogue is outside this work unit unless tests prove it is the referenced surface.

## Tasks

### 1. Define and test confined source discovery

- [x] Add failing tests for registry schema, repository confinement, bounded pilot discovery, duplicate paths, malformed databases, and approved/rejected terminal visibility.
- [x] Implement typed discovery-root configuration and read-only source expansion without runtime writes to tracked files.
- [x] Confirm incomplete campaigns remain absent and unhealthy databases cannot hide healthy results.

### 2. Wire automatic discovery into the final-results catalogue

- [x] Configure `backend/var/pilots` as the automatic discovery root.
- [x] Feed discovered databases through the existing multi-source final-results projection and source-qualified detail routes.
- [x] Add the completed XTIUSD pilot as a real read-only acceptance case without hard-coding its identity.

### 3. Document and verify the operational contract

- [x] Document that isolated databases remain authoritative and appear automatically only after a qualifying terminal result.
- [x] Run focused backend/API tests, lint, and independent verification.
- [x] Record commit/review evidence when explicitly authorized.

## Non-goals

- Copying or merging campaign rows into `research.db`.
- Weakening final-result qualification rules.
- Automatically executing, retrying, or recovering campaigns.
- Scanning arbitrary paths outside configured repository-confined roots.
- Replacing the operational database or its existing API projections.

## Evidence

- Branch: `feat/auto-register-final-results`
- Work-unit commit: `f49a1126` (`feat(reporting): discover isolated final results`).
- Existing XTIUSD terminal evidence: `backend/var/pilots/20260922-xtiusd-h1-turtle-donchian-001/evidence/11-post-run-audit.json`
- Current manual registry: `config/final-results-sources.json`
- TDD: focused suite first failed on unsupported schema v2, then passed with 26 tests.
- Focused Ruff: passed.
- Full backend gate: 8,396 passed, 14 deselected, 0 failed.
- Independent real read-only acceptance: catalogue now contains 6 results (3 approved, 3 rejected); XTIUSD appears exactly once as rejected, while manually registered XAUUSD pilot 006 remains deduplicated.
- Live API acceptance after starting the API: `GET /final-results-report?limit=100&offset=0` returned HTTP 200 with the same 3 approved / 3 rejected totals and exactly one discovered XTIUSD result.
- Native review assessment was unavailable because unrelated untracked files require explicit declaration; RDD is disabled, so writer self-verification plus independent verification supplied the required evidence.
