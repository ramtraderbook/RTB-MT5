# Campaign Tick-Data Pinning Specification

## Purpose

Establish per-campaign write-once tick-dataset pinning so a campaign's backtests are always replayed against the exact price-cache files they started with, not a moving/latest dataset that the terminal continuously re-downloads and revises.

## Requirements

### Requirement: A Tick-Dataset Snapshot Is Deterministic and Content-Addressed

`rtb.tester.tickdata.snapshot_tick_dataset()` MUST produce a snapshot of the price-cache files a declared terminal data directory holds for a declared symbol, where each entry carries the file's terminal-relative path, its size in bytes, and the SHA-256 of its exact contents.

The terminal data directory MUST be supplied by the caller and MUST NOT be derived from an executable path, because the data directory and the install directory coincide only for `/portable` launches.

Enumeration MUST walk the `bases/` subtree and select every regular file whose immediate parent directory name equals the symbol, compared case-insensitively. It MUST NOT hardcode the tick-cache or history-cache path templates.

Entries MUST be ordered by relative path, and relative paths MUST be rendered with POSIX separators, so that identical trees produce byte-identical snapshots regardless of the host that took them.

`canonical_tick_dataset_json()` MUST serialize the snapshot with sorted keys, no insignificant whitespace, and `allow_nan=False`. `tick_dataset_sha256()` MUST hash the UTF-8 bytes of that exact canonical string.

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

`snapshot_tick_dataset()` MUST refuse, rather than return a partial or empty snapshot, when the terminal directory does not exist, when `bases/` is missing, is not a directory, or is itself a link; when no file matches the symbol; when a matched file exceeds the per-file size cap; or when the matched files together exceed the per-snapshot cap.

The traversal of `bases/` MUST classify every entry from an explicit `lstat` performed by this module, and MUST NOT delegate the question of an entry's kind to any helper that reports a failed classification as a negative answer.

Classification MUST be a positive allowlist: an entry MUST be accepted only when it is an ordinary directory (descended into) or an ordinary regular file (a selection candidate). Every other outcome MUST be a refusal — a failed `lstat`, any Windows reparse point of any tag, a POSIX symbolic link, and any non-regular file such as a FIFO, socket, or device node.

A refusal MUST apply wherever the entry sits under `bases/`, whether or not its parent directory names the declared symbol, because an entry this module could not classify may have been concealing cache files for that symbol.

A directory that cannot be listed MUST refuse. The listing MUST be drained inside the error handler, so that a failure raised while the directory iterator advances is caught as well as a failure raised when it is opened.

A refusal MUST raise a typed error from this module and MUST NOT skip the offending entry.

The zero-match refusal is required specifically because an empty snapshot would compare equal to any other empty snapshot, and would therefore report a successful verification while attesting nothing.

#### Scenario: A non-regular file is refused rather than hashed

- GIVEN an entry under `bases/` that is neither a directory nor a regular file
- WHEN a snapshot is requested
- THEN the call raises
- AND the entry is never opened for hashing

#### Scenario: An unclassifiable entry is refused, not treated as a file

- GIVEN an entry under `bases/` whose `lstat` fails
- WHEN a snapshot is requested
- THEN the call raises
- AND the entry is not silently classified as a file and dropped by the symbol filter

#### Scenario: A directory misreported as a file does not cost its subtree

- GIVEN a real subdirectory that the platform's directory listing reports without type information
- WHEN a snapshot is requested
- THEN the module's own `lstat` classifies it as a directory and descends into it
- AND its cache files appear in the fingerprint

#### Scenario: A reparse point of any tag is refused

- GIVEN an entry under `bases/` carrying a non-zero Windows reparse tag
- WHEN a snapshot is requested
- THEN the call raises, whether or not that tag is a symbolic link or a mount-point junction

#### Scenario: An ordinary tree is unaffected

- GIVEN a `bases/` tree containing only ordinary directories and ordinary regular files
- WHEN a snapshot is taken
- THEN the matched file set, the canonical JSON and the digest are identical to those produced before this change

#### Scenario: A failure part-way through listing a directory still refuses

- GIVEN a directory whose listing opens successfully but fails while being read
- WHEN a snapshot is requested
- THEN the call raises rather than proceeding with the entries read so far

### Requirement: A Campaign's Tick Dataset Is Pinned Write-Once Per Symbol

Migration 020 MUST add a `campaign_tick_datasets` table holding, per `(campaign_id, symbol)` pair, the canonical evaluation-scoped manifest, its SHA-256, and recording time, protected against update/delete and admitting one row per pair. The manifest MUST remain bound to the immutable profile windows.

The migration MUST be additive at the `sqlite_master` row level and MUST NOT modify prior migrations. Every `RAISE(ABORT, ...)` MUST use one string literal.

(Previously: the row pinned an undifferentiated whole-symbol snapshot.)

#### Scenario: A pinned row cannot be updated
- GIVEN a pinned tick-dataset row exists
- WHEN an UPDATE is attempted
- THEN a trigger aborts it

#### Scenario: A pinned row cannot be deleted
- GIVEN a pinned tick-dataset row exists
- WHEN a DELETE is attempted
- THEN a trigger aborts it

#### Scenario: A second row for the same campaign and symbol is refused
- GIVEN a pinned row exists for a campaign and symbol
- WHEN another INSERT targets that pair
- THEN it is aborted

#### Scenario: A different symbol in the same campaign pins independently
- GIVEN one symbol is pinned
- WHEN another symbol is pinned in that campaign
- THEN the insert succeeds

### Requirement: Re-Pinning Verifies, and a Moved Dataset Is Refused

`CampaignTickDatasetRepository.put_once()` MUST insert the pin when none exists for the `(campaign_id, symbol)` pair, and MUST otherwise re-read the persisted row and require the supplied canonical JSON and SHA-256 to equal the persisted values exactly.

A divergence MUST raise `rtb.campaign.errors.TickDatasetMismatchError` and MUST NOT mutate any row. An identical re-pin MUST be a silent no-op returning the persisted record.

The insert path MUST tolerate a concurrent first writer for the same pair: an `IntegrityError` from the uniqueness guard MUST be resolved by re-reading and applying the same verify-compare, so that an honest concurrent writer succeeds and a divergent one still raises the typed error.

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

### Requirement: Research Requires a Declared Tick Source
Research drives MUST declare their terminal data source before dispatch.
#### Scenario: Missing
- GIVEN research work
- WHEN source is omitted
- THEN no process launches

### Requirement: Decisive Run Dataset Verification

The system MUST apply the evaluation-scoped tick manifest to Model 4 shortlist reevaluation, WFO training/validation, causal decisive observations, and final OOS. It MUST read every pinned range before and after each decisive run, independently prove consumed tick bytes, and bind all identities to the receipt. Model 1 M1-OHLC screening MUST instead bind separate reproducible bar-source identity and MUST NOT claim tick consumption. Relevant drift or unknown coverage MUST be `INCONCLUSIVE`; unrelated out-of-range maintenance MUST be ignored.

(Previously: decisive verification did not distinguish staged OHLC screening from Model 4 lineage.)

#### Scenario: Dataset remains stable
- GIVEN pre-run, consumed, and post-run scoped identities equal the pin
- WHEN evidence is recorded
- THEN dataset attestation is complete

#### Scenario: Screening evidence is classified
- GIVEN a Model 1 M1-OHLC screening attempt
- WHEN its dataset evidence is verified
- THEN bar identity is recorded separately and no decisive tick receipt is issued

#### Scenario: Cache changes during execution
- GIVEN a boundary, consumed byte, or binding differs or is unproven
- WHEN the run completes
- THEN it is `INCONCLUSIVE` and no promotion advances

### Requirement: Evaluation-Scoped Candidate Dataset Identity

A decisive pin MUST bind terminal/build, tester model, symbol contract, period, and every declared evaluation window to an exhaustive manifest of the exact file ranges and tick bytes that evaluation can consume. Unrelated MT5-maintained files or bytes proven outside those ranges MUST NOT affect candidate identity. Any unknown coverage MUST fail closed. Expanding a window MUST require a new immutable pin/profile; an existing identity MUST NOT widen.

#### Scenario: Exact evaluated scope is pinned
- GIVEN complete range and tick coverage for declared windows
- WHEN the pin is created
- THEN every consumed byte and binding contributes to its identity

#### Scenario: Unrelated current-year cache changes
- GIVEN MT5 changes bytes outside every declared window
- WHEN the candidate identity is rechecked
- THEN the identity remains unchanged

#### Scenario: Evaluation scope expands
- GIVEN a candidate has an immutable pin
- WHEN evaluation needs a new window or range
- THEN a new pin/profile is required before launch
