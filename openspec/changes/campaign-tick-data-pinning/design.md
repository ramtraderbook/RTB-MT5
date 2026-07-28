# Design: Per-Campaign Tick-Data Pinning

## 1. Where the data actually lives, and what that forces

MT5 keeps its replayable price caches under the terminal's DATA
directory, in `bases/`:

- `bases/<Server>/ticks/<SYMBOL>/<...>` — the real-tick cache, replayed
  by `Model=4` ("every tick based on real ticks").
- `bases/<Server>/history/<Server>/<SYMBOL>/<...>` — the M1 bar cache,
  which every other `Model` (0 simulated ticks, 1 M1 OHLC, 2 open prices,
  3 math) is derived from.

Two consequences drive the whole design:

**1.1 The data directory must be DECLARED, never derived.**
`rtb.tester.backtest.run_backtest()` derives `terminal_dir =
Path(os.path.realpath(approved.path)).parent`. That is correct for
`/portable` launches (where the data directory IS the install directory)
and WRONG otherwise (where MT5 puts it under `%APPDATA%\MetaQuotes\
Terminal\<hash>\`). Guessing would produce a fingerprint over the wrong
tree — or, worse, over a tree that happens to exist and hash stably while
being irrelevant. So `snapshot_tick_dataset()` takes the directory as an
explicit argument and the driver seam takes it as an explicit parameter.
Same principle as change `rtb-flow-condition-scale-declaration`: declare
the thing, do not infer it.

**1.2 The layout must not be hardcoded.** Rather than encoding
`bases/*/ticks/<SYMBOL>` and `bases/*/history/*/<SYMBOL>` as two path
templates — which breaks the moment a broker/server name contains a
separator this codebase did not anticipate, and breaks SILENTLY by
matching nothing — enumeration uses ONE structural rule: walk `bases/`
and take every regular file whose **immediate parent directory name**
equals the symbol. That covers both caches above with no layout
knowledge, and covers any future per-symbol cache MT5 adds under the same
convention.

## 2. `rtb.tester.tickdata` — the snapshot primitive

Pure module: filesystem reads and `hashlib` only. No `subprocess`, no
`MetaTrader5`, no `sqlite3`, no research-terminal executable literal
(it must pass `test_tester_structural_guard.py` unchanged).

### 2.1 Surface

```python
TICK_DATASET_SNAPSHOT_VERSION = 1

@dataclass(frozen=True, slots=True)
class TickDatasetEntry:
    relative_path: str    # POSIX-rendered, relative to terminal_dir
    size_bytes: int
    sha256: str

@dataclass(frozen=True, slots=True)
class TickDatasetSnapshot:
    snapshot_version: int
    symbol: str
    entries: tuple[TickDatasetEntry, ...]

def snapshot_tick_dataset(terminal_dir, symbol) -> TickDatasetSnapshot
def canonical_tick_dataset_json(snapshot) -> str
def tick_dataset_sha256(canonical_json: str) -> str
```

`TICK_DATASET_SNAPSHOT_VERSION` versions the DOCUMENT shape independently
of `PRAGMA user_version`, exactly as `manifest.MANIFEST_VERSION` does.

### 2.2 Determinism

Entries are sorted by `relative_path`, which is unique, so the ordering
is total and stable. Paths are rendered with `PurePath.as_posix()` so a
snapshot taken on Windows and one taken anywhere else produce identical
bytes for identical trees — the fingerprint must not encode the
separator convention of the machine that took it.

Canonical JSON mirrors `campaign.manifest.canonical_manifest_json()`
exactly: `json.dumps(..., sort_keys=True, separators=(",", ":"),
allow_nan=False)`. Every value in the document is a `str` or an `int`;
there is no float anywhere, so `sanitize_non_finite()` has nothing to do
here and is deliberately not called (calling it would imply a float path
exists).

`tick_dataset_sha256()` hashes the UTF-8 bytes of that canonical string,
mirroring `manifest.package_sha256()`.

### 2.3 Coverage: the whole symbol footprint, not the campaign window

The snapshot is NOT restricted to the cache months overlapping the
campaign's `[train_start_utc, oos_end_utc]` window. Doing so would mean
parsing coverage out of cache filenames, and a filename this codebase
failed to parse would be EXCLUDED from the fingerprint — i.e. a parsing
gap would silently make the pin weaker. That is the permissive direction.

The cost of the chosen direction is a false positive: a `Model=1`
campaign is pinned to `.tkc` tick files its backtests never read, so a
tick-cache refresh will make it refuse. That is the conservative
direction and it is accepted deliberately — an over-strict refusal is
visible and recoverable, an under-strict pass is neither. Both directions
are stated in the module docstring so nobody later "optimises" the
false positive away without re-deciding the trade.

### 2.4 Fail-closed rules

Every one of these REFUSES rather than skips. A skipped file is a file
missing from the fingerprint, which weakens the pin without saying so.

| Condition | Outcome |
|---|---|
| `terminal_dir` is not an existing directory | `TickDataUnavailableError` |
| `bases/` missing or not a directory | `TickDataUnavailableError` |
| Zero files matched for `symbol` | `TickDataUnavailableError` |
| The walk ROOT (`bases/` itself) is a symlink or NTFS junction | `TickDataUnavailableError` |
| ANY entry encountered while walking `bases/` (directory or file, matching the declared symbol or not) is a symlink or NTFS junction | `TickDataUnavailableError` |
| A directory cannot be LISTED while walking `bases/` (a deny-ACL, an in-flight lock, or any other `OSError`) | `TickDataUnavailableError` |
| A matched file exceeds the per-file cap | `TickDataTooLargeError` |
| Matched files together exceed the total cap | `TickDataTooLargeError` |
| `symbol` is empty / not a `str` | `TickDataError` (base class, itself a `TesterError`/`Exception` subclass — NOT a `ValueError` subclass) |

**The two paragraphs that follow describe THIS change's own
implementation, which change `tickdata-owned-walk-classification` has
since superseded. They are kept as history and are NOT a description of
the current code** — see that change's `design.md` § 1 and § 2 for what
the walk does today. Concretely: the root is no longer validated with
`is_dir()` (it is classified from `os.lstat()`), the traversal is no
longer `os.walk(..., onerror=...)` (it is an owned `os.scandir()` stack),
and the link rule is no longer "symlink or junction" (it is Microsoft's
name-surrogate reparse-tag bit, plus the POSIX symlink).

*(historical)* The walk ROOT (`bases_dir`) is checked BEFORE the walk
starts: it is never itself an entry yielded by the walk, and `is_dir()`
(used to validate it exists) follows a symlink/junction transparently,
so an unchecked, redirected `bases/` would let the snapshot attest bytes
living outside the declared terminal directory while recording them
under `bases/...` relative paths — a redirect the caller never declared.
`terminal_dir` itself is deliberately NOT checked this way: the caller
declared that path explicitly, so following their own declaration is
not an undeclared redirect, unlike `bases/`. (That `terminal_dir`
carve-out is the one part of this paragraph that still holds today.)

*(historical)* Any symlink or NTFS junction encountered while WALKING
`bases/` — directory or file, whether or not it names the declared
symbol — also refuses the whole snapshot (checked before the parent-name
filter), closing the case where a symlinked DIRECTORY was previously
followed by `is_dir()` and then silently never descended into. The walk
itself uses `os.walk(..., onerror=...)` rather than `Path.rglob()`: a
directory `os.walk()`'s own `scandir()` cannot list (a deny-ACL, an
in-flight lock, any other `OSError`) is refused via the walk's `onerror`
callback, rather than silently omitted the way `Path.rglob()`'s internal
`try: ... except OSError: pass` around each `scandir()` call would allow.
Hardlinks remain undetectable at this layer; that residual is disclosed,
not claimed closed.

**Second disclosed residual — CLOSED by change
`tickdata-owned-walk-classification`.** This paragraph used to disclose
that silent omission was narrowed, not made impossible: `os.walk()`
routed a failed `scandir()`/`next()` to the `onerror` callback, but
wrapped its own per-entry `entry.is_dir()` in `except OSError: is_dir =
False` and routed THAT error nowhere; and `Path.is_symlink()`/
`Path.is_junction()` likewise returned `False` on an `OSError` instead of
raising. On a filesystem where `scandir()` returns entries without
inline type information (POSIX `DT_UNKNOWN`, e.g. a directory with
read-but-no-search permission), a real subdirectory could therefore be
misclassified as a file, pass the lstat-based symlink and junction
checks, be dropped by the parent-name filter, and take its whole subtree
out of the fingerprint while the snapshot still succeeded. That
description is no longer true and is kept here only for history, not as
a current statement of the code: leaving a disclosure in place once the
gap it describes has closed misinforms exactly as much as an overclaim
would. Change `tickdata-owned-walk-classification` replaced the
`os.walk()` traversal with an explicit `os.scandir()` stack this module
owns, classifying every entry from its own
`entry.stat(follow_symlinks=False)` as a positive allowlist (ordinary
directory or ordinary regular file; every other outcome, including a
failed lstat, refuses) — no stdlib helper that swallows a failed
classification into a negative answer is consulted anymore, so the
`DT_UNKNOWN` sliver described above cannot occur. See that change's own
`design.md` for the full rule and its `tasks.md` for the closing tests.

The **zero-match** rule is the load-bearing one. An empty snapshot would
be perfectly stable and would therefore MATCH another empty snapshot
taken against a terminal with no data at all — a pin that verifies
nothing while reporting success. It must be impossible to construct.

Symbol comparison is case-INSENSITIVE (`casefold()`). A case-sensitive
compare on a case-insensitive filesystem would under-match, which is
again the permissive direction.

### 2.5 Size caps

Hashing is streamed in 64 KiB chunks with a stat-before-read size bound,
copied from `campaign.manifest.hash_ea_source()` — the codebase's only
existing file-content hasher, so there is one streaming-hash idiom, not
two. Caps: 1 GiB per file, 16 GiB per snapshot, both named constants and
both refusals, never truncations. The cost is paid once per
`run_candidate_pipeline()` drive, not once per backtest.

## 3. Migration 020 — `campaign_tick_datasets`

Additive, `CREATE`-only. This is mandatory, not stylistic: from version
19 onward `schema._canonical_schema_sha256_after()` raises
`UnsupportedMigrationShapeError` for a migration whose DDL supersedes an
existing `sqlite_master` row, so an `ALTER TABLE campaigns ADD COLUMN`
is not available. A new table is the only shape this ledger accepts.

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

Three triggers, following `campaign_robustness_configs` (migration 013):
`_no_update`, `_no_delete`, and `_one_per_campaign_symbol` (an explicit
`BEFORE INSERT` refusal message layered on top of the `UNIQUE`
constraint, so the failure names the invariant rather than the index).
Every `RAISE(ABORT, ...)` uses a SINGLE string literal — no `||`
concatenation — per the standing SQLite-3.45-floor convention that
`test_storage_schema_migration_018.py`'s RAISE lint enforces.

### 3.1 Why `(campaign_id, symbol)` and not `campaign_id` alone

A campaign drives many candidates, and `artifacts.symbol` is a
per-candidate value. Keying on `campaign_id` alone would force a campaign
to be single-symbol, which nothing else in the schema asserts. Keying on
the pair pins each symbol the campaign ever touches, write-once,
independently — strictly more correct and no weaker.

## 4. `CampaignTickDatasetRepository.put_once()`

Shape copied from `CampaignRobustnessConfigRepository.put_once()`,
including its TOCTOU handling: read, insert-if-absent inside
`with transaction(conn)`, catch `sqlite3.IntegrityError`, re-read, and
run the SAME verify-compare the already-exists branch runs — so a
concurrent identical writer is a silent no-op and a concurrent DIFFERENT
writer still raises. `RobustnessConfigMismatchError` is imported locally
inside the method there for a real circular-import reason;
`TickDatasetMismatchError` is imported the same way for the same reason.

Comparison is on `snapshot_json` — the canonical bytes — with
`snapshot_sha256` checked too. The hash is stored for auditability and
cheap external comparison, never as the sole identity: a hash collision
argument aside, comparing the bytes is what actually decides, and the
hash disagreeing with bytes that agree is itself a defect worth
reporting.

## 5. Driver seam

One keyword-only parameter, `tick_pin_terminal_dir: Path | None = None`,
on `run_candidate_pipeline()`. `None` means the driver does not import,
call, stat, or hash anything — identical behaviour to today, which is
what keeps every existing test and the gated E2E path unchanged.

Placement: immediately AFTER the existing
`CampaignRobustnessConfigRepository.put_once()`, before the dispatch
loop. Both are "bind this campaign's invariants once, verify on every
later drive" writes and they belong together. After, not before, so the
existing config-binding refusal keeps its current precedence.

The symbol used is `binding.symbol` (`artifacts.symbol`) — the same value
the backtests themselves are run against, read from the same place, so
the pin cannot drift from what is actually replayed.

## 6. Residuals, stated

1. **The pin is opt-in.** A caller that does not pass
   `tick_pin_terminal_dir` gets today's behaviour. Closing that requires
   a campaign-creation-time declared terminal source, which does not
   exist — the identical residual `CampaignRobustnessConfigRepository`
   already documents for its own config row.
2. **First drive self-certifies.** Whatever dataset the first drive
   observes becomes canonical, because it arrived first. Same residual,
   same cause, same eventual fix (campaign-creation-time declaration).
3. **Detection, not prevention.** Stated in the proposal; restated in the
   module docstring and in `docs/ARCHITECTURE.md`. Nothing here stops MT5
   from changing the bytes.
4. **Over-inclusive coverage.** § 2.3. Deliberate, conservative
   direction, cost named.
