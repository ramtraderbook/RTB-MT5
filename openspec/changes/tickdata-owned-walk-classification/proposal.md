# Proposal: Own the Walk's Entry Classification

## Intent

Close the two follow-ups change `campaign-tick-data-pinning` recorded
against `rtb.tester.tickdata` (`design.md` § 2.4, and the RESIDUAL note
in `snapshot_tick_dataset()`'s own docstring). They look like two
unrelated gaps; they are one cause.

**F1 — non-regular files are neither hashed nor refused.** A FIFO,
socket, or device node whose immediate parent directory names the
declared symbol passes every filter (not a symlink, not a junction, not
a directory) and is handed to the streamed hasher, where a read can
block indefinitely rather than producing a typed refusal.

**F2 — the `DT_UNKNOWN` classification sliver.** `os.walk()` routes a
failed `scandir()` to its `onerror` callback, but it wraps its own
per-entry `entry.is_dir()` in `except OSError: is_dir = False` and
routes THAT error nowhere. On a filesystem where `scandir()` returns
entries without inline type information (POSIX `DT_UNKNOWN`, e.g. a
directory carrying read-but-no-search permission), a real subdirectory
is misclassified into `filenames`, passes the lstat-based symlink and
junction checks — which also return `False` on `OSError` rather than
raising — is dropped by the parent-name filter, and takes its entire
subtree out of the fingerprint while the snapshot still succeeds.

## The single cause

Every one of those swallows lives inside a stdlib helper this module
calls but does not control:

| Helper | What it hides |
|---|---|
| `os.walk()`'s internal `entry.is_dir()` | `OSError` → classified as a file, routed nowhere |
| `os.DirEntry.is_dir()` / `.is_file()` / `.is_symlink()` | `OSError` → `False` |
| `Path.is_symlink()` / `Path.is_junction()` | `OSError` → `False` |

A module whose whole contract is "a file missing from the fingerprint is
a file that weakens the pin without saying so" cannot delegate the
question *is this entry a file* to a helper that answers `False` when it
does not know.

## Scope

### In Scope

Replace the `os.walk()` traversal with an explicit `os.scandir()` stack
walk owned by this module, in which every entry is classified from ONE
explicit `lstat` whose failure is a refusal, and every outcome other
than "regular file" or "directory" is a refusal.

The refusal set becomes exhaustive rather than enumerated: instead of
listing the kinds of entry that are rejected, the walk accepts exactly
two kinds and refuses everything else — including kinds nobody
anticipated.

### Out of Scope

**Everything else in the module.** Selection (parent directory name
casefold-equals the symbol), the casefolded identity, the size caps, the
streamed hashing, the canonical JSON, the digest, the zero-match
refusal, the walk-root check and the storage/driver layers are all
untouched. This change moves WHERE classification happens, not WHAT is
selected: on a tree of ordinary directories and ordinary files — every
real MT5 `bases/` tree — the snapshot is byte-identical before and
after.

**The design residuals.** The opt-in seam and the first-drive
self-certification both need a campaign-creation-time declared terminal
source, which does not exist; over-inclusive coverage is a deliberate
conservative decision, not a defect; hardlinks stay undetectable.

## Why now

Both follow-ups were disclosed rather than fixed because closing them
was described as "re-implementing directory classification without the
stdlib's error-swallowing predicates". That description was right about
the method and wrong about the cost — `os.scandir()` already hands back
the `DirEntry` objects needed, and owning the classification is about
sixty lines. Leaving it open means the module's central claim stays
qualified by a footnote nobody reads at the call site.

## What this change deliberately does NOT claim

Hardlinks remain undetectable, and that stays disclosed. It is also the
weakest of the disclosed residuals and this change says so plainly: a
hardlinked cache file's bytes are still hashed at the path where it was
found, so it cannot hide data from the fingerprint the way a
symlinked DIRECTORY could. The channel that mattered was directories,
and directories are refused.
