# Delta for mcp-stdio-entrypoint

NOTE: `mcp-stdio-entrypoint` is not yet an `openspec/specs/` registry
capability — it currently exists only as a delta inside the still-
unarchived `mcp-server-launcher` change
(`openspec/changes/mcp-server-launcher/specs/mcp-stdio-entrypoint/spec.md`),
whose requirement "The Campaign-Usage Seam Refuses Rather Than
Fabricates" this delta supersedes. This delta stacks on that one; both
must be reconciled into the registry together when either archives.

## REMOVED Requirements

### Requirement: The Campaign-Usage Seam Refuses Rather Than Fabricates

(Reason: a real, database-derived `usage_fn` implementation now exists —
see the new capability `campaign-usage-computation` — so the launcher no
longer needs, or supplies, an honest refusal in its place.)
(Migration: see the ADDED requirement "The Campaign-Usage Seam Supplies
Real Computed Usage" below. `CampaignUsageUnavailableError` is retired or
repurposed per design; any test pinning the refusal envelope
(`backend/tests/test_mcp_launcher.py`) is replaced by tests pinning the
real computation.)

## ADDED Requirements

### Requirement: The Campaign-Usage Seam Supplies Real Computed Usage

The launcher MUST supply `freeze_and_mint`'s `usage_fn` with the real,
database-derived implementation (capability `campaign-usage-computation`)
instead of a refusal. The 5 authoring tools and 4 verify tools MUST
remain fully operational, unaffected by this seam either way.

#### Scenario: freeze_and_mint computes real usage instead of refusing

- GIVEN a `research` server launched by this entry point
- WHEN a client calls `freeze_and_mint` on an otherwise-mintable candidate
- THEN the call proceeds using real computed usage
- AND it does not raise `CampaignUsageUnavailableError`
- AND the mint either succeeds or is rejected via a typed `CampaignLimitExceededError`, never an operator-facing "seam unavailable" refusal

#### Scenario: authoring and verify tools are unaffected

- GIVEN the same `research` server
- WHEN a client calls any of the 5 authoring tools or 4 verify tools
- THEN each completes normally, independent of the `usage_fn` seam's behavior
