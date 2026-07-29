# Delta for Campaign Tick-Data Pinning

## MODIFIED Requirements

### Requirement: Snapshotting Fails Closed, Never Silently Under-Covers

`snapshot_tick_dataset()` MUST refuse, rather than return a partial or
empty snapshot, when the terminal directory does not exist, when
`bases/` is missing, is not a directory, or is itself a link; when no
file matches the symbol; when a matched file exceeds the per-file size
cap; or when the matched files together exceed the per-snapshot cap.

The traversal of `bases/` MUST classify every entry from an explicit
`lstat` performed by this module, and MUST NOT delegate the question of
an entry's kind to any helper that reports a failed classification as a
negative answer.

Classification MUST be a positive allowlist: an entry MUST be accepted
only when it is an ordinary directory (descended into) or an ordinary
regular file (a selection candidate). Every other outcome MUST be a
refusal — a failed `lstat`, any Windows reparse point of any tag, a
POSIX symbolic link, and any non-regular file such as a FIFO, socket, or
device node.

A refusal MUST apply wherever the entry sits under `bases/`, whether or
not its parent directory names the declared symbol, because an entry
this module could not classify may have been concealing cache files for
that symbol.

A directory that cannot be listed MUST refuse. The listing MUST be
drained inside the error handler, so that a failure raised while the
directory iterator advances is caught as well as a failure raised when
it is opened.

A refusal MUST raise a typed error from this module and MUST NOT skip
the offending entry.

The zero-match refusal remains required specifically because an empty
snapshot would compare equal to any other empty snapshot, and would
therefore report a successful verification while attesting nothing.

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
