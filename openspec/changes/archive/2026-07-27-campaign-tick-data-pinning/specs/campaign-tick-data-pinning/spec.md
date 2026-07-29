# Delta for Campaign Tick-Data Pinning

## ADDED Requirements

### Requirement: A Tick-Dataset Snapshot Is Deterministic and Content-Addressed

`rtb.tester.tickdata.snapshot_tick_dataset()` MUST produce a snapshot of
the price-cache files a declared terminal data directory holds for a
declared symbol, where each entry carries the file's terminal-relative
path, its size in bytes, and the SHA-256 of its exact contents.

The terminal data directory MUST be supplied by the caller and MUST NOT
be derived from an executable path, because the data directory and the
install directory coincide only for `/portable` launches.

Enumeration MUST walk the `bases/` subtree and select every regular file
whose immediate parent directory name equals the symbol, compared
case-insensitively. It MUST NOT hardcode the tick-cache or history-cache
path templates.

Entries MUST be ordered by relative path, and relative paths MUST be
rendered with POSIX separators, so that identical trees produce
byte-identical snapshots regardless of the host that took them.

`canonical_tick_dataset_json()` MUST serialize the snapshot with sorted
keys, no insignificant whitespace, and `allow_nan=False`.
`tick_dataset_sha256()` MUST hash the UTF-8 bytes of that exact canonical
string.

#### Scenario: The same tree hashes identically twice

- GIVEN a terminal directory holding price-cache files for a symbol
- WHEN a snapshot is taken twice with no intervening change
- THEN both canonical JSON documents are byte-identical
- AND both digests are equal

#### Scenario: A one-byte content change changes the digest

- GIVEN a snapshot has been taken
- WHEN a single byte inside one cache file is changed, leaving its size unchanged
- THEN a fresh snapshot produces a different digest

#### Scenario: Entry order does not depend on filesystem walk order

- GIVEN cache files spread across several server and cache subdirectories
- WHEN a snapshot is taken
- THEN entries appear in ascending relative-path order

### Requirement: Snapshotting Fails Closed, Never Silently Under-Covers

`snapshot_tick_dataset()` MUST refuse, rather than return a partial or
empty snapshot, when the terminal directory does not exist, when `bases/`
is missing or is not a directory, when no file matches the symbol, when a
matched path is a symbolic link, when a matched file exceeds the per-file
size cap, or when the matched files together exceed the per-snapshot size
cap.

A refusal MUST raise a typed error from this module and MUST NOT skip the
offending file.

The zero-match refusal is required specifically because an empty snapshot
would compare equal to any other empty snapshot, and would therefore
report a successful verification while attesting nothing.

#### Scenario: No cached data for the symbol is a refusal

- GIVEN a terminal directory whose `bases/` subtree holds no directory named for the symbol
- WHEN a snapshot is requested
- THEN the call raises rather than returning a snapshot with no entries

#### Scenario: An oversized cache file is a refusal, not an omission

- GIVEN a matched cache file larger than the per-file cap
- WHEN a snapshot is requested
- THEN the call raises
- AND no snapshot omitting that file is returned

### Requirement: A Campaign's Tick Dataset Is Pinned Write-Once Per Symbol

Migration 020 MUST add a `campaign_tick_datasets` table holding, per
`(campaign_id, symbol)` pair, the canonical snapshot JSON, its SHA-256,
and the recording timestamp, protected against update and delete by
triggers, and admitting exactly one row per pair.

The migration MUST be additive at the `sqlite_master` row level —
`CREATE` statements only — and MUST NOT modify any prior migration
script. Every `RAISE(ABORT, ...)` in it MUST use a single string literal.

#### Scenario: A pinned row cannot be updated

- GIVEN a pinned tick-dataset row exists
- WHEN an UPDATE against it is attempted
- THEN the write is aborted by a trigger

#### Scenario: A pinned row cannot be deleted

- GIVEN a pinned tick-dataset row exists
- WHEN a DELETE against it is attempted
- THEN the write is aborted by a trigger

#### Scenario: A second row for the same campaign and symbol is refused

- GIVEN a pinned tick-dataset row exists for a campaign and symbol
- WHEN a second INSERT for that same pair is attempted
- THEN the write is aborted

#### Scenario: A different symbol in the same campaign pins independently

- GIVEN a campaign already has a pinned dataset for one symbol
- WHEN a dataset is pinned for a different symbol in that same campaign
- THEN the insert succeeds

### Requirement: Re-Pinning Verifies, and a Moved Dataset Is Refused

`CampaignTickDatasetRepository.put_once()` MUST insert the pin when none
exists for the `(campaign_id, symbol)` pair, and MUST otherwise re-read
the persisted row and require the supplied canonical JSON and SHA-256 to
equal the persisted values exactly.

A divergence MUST raise `rtb.campaign.errors.TickDatasetMismatchError`
and MUST NOT mutate any row. An identical re-pin MUST be a silent no-op
returning the persisted record.

The insert path MUST tolerate a concurrent first writer for the same
pair: an `IntegrityError` from the uniqueness guard MUST be resolved by
re-reading and applying the same verify-compare, so that an honest
concurrent writer succeeds and a divergent one still raises the typed
error.

#### Scenario: An unchanged dataset re-pins silently

- GIVEN a campaign and symbol already pinned to a dataset
- WHEN the same canonical snapshot is pinned again
- THEN the persisted record is returned and nothing is written

#### Scenario: A moved dataset refuses

- GIVEN a campaign and symbol already pinned to a dataset
- WHEN a snapshot with different canonical JSON is pinned
- THEN `TickDatasetMismatchError` is raised
- AND the persisted row is unchanged

#### Scenario: A concurrent identical first write is absorbed

- GIVEN two writers race to pin the same pair with identical snapshots
- WHEN the loser's INSERT violates the uniqueness guard
- THEN the loser re-reads, compares equal, and returns the persisted record
