"""Per-campaign tick-dataset snapshot primitive (SDD change
`campaign-tick-data-pinning`) -- PURE functions only: filesystem reads
and `hashlib`, nothing else. No `subprocess`, no `MetaTrader5`, no
`sqlite3`, and no research-terminal executable literal anywhere in this
module (it must pass `test_tester_structural_guard.py` unchanged, the
same standing scan every other `rtb.tester` module not named
`process.py` is held to).

## What MT5 keeps under `bases/`, and which `Model` reads which cache

MT5 replays a Strategy Tester run from the terminal's own on-disk price
caches, under the terminal DATA directory's `bases/` subtree:

- `bases/<Server>/ticks/<SYMBOL>/<...>` -- the real-tick cache, replayed
  by `Model=4` ("every tick based on real ticks").
- `bases/<Server>/history/<Server>/<SYMBOL>/<...>` -- the M1 bar cache,
  which every OTHER `Model` (0 simulated ticks, 1 M1 OHLC, 2 open
  prices, 3 math) is derived from.

Both caches are MUTABLE: the running terminal re-downloads, extends, and
REVISES them from the broker at any time. `snapshot_tick_dataset()`
enumerates every file under `bases/` whose IMMEDIATE PARENT directory
name equals the declared symbol (case-insensitively) -- ONE structural
rule that covers both cache layouts above (and any future per-symbol
cache MT5 adds under the same convention) with no path-template
knowledge, rather than hardcoding `bases/*/ticks/<SYMBOL>` and
`bases/*/history/*/<SYMBOL>` as two separate templates that would break
silently the moment a broker/server name contains a separator this
codebase did not anticipate.

## Detection, not prevention

This module is an ATTESTATION primitive, not a lock. It proves that the
bytes a campaign's backtests replay against are the bytes observed at
snapshot time, or it refuses -- it cannot stop the terminal itself from
re-downloading or revising its own price caches between two snapshots.
Nothing here (nor anywhere this snapshot is consumed,
`rtb.storage.campaigns.CampaignTickDatasetRepository.put_once()`
included) makes the underlying MT5 cache files immutable; the write-once
guarantee is only ever over the PERSISTED SNAPSHOT, never the live
filesystem tree it was taken from.

## Classification: an owned, positive allowlist (SDD change `tickdata-owned-walk-classification`)

`bases/` is walked with an explicit `os.scandir()` stack this module
owns, not `os.walk()`. Every entry encountered anywhere under it --
whether or not it names the declared symbol, and whether it would have
been a directory or a file -- is classified from exactly ONE explicit
`entry.stat(follow_symlinks=False)` (an lstat, describing the entry
itself and never a symlink's target), and classification is a POSITIVE
ALLOWLIST: only an ordinary directory (descended into) or an ordinary
regular file (a selection candidate) is accepted. Every other outcome
REFUSES the whole snapshot rather than being silently skipped or
transparently followed -- a failed lstat, a Windows reparse tag that is
a NAME SURROGATE (`st_reparse_tag & _REPARSE_TAG_NAME_SURROGATE_MASK`,
Microsoft's own `IsReparseTagNameSurrogate` predicate -- mount-point
junctions and POSIX-style symlinks alike, and any other reparse tag
Windows defines that also carries the bit), a POSIX symbolic link, and
any non-regular entry kind (a FIFO, a socket, a device node, or any kind
nobody anticipated). Every non-surrogate tag this module has examined
(Windows Server Data Deduplication, WOF/system compression, a cloud
placeholder) is a storage FILTER rather than a redirect -- it resolves
to the same bytes at the same path -- so it is admitted back into the
allowlist rather than refused (Judgment Day round 1 fix: refusing ANY
non-zero tag was a false-refusal regression against files the
pre-change code hashed fine). That is NOT a universal claim about every
non-surrogate tag; see `_REPARSE_TAG_NAME_SURROGATE_MASK`'s own
docstring for the `IO_REPARSE_TAG_APPEXECLINK` edge and why such an
entry still fails CLOSED at the read. A
symlinked/junctioned directory cannot be descended into without
following it, so this module cannot know whether it hides cache files
for the declared symbol; a symlinked file (or a symlinked/junctioned
`bases/` itself) could point outside the terminal's own price-cache tree
entirely; and a non-regular file handed to the streamed hasher instead
of being refused could block a read indefinitely rather than producing a
typed refusal. `terminal_dir` itself is deliberately NOT checked this
way: the caller declared that path explicitly, so following their own
declaration is not an undeclared redirect, unlike `bases/`, which the
caller never names directly and which could therefore silently attest a
tree the caller's own declaration never named.

Every directory the walk cannot LIST at all (a deny-ACL, an in-flight
lock, or any other `PermissionError`/`OSError`) also REFUSES rather than
being silently omitted: the directory listing is drained
(`list(os.scandir(...))`) INSIDE the error handler, so a failure raised
either when the directory is opened OR while its iterator subsequently
advances is caught -- rather than relying on `Path.rglob()`'s internal
`try: ... except OSError: pass` around each `scandir()` call, which
would otherwise let an unreadable subtree vanish from the snapshot with
no exception ever reaching this module, while any OTHER file for the
symbol still matched and the snapshot reported success.

Because classification is now an exhaustive positive allowlist evaluated
from this module's own lstat, rather than delegated to stdlib helpers
(`os.walk()`'s internal `entry.is_dir()`, `Path.is_symlink()`,
`Path.is_junction()`) that each swallow a failed classification into a
negative answer, the `DT_UNKNOWN` sliver this module used to disclose as
an open residual (a real subdirectory misclassified as a file on a
filesystem returning entries without inline type information) is now
CLOSED: a failed or absent classification refuses, it is never treated
as "not a link, therefore a file". See
`snapshot_tick_dataset()`'s own docstring for the residual that remains
(the lstat-then-open TOCTOU window, which is not new and was already
absorbed) and the one that is disclosed rather than closed
(hardlinks, restated below).

This is disclosed here rather than left implicit because none of the
above is a complete closure of the "outside-tree channel": a
**hardlink** is indistinguishable from an ordinary file at this layer --
there is no filesystem-independent predicate for it -- and is therefore
NOT detected by this module. This is a PROVENANCE caveat, not an
under-coverage channel: a hardlinked cache file's bytes are still hashed
at the path under `bases/` where this walk found it, so a hardlink
cannot HIDE data from the fingerprint the way a symlinked directory
could -- it can only mean the same bytes are also reachable by another
path this module never sees. That residual is accepted, not hidden.

## Coverage: the whole symbol footprint, not the campaign window

The snapshot covers EVERY cached file for the symbol, not just the
cache files whose date range overlaps a particular campaign's
`[train_start_utc, oos_end_utc]` window. Narrowing it would require
parsing coverage out of cache filenames, and a filename this codebase
fails to parse would be silently EXCLUDED from the fingerprint -- a
parsing gap would weaken the pin without saying so, which is the
permissive direction this module never takes.

The cost of the chosen (over-inclusive) direction is a real false
positive: a `Model=1` (M1-OHLC) campaign is pinned to `.tkc` real-tick
files its own backtests never read, so an unrelated tick-cache refresh
for the same symbol will still make its pin refuse on the next drive.
That is the CONSERVATIVE direction, and it is accepted deliberately --
an over-strict refusal is visible and recoverable (an operator can
inspect why a pin diverged and decide what to do about it); an
under-strict silent pass is neither. Both directions are stated here so
a future change does not "optimise" the false positive away without
first re-deciding this trade explicitly.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from rtb.tester.errors import TickDataError, TickDataTooLargeError, TickDataUnavailableError

__all__ = [
    "TICK_DATASET_SNAPSHOT_VERSION",
    "TickDatasetEntry",
    "TickDatasetSnapshot",
    "DatasetWindow",
    "MinuteRange",
    "CoverageChunk",
    "CoverageWindow",
    "EvaluationDatasetManifestV2",
    "EvaluationDatasetManifestV3",
    "RealTickCoverage",
    "build_evaluation_dataset_manifest",
    "build_real_tick_coverage",
    "canonical_evaluation_manifest_json",
    "canonical_tick_dataset_json",
    "parse_evaluation_dataset_manifest",
    "require_real_tick_coverage",
    "require_evaluation_window",
    "snapshot_tick_dataset",
    "tick_dataset_sha256",
]

TICK_DATASET_SNAPSHOT_VERSION = 1
EVALUATION_DATASET_MANIFEST_VERSION = 2
_SHA256_HEX = frozenset("0123456789abcdef")
"""This DOCUMENT's own schema version -- bumped only if the shape of the
snapshot dict itself ever changes, independent of `rtb.storage.schema`'s
`PRAGMA user_version` (which tracks the DATABASE schema, not this
in-memory/JSON document shape) -- mirrors
`rtb.campaign.manifest.MANIFEST_VERSION`'s exact role."""

_HASH_CHUNK_SIZE_BYTES = 64 * 1024
"""64 KiB streamed read chunks, mirroring
`rtb.campaign.manifest.hash_ea_source()`'s own chunking -- this
codebase's one existing file-content-hashing idiom, reused rather than
inventing a second one."""

_MAX_FILE_SIZE_BYTES = 1 * 1024 * 1024 * 1024
"""1 GiB per matched cache file. A refusal (`TickDataTooLargeError`),
never a truncation -- a truncated hash would silently attest less than
the file actually contains."""

_MAX_SNAPSHOT_SIZE_BYTES = 16 * 1024 * 1024 * 1024
"""16 GiB total across every matched file in one snapshot. Paid once per
`run_candidate_pipeline()` drive, not once per backtest -- a refusal
(`TickDataTooLargeError`), never a truncation, for the same reason as
`_MAX_FILE_SIZE_BYTES` above."""

_OBSERVED_TICK_MINUTE_BLOCK_SIZE = 500_000
"""Bound the temporary minute-ID vector and its per-block unique result."""

_REPARSE_TAG_NAME_SURROGATE_MASK = 0x20000000
"""Bit 0x20000000 of `st_reparse_tag` is Microsoft's own
`IsReparseTagNameSurrogate` predicate: it is set exactly for a reparse
tag that stands in for ANOTHER named path -- `IO_REPARSE_TAG_SYMLINK`
(0xA000000C) and `IO_REPARSE_TAG_MOUNT_POINT` (0xA0000003) both carry
it. Every non-surrogate tag this module has examined -- Windows Server
Data Deduplication, WOF/system compression, cloud-placeholder tags -- is
a storage FILTER, not a redirect: the bytes it exposes live at the SAME
path the walk is already looking at. That is NOT a universal claim
about every non-surrogate tag Windows defines: `IO_REPARSE_TAG_APPEXECLINK`
(0x8000001B) does not carry the name-surrogate bit, yet stands in for
another executable path, and is a documented edge whose classification
is CONTESTED (Judgment Day round 2's two judges examined it and did not
converge). Neither reading matters operationally: CPython's `open()`
cannot open a file whose reparse tag no filter handles
(`ERROR_CANT_ACCESS_FILE`), so such an entry fails CLOSED at the read
regardless -- `_hash_streamed()`'s own `OSError` handler turns that into
a typed refusal. No such entry is expected under an MT5 `bases/` tree.
This is the correct line -- refusing on ANY non-zero tag (the rule this
replaces, SDD change `tickdata-owned-walk-classification` Judgment Day
round 1 fix) was a false-refusal REGRESSION: it also refused
`IO_REPARSE_TAG_DEDUP` (0x80000013 -- Windows Server Data Deduplication,
a shipping volume feature on Windows Server 2022, the platform this
project runs on), `IO_REPARSE_TAG_WOF` (system compression, `compact
/exe`), and cloud-placeholder tags (OneDrive / Known Folder Move) even
though every one of those resolves to the SAME bytes at the SAME path --
turning a working MT5 install into an unconditional refusal, when the
pre-change code hashed these files fine. An UNKNOWN tag that DOES carry
this bit is still refused: the predicate checks the BIT, not an
enumerated list of tags, so it stays fail-closed for every name
surrogate Windows defines today and any it defines later."""


@dataclass(frozen=True, slots=True)
class TickDatasetEntry:
    """One matched cache file: its terminal-relative path (POSIX
    separators, so a snapshot taken on Windows and one taken anywhere
    else produce byte-identical documents for identical trees), its
    size in bytes as actually read, and the sha256 of its exact
    contents."""

    relative_path: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True, slots=True)
class TickDatasetSnapshot:
    """The full snapshot for one `(terminal_dir, symbol)` pair --
    `entries` is sorted by `relative_path` (unique, so the ordering is
    total and stable) and is never empty (see the zero-match refusal in
    `snapshot_tick_dataset()` below).

    `symbol` is the CASEFOLDED symbol (`str.casefold()`), never the
    caller's original-case argument -- because the matcher in
    `snapshot_tick_dataset()` is already case-insensitive, an identity
    that were NOT would let one dataset carry two divergent canonical
    pins: `'EURUSD'` and `'eurusd'` select byte-identical cache files
    but, with an original-case identity, would serialize to two
    DIFFERENT canonical JSON documents, and a repository keying on that
    string (`rtb.storage.campaigns.CampaignTickDatasetRepository`,
    which uses SQLite's default BINARY collation) would then accept two
    independent write-once rows for what is genuinely a single dataset
    -- defeating the write-once guarantee that table exists for."""

    snapshot_version: int
    symbol: str
    entries: tuple[TickDatasetEntry, ...]


@dataclass(frozen=True, slots=True, order=True)
class DatasetWindow:
    start_utc: str
    end_utc: str
    count: int
    tick_sha256: str


@dataclass(frozen=True, slots=True)
class EvaluationDatasetManifestV2:
    manifest_version: int
    terminal_id: str
    terminal_build: int
    model: int
    symbol: str
    symbol_contract_sha256: str
    period: str
    windows: tuple[DatasetWindow, ...]


@dataclass(frozen=True, slots=True, order=True)
class MinuteRange:
    start_utc: str
    end_utc: str


@dataclass(frozen=True, slots=True, order=True)
class CoverageChunk:
    start_utc: str
    end_utc: str
    tradable_minutes: int
    covered_minutes: int
    tick_count: int
    tick_sha256: str


@dataclass(frozen=True, slots=True, order=True)
class CoverageWindow:
    start_utc: str
    end_utc: str
    tradable_minutes: int
    covered_minutes: int
    missing_ranges: tuple[MinuteRange, ...]
    chunks: tuple[CoverageChunk, ...]


@dataclass(frozen=True, slots=True)
class RealTickCoverage:
    coverage_version: int
    windows: tuple[CoverageWindow, ...]


@dataclass(frozen=True, slots=True)
class EvaluationDatasetManifestV3:
    manifest_version: int
    terminal_id: str
    terminal_build: int
    model: int
    symbol: str
    symbol_contract_sha256: str
    period: str
    windows: tuple[DatasetWindow, ...]
    real_tick_coverage: RealTickCoverage


def _canonical_utc(value: str) -> tuple[str, datetime]:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise TickDataError("evaluation window bounds must be canonical UTC") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != UTC.utcoffset(parsed):
        raise TickDataError("evaluation window bounds must be canonical UTC")
    canonical = parsed.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    if value != canonical:
        raise TickDataError("evaluation window bounds must be canonical UTC")
    return canonical, parsed


def _digest(name: str, value: object) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(char not in _SHA256_HEX for char in value)
    ):
        raise TickDataError(f"{name} must be a lowercase SHA-256 digest")
    return value


def canonical_evaluation_manifest_json(
    manifest: EvaluationDatasetManifestV2 | EvaluationDatasetManifestV3,
) -> str:
    payload = {
        "manifest_version": manifest.manifest_version,
        "terminal_id": manifest.terminal_id,
        "terminal_build": manifest.terminal_build,
        "model": manifest.model,
        "symbol": manifest.symbol,
        "symbol_contract_sha256": manifest.symbol_contract_sha256,
        "period": manifest.period,
        "windows": [
            {
                "start_utc": window.start_utc,
                "end_utc": window.end_utc,
                "count": window.count,
                "tick_sha256": window.tick_sha256,
            }
            for window in manifest.windows
        ],
    }
    if isinstance(manifest, EvaluationDatasetManifestV3):
        payload["real_tick_coverage"] = {
            "coverage_version": manifest.real_tick_coverage.coverage_version,
            "windows": [
                {
                    "start_utc": window.start_utc,
                    "end_utc": window.end_utc,
                    "tradable_minutes": window.tradable_minutes,
                    "covered_minutes": window.covered_minutes,
                    "missing_ranges": [
                        {"start_utc": item.start_utc, "end_utc": item.end_utc}
                        for item in window.missing_ranges
                    ],
                    "chunks": [
                        {
                            "start_utc": chunk.start_utc,
                            "end_utc": chunk.end_utc,
                            "tradable_minutes": chunk.tradable_minutes,
                            "covered_minutes": chunk.covered_minutes,
                            "tick_count": chunk.tick_count,
                            "tick_sha256": chunk.tick_sha256,
                        }
                        for chunk in window.chunks
                    ],
                }
                for window in manifest.real_tick_coverage.windows
            ],
        }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)


def parse_evaluation_dataset_manifest(
    value: str, *, decisive: bool = False
) -> EvaluationDatasetManifestV2 | EvaluationDatasetManifestV3:
    def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, item in pairs:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = item
        return result

    try:
        payload = json.loads(value, object_pairs_hook=unique, parse_constant=lambda _value: None)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise TickDataError("evaluation dataset manifest is malformed") from exc
    if not isinstance(payload, dict) or payload.get("manifest_version") not in {2, 3}:
        message = "decisive evaluation requires evaluation dataset manifest v2 or v3"
        raise TickDataError(message if decisive else "evaluation dataset manifest is malformed")
    required = {
        "manifest_version",
        "terminal_id",
        "terminal_build",
        "model",
        "symbol",
        "symbol_contract_sha256",
        "period",
        "windows",
    }
    if set(payload) != required | (
        {"real_tick_coverage"} if payload["manifest_version"] == 3 else set()
    ):
        raise TickDataError("evaluation dataset manifest has incomplete bindings")
    if (
        not isinstance(payload["terminal_id"], str)
        or not payload["terminal_id"]
        or type(payload["terminal_build"]) is not int
        or payload["terminal_build"] <= 0
        or payload["model"] != 4
        or not isinstance(payload["symbol"], str)
        or not payload["symbol"]
        or payload["symbol"] != payload["symbol"].casefold()
        or not isinstance(payload["period"], str)
        or not payload["period"]
        or not isinstance(payload["windows"], list)
        or not payload["windows"]
    ):
        raise TickDataError("evaluation dataset manifest has incomplete bindings")
    contract = _digest("symbol_contract_sha256", payload["symbol_contract_sha256"])
    windows: list[DatasetWindow] = []
    for item in payload["windows"]:
        if not isinstance(item, dict) or set(item) != {
            "start_utc",
            "end_utc",
            "count",
            "tick_sha256",
        }:
            raise TickDataError("evaluation dataset manifest window is malformed")
        start, start_dt = _canonical_utc(item["start_utc"])
        end, end_dt = _canonical_utc(item["end_utc"])
        if start_dt >= end_dt or type(item["count"]) is not int or item["count"] <= 0:
            raise TickDataError("evaluation dataset manifest window is incomplete")
        windows.append(
            DatasetWindow(start, end, item["count"], _digest("tick_sha256", item["tick_sha256"]))
        )
    ordered = tuple(sorted(windows))
    if len(set((item.start_utc, item.end_utc) for item in ordered)) != len(ordered):
        raise TickDataError("evaluation dataset manifest contains duplicate windows")
    manifest: EvaluationDatasetManifestV2 | EvaluationDatasetManifestV3
    if payload["manifest_version"] == 2:
        manifest = EvaluationDatasetManifestV2(
            2,
            payload["terminal_id"],
            payload["terminal_build"],
            4,
            payload["symbol"],
            contract,
            payload["period"],
            ordered,
        )
    else:
        manifest = EvaluationDatasetManifestV3(
            3,
            payload["terminal_id"],
            payload["terminal_build"],
            4,
            payload["symbol"],
            contract,
            payload["period"],
            ordered,
            _parse_real_tick_coverage(payload["real_tick_coverage"], ordered),
        )
    if canonical_evaluation_manifest_json(manifest) != value:
        raise TickDataError("evaluation dataset manifest is not canonical")
    return manifest


def _parse_real_tick_coverage(
    value: object,
    dataset_windows: tuple[DatasetWindow, ...],
) -> RealTickCoverage:
    if not isinstance(value, dict) or set(value) != {"coverage_version", "windows"}:
        raise TickDataError("real-tick coverage is malformed")
    if value["coverage_version"] != 1 or not isinstance(value["windows"], list):
        raise TickDataError("real-tick coverage is malformed")
    if len(value["windows"]) != len(dataset_windows):
        raise TickDataError("real-tick coverage windows do not match dataset windows")
    parsed: list[CoverageWindow] = []
    for item, dataset in zip(value["windows"], dataset_windows, strict=True):
        if not isinstance(item, dict) or set(item) != {
            "start_utc",
            "end_utc",
            "tradable_minutes",
            "covered_minutes",
            "missing_ranges",
            "chunks",
        }:
            raise TickDataError("real-tick coverage window is malformed")
        start, start_dt = _canonical_utc(item["start_utc"])
        end, end_dt = _canonical_utc(item["end_utc"])
        if (
            (start, end) != (dataset.start_utc, dataset.end_utc)
            or any(
                type(item[name]) is not int or item[name] < 0
                for name in ("tradable_minutes", "covered_minutes")
            )
            or item["covered_minutes"] > item["tradable_minutes"]
        ):
            raise TickDataError("real-tick coverage binding is incomplete")
        missing = _parse_missing_ranges(item["missing_ranges"], start_dt, end_dt)
        chunks = _parse_coverage_chunks(item["chunks"], start_dt, end_dt)
        if (
            sum(
                int(
                    (
                        datetime.fromisoformat(entry.end_utc.replace("Z", "+00:00"))
                        - datetime.fromisoformat(entry.start_utc.replace("Z", "+00:00"))
                    ).total_seconds()
                    // 60
                )
                for entry in missing
            )
            != item["tradable_minutes"] - item["covered_minutes"]
            or sum(chunk.tradable_minutes for chunk in chunks) != item["tradable_minutes"]
            or sum(chunk.covered_minutes for chunk in chunks) != item["covered_minutes"]
        ):
            raise TickDataError("real-tick coverage counts are inconsistent")
        parsed.append(
            CoverageWindow(
                start, end, item["tradable_minutes"], item["covered_minutes"], missing, chunks
            )
        )
    if len(parsed) != len(dataset_windows):
        raise TickDataError("real-tick coverage windows do not match dataset windows")
    return RealTickCoverage(1, tuple(parsed))


def _parse_missing_ranges(value: object, start: datetime, end: datetime) -> tuple[MinuteRange, ...]:
    if not isinstance(value, list):
        raise TickDataError("real-tick coverage missing ranges are malformed")
    result: list[MinuteRange] = []
    prior_end: datetime | None = None
    for item in value:
        if not isinstance(item, dict) or set(item) != {"start_utc", "end_utc"}:
            raise TickDataError("real-tick coverage missing ranges are malformed")
        item_start, start_dt = _canonical_utc(item["start_utc"])
        item_end, end_dt = _canonical_utc(item["end_utc"])
        if (
            start_dt < start
            or (prior_end is not None and start_dt <= prior_end)
            or end_dt <= start_dt
            or end_dt > end
            or start_dt.second
            or end_dt.second
        ):
            raise TickDataError("real-tick coverage missing ranges are malformed")
        result.append(MinuteRange(item_start, item_end))
        prior_end = end_dt
    return tuple(result)


def _parse_coverage_chunks(
    value: object, start: datetime, end: datetime
) -> tuple[CoverageChunk, ...]:
    if not isinstance(value, list) or not value:
        raise TickDataError("real-tick coverage chunks are malformed")
    result: list[CoverageChunk] = []
    cursor = start
    for item in value:
        if not isinstance(item, dict) or set(item) != {
            "start_utc",
            "end_utc",
            "tradable_minutes",
            "covered_minutes",
            "tick_count",
            "tick_sha256",
        }:
            raise TickDataError("real-tick coverage chunks are malformed")
        item_start, start_dt = _canonical_utc(item["start_utc"])
        item_end, end_dt = _canonical_utc(item["end_utc"])
        if (
            start_dt != cursor
            or end_dt <= start_dt
            or any(
                type(item[name]) is not int or item[name] < 0
                for name in ("tradable_minutes", "covered_minutes", "tick_count")
            )
            or item["covered_minutes"] > item["tradable_minutes"]
        ):
            raise TickDataError("real-tick coverage chunks are malformed")
        result.append(
            CoverageChunk(
                item_start,
                item_end,
                item["tradable_minutes"],
                item["covered_minutes"],
                item["tick_count"],
                _digest("tick_sha256", item["tick_sha256"]),
            )
        )
        cursor = end_dt
    if cursor != end:
        raise TickDataError("real-tick coverage chunks do not span window")
    return tuple(result)


def build_evaluation_dataset_manifest(
    copy_ticks_range: object,
    *,
    terminal_id: str,
    terminal_build: int,
    model: int,
    symbol: str,
    symbol_contract_sha256: str,
    period: str,
    windows: object,
) -> EvaluationDatasetManifestV2:
    from rtb.tester.attestation import copy_ticks_range_evidence

    if model != 4:
        raise TickDataError("evaluation dataset manifest requires Model 4")
    identities: list[DatasetWindow] = []
    try:
        requested = tuple(windows)  # type: ignore[arg-type]
    except TypeError as exc:
        raise TickDataError("evaluation windows are malformed") from exc
    for bounds in requested:
        try:
            raw_start, raw_end = bounds
        except (TypeError, ValueError) as exc:
            raise TickDataError("evaluation windows are malformed") from exc
        start, start_dt = _canonical_utc(raw_start)
        end, end_dt = _canonical_utc(raw_end)
        if start_dt >= end_dt:
            raise TickDataError("evaluation window bounds must be ordered")
        evidence = copy_ticks_range_evidence(
            copy_ticks_range,
            symbol=symbol,
            start_utc=start_dt,
            end_utc=end_dt,
            selection_flags=-1,
        )
        if evidence.count <= 0:
            raise TickDataError("evaluation window has no independently observed ticks")
        identities.append(DatasetWindow(start, end, evidence.count, evidence.digest))
    candidate = EvaluationDatasetManifestV2(
        2,
        terminal_id,
        terminal_build,
        model,
        symbol.casefold(),
        _digest("symbol_contract_sha256", symbol_contract_sha256),
        period,
        tuple(sorted(identities)),
    )
    return parse_evaluation_dataset_manifest(
        canonical_evaluation_manifest_json(candidate), decisive=True
    )


def require_real_tick_coverage(
    manifest: EvaluationDatasetManifestV2 | EvaluationDatasetManifestV3,
) -> RealTickCoverage:
    if not isinstance(manifest, EvaluationDatasetManifestV3):
        raise TickDataError("evaluation dataset manifest lacks real-tick coverage evidence")
    return manifest.real_tick_coverage


def build_real_tick_coverage(
    copy_ticks_range: object,
    *,
    symbol: str,
    windows: object,
    chunk_days: int = 31,
    progress: object | None = None,
) -> RealTickCoverage:
    """Stream each supplied M1 window against bounded raw CopyTicksRange observations."""
    if type(chunk_days) is not int or chunk_days <= 0:
        raise TickDataError("real-tick coverage chunk_days must be positive")
    try:
        requested = tuple(windows)  # type: ignore[arg-type]
    except TypeError as exc:
        raise TickDataError("real-tick coverage windows are malformed") from exc
    coverage: list[CoverageWindow] = []
    for item in requested:
        try:
            raw_start, raw_end, raw_minutes = item
        except (TypeError, ValueError) as exc:
            raise TickDataError("real-tick coverage windows are malformed") from exc
        coverage.append(
            _cover_real_tick_window(
                copy_ticks_range,
                symbol,
                raw_start,
                raw_end,
                raw_minutes,
                chunk_days,
                progress,
            )
        )
    coverage.sort()
    if not coverage or len({(item.start_utc, item.end_utc) for item in coverage}) != len(coverage):
        raise TickDataError("real-tick coverage windows are malformed")
    return RealTickCoverage(1, tuple(coverage))


def _cover_real_tick_window(
    copy_ticks_range: object,
    symbol: str,
    raw_start: object,
    raw_end: object,
    raw_minutes: object,
    chunk_days: int,
    progress: object | None,
) -> CoverageWindow:
    start_text, start = _canonical_utc(raw_start)
    end_text, end = _canonical_utc(raw_end)
    if start >= end:
        raise TickDataError("real-tick coverage bounds must be ordered")
    try:
        minutes = iter(raw_minutes)  # type: ignore[arg-type]
    except TypeError as exc:
        raise TickDataError("tradable M1 minutes are malformed") from exc
    pending = _next_tradable_minute(minutes, start, end, None)
    chunks: list[CoverageChunk] = []
    missing: list[MinuteRange] = []
    missing_start: datetime | None = None
    missing_end: datetime | None = None
    tradable_total = covered_total = 0
    from rtb.tester.mql_tick_reader import MqlTickCarryForward
    from rtb.tester.provider_diagnostics import balanced_tick_windows

    carry_forward = MqlTickCarryForward()
    for cursor, inclusive_end in balanced_tick_windows(
        start, end - timedelta(milliseconds=1), chunk_days=chunk_days
    ):
        chunk_end = inclusive_end + timedelta(milliseconds=1)
        chunk_minutes: list[datetime] = []
        while pending is not None and pending < chunk_end:
            chunk_minutes.append(pending)
            pending = _next_tradable_minute(minutes, start, end, chunk_minutes[-1])
        rows: object | None = None

        def capture(*args: object) -> object:
            nonlocal rows
            rows = copy_ticks_range(*args)  # type: ignore[operator]
            return rows

        from rtb.tester.attestation import copy_ticks_range_evidence

        evidence = copy_ticks_range_evidence(
            capture,
            symbol=symbol,
            start_utc=cursor,
            end_utc=chunk_end,
            selection_flags=-1,
            carry_forward=carry_forward,
        )
        tick_minutes = _observed_tick_minutes(rows, cursor, chunk_end)
        covered = 0
        for minute in chunk_minutes:
            if minute in tick_minutes:
                covered += 1
                if missing_start is not None:
                    missing.append(MinuteRange(_utc_text(missing_start), _utc_text(missing_end)))
                    missing_start = missing_end = None
            elif missing_start is None:
                missing_start, missing_end = minute, minute + timedelta(minutes=1)
            elif minute == missing_end:
                missing_end = minute + timedelta(minutes=1)
            else:
                missing.append(MinuteRange(_utc_text(missing_start), _utc_text(missing_end)))
                missing_start, missing_end = minute, minute + timedelta(minutes=1)
        chunk = CoverageChunk(
            _utc_text(cursor),
            _utc_text(chunk_end),
            len(chunk_minutes),
            covered,
            evidence.count,
            evidence.digest,
        )
        chunks.append(chunk)
        if progress is not None:
            progress(chunk.start_utc, chunk.end_utc, len(chunks) - 1, chunk.tick_count)
        tradable_total += len(chunk_minutes)
        covered_total += covered
    if pending is not None:
        raise TickDataError("tradable M1 minute is outside coverage window")
    if missing_start is not None:
        missing.append(MinuteRange(_utc_text(missing_start), _utc_text(missing_end)))
    return CoverageWindow(
        start_text, end_text, tradable_total, covered_total, tuple(missing), tuple(chunks)
    )


def _next_tradable_minute(
    values: object,
    start: datetime,
    end: datetime,
    prior: datetime | None,
) -> datetime | None:
    try:
        value = next(values)  # type: ignore[arg-type]
    except StopIteration:
        return None
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() != UTC.utcoffset(value)
    ):
        raise TickDataError("tradable M1 minutes must be UTC datetimes")
    minute = value.astimezone(UTC)
    if (
        minute.second
        or minute.microsecond
        or not start <= minute < end
        or (prior is not None and minute <= prior)
    ):
        raise TickDataError("tradable M1 minutes must be ordered unique whole minutes")
    return minute


def _observed_tick_minutes(rows: object | None, start: datetime, end: datetime) -> set[datetime]:
    if rows is None or type(rows).__name__ == "TickStreamEvidence":
        raise TickDataError("real-tick coverage requires raw CopyTicksRange rows")
    names = getattr(getattr(rows, "dtype", None), "names", None)
    if names is not None:
        import numpy

        if isinstance(rows, numpy.ndarray) and rows.ndim == 1:
            try:
                field_dtype = rows.dtype.fields["time_msc"][0]
                if not numpy.issubdtype(field_dtype, numpy.integer):
                    raise TickDataError("CopyTicksRange row is incomplete")
                minute_ids: set[int] = set()
                values = rows["time_msc"]
                for offset in range(0, len(values), _OBSERVED_TICK_MINUTE_BLOCK_SIZE):
                    block = values[offset : offset + _OBSERVED_TICK_MINUTE_BLOCK_SIZE] // 60_000
                    minute_ids.update(int(value) for value in numpy.unique(block))
                result = {
                    datetime.fromtimestamp(minute * 60, UTC) for minute in minute_ids
                }
            except (KeyError, TypeError, ValueError, OSError) as exc:
                raise TickDataError("CopyTicksRange row is incomplete") from exc
            if not all(start <= item < end for item in result):
                raise TickDataError("CopyTicksRange returned a row outside coverage chunk")
            return result
    try:
        values = rows["time_msc"] if names is not None else (row["time_msc"] for row in rows)  # type: ignore[index,union-attr]
        result: set[datetime] = set()
        for raw in values:
            value = raw.item() if hasattr(raw, "item") else raw
            if type(value) is not int:
                raise TickDataError("CopyTicksRange row is incomplete")
            result.add(datetime.fromtimestamp(value // 1000, UTC).replace(second=0, microsecond=0))
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise TickDataError("CopyTicksRange row is incomplete") from exc
    if not all(start <= item < end for item in result):
        raise TickDataError("CopyTicksRange returned a row outside coverage chunk")
    return result


def _utc_text(value: datetime | None) -> str:
    if value is None:
        raise TickDataError("real-tick coverage range is incomplete")
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def require_evaluation_window(
    manifest: EvaluationDatasetManifestV2 | EvaluationDatasetManifestV3,
    start_utc: str,
    end_utc: str,
) -> DatasetWindow:
    _canonical_utc(start_utc)
    _canonical_utc(end_utc)
    matches = tuple(
        window
        for window in manifest.windows
        if (window.start_utc, window.end_utc) == (start_utc, end_utc)
    )
    if len(matches) != 1:
        raise TickDataError("requested evaluation window is not pinned")
    return matches[0]


def _hash_streamed(path: Path, *, running_total_bytes: list[int]) -> tuple[str, int]:
    """Stream `path` into a sha256 digest in `_HASH_CHUNK_SIZE_BYTES`
    chunks, mirroring `rtb.campaign.manifest.hash_ea_source()`'s
    TOCTOU-safe running-counter discipline: the snapshot-wide caller
    already stat()'d every matched file and checked both size caps
    BEFORE any bytes were read (cheap, fails fast on the common case),
    but `stat()` and the read below are still two separate syscalls --
    a file could grow after its own `stat()` but before/during this
    read. `running_total_bytes` is a single-element list SHARED across
    every file in the same snapshot (a mutable accumulator, not a
    return value): every file's read must see the TRUE cumulative total
    read so far this snapshot, not merely its own bytes, so the
    per-snapshot cap is enforced against what was actually read, not
    merely what `stat()` reported before reading began."""
    digest = hashlib.sha256()
    total_read_this_file = 0
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(_HASH_CHUNK_SIZE_BYTES)
                if not chunk:
                    break
                total_read_this_file += len(chunk)
                running_total_bytes[0] += len(chunk)
                if total_read_this_file > _MAX_FILE_SIZE_BYTES:
                    raise TickDataTooLargeError(
                        f"cache file {path!r} grew past the {_MAX_FILE_SIZE_BYTES}-byte "
                        "per-file cap while being read (exceeded after stat()'s own "
                        "pre-read check); refusing to hash it"
                    )
                if running_total_bytes[0] > _MAX_SNAPSHOT_SIZE_BYTES:
                    raise TickDataTooLargeError(
                        f"the matched cache files grew past the "
                        f"{_MAX_SNAPSHOT_SIZE_BYTES}-byte per-snapshot cap while being "
                        f"read (exceeded after stat()'s own pre-read check, at file "
                        f"{path!r}); refusing to hash this snapshot"
                    )
                digest.update(chunk)
    except OSError as exc:
        raise TickDataUnavailableError(f"cache file {path!r} could not be read: {exc}") from exc
    return digest.hexdigest(), total_read_this_file


def _refuse_if_name_surrogate_or_symlink(path: Path, st: object, *, bases_dir: Path) -> None:
    """Shared refusal rule (FIX 2, Judgment Day round 1 on SDD change
    `tickdata-owned-walk-classification`), applied IDENTICALLY to
    `bases_dir` itself and to every entry encountered while walking it,
    from ONE already-obtained lstat-shaped result -- `os.lstat(bases_dir)`
    for the root, `entry.stat(follow_symlinks=False)` for a walk entry --
    so the two can never classify a link differently again. That drift
    is exactly the defect this closes: the root used to be checked with
    `Path.is_symlink()`/`Path.is_junction()` (helpers that swallow a
    failed lstat into `False` and detect only two reparse tags), one
    directory deeper the loop already used this module's own lstat and
    the full name-surrogate rule -- so the identical condition was
    refused one level down but not at the root itself.

    Refuses on a name-surrogate reparse tag (see
    `_REPARSE_TAG_NAME_SURROGATE_MASK`) or a POSIX symbolic link. Every
    other classification decision (require `S_ISDIR`; also accept
    `S_ISREG`; refuse anything else) is left to each caller, since the
    root and the loop allowlist different things.

    The message identifies `path` as "the walk root" rather than as
    "under `bases_dir`" when `path` IS `bases_dir` -- the root-refusal
    call site passes the same value for both, and the generic "under"
    phrasing would otherwise print that one path twice while never
    saying the one thing an operator needs to know to act on it: that
    the root itself, not some entry beneath it, was refused."""
    reparse_tag = getattr(st, "st_reparse_tag", 0)
    location = f"the walk root {path!r}" if path == bases_dir else f"{path!r} under {bases_dir!r}"
    if reparse_tag & _REPARSE_TAG_NAME_SURROGATE_MASK:
        raise TickDataUnavailableError(
            f"{location} carries a Windows reparse tag that "
            f"is a name surrogate ({reparse_tag}) -- refusing to walk or hash "
            "it: a name surrogate stands in for ANOTHER named path (a "
            "symbolic link or mount-point junction), so this module cannot "
            "know whether it hides cache files for the declared symbol, or it "
            "could point outside the terminal's own price-cache tree entirely"
        )
    if stat.S_ISLNK(st.st_mode):
        raise TickDataUnavailableError(
            f"{location} is a POSIX symbolic link -- "
            "refusing to walk or hash it: this module cannot know whether it "
            "hides cache files for the declared symbol, or it could point "
            "outside the terminal's own price-cache tree entirely"
        )


def snapshot_tick_dataset(terminal_dir: str | Path, symbol: str) -> TickDatasetSnapshot:
    """Snapshot every price-cache file `terminal_dir` (a caller-DECLARED
    terminal DATA directory -- never derived from an executable path,
    since the data directory and the install directory coincide only
    for `/portable` launches) holds for `symbol` under its `bases/`
    subtree.

    Every rule below REFUSES rather than returning a partial or empty
    snapshot -- a skipped file is a file missing from the fingerprint,
    which weakens the pin without saying so:

    - `symbol` not a non-empty `str` -> `TickDataError`.
    - `terminal_dir` not an existing directory -> `TickDataUnavailableError`.
    - `terminal_dir / "bases"` missing or not a directory ->
      `TickDataUnavailableError`.
    - Zero files match `symbol` -> `TickDataUnavailableError` -- THE
      load-bearing refusal: an EMPTY snapshot would be perfectly stable
      and would therefore compare equal to any other empty snapshot,
      including one taken against a terminal holding no data for this
      symbol at all -- a pin that verifies nothing while reporting
      success. It must be impossible to construct.
    - `bases_dir` ITSELF fails the SAME shared classification the walk
      entries get below (`_refuse_if_name_surrogate_or_symlink()`, FIX 2
      Judgment Day round 1) -> `TickDataUnavailableError` -- checked
      BEFORE the walk even starts, from ONE `os.lstat(bases_dir)` this
      module performs itself, never `Path.is_dir()` /
      `Path.is_symlink()` / `Path.is_junction()` (stdlib helpers that
      swallow a failed lstat into `False` and detect only two reparse
      tags). `terminal_dir` is deliberately NOT checked this way: the
      caller declared that path explicitly, so following their own
      declaration is not an undeclared redirect the way an unchecked
      `bases_dir` would be -- a `bases` that redirects elsewhere is a
      redirect the caller never named.
    - Every entry encountered while walking `bases/` is classified from
      ONE explicit `entry.stat(follow_symlinks=False)` this module
      performs itself (SDD change `tickdata-owned-walk-classification`),
      as a POSITIVE ALLOWLIST: only an ordinary directory (descended
      into) or an ordinary regular file (a selection candidate) is
      accepted. Every other outcome -> `TickDataUnavailableError`,
      checked BEFORE the parent-name filter and applying WHEREVER the
      entry sits under `bases/`, not only under a symbol-matching
      parent:
      - the lstat itself raising `OSError`;
      - a `st_reparse_tag` that is a NAME SURROGATE
        (`_REPARSE_TAG_NAME_SURROGATE_MASK`, Windows) -- covers
        mount-point junctions and symlinks alike as one family, rather
        than checking `Path.is_junction()` and `Path.is_symlink()` for
        two members of it one at a time. Every non-surrogate tag this
        module has examined (Windows Server Data Deduplication,
        WOF/system compression, a cloud placeholder) resolves to the
        same bytes at the same path and is admitted back rather than
        refused (Judgment Day round 1 fix: refusing ANY non-zero tag was
        a false-refusal regression) -- not a universal claim about every
        non-surrogate tag; see `_REPARSE_TAG_NAME_SURROGATE_MASK`'s
        docstring for the `IO_REPARSE_TAG_APPEXECLINK` edge, which fails
        CLOSED at the read rather than here;
      - `stat.S_ISLNK()` (a POSIX symbolic link);
      - anything that is neither `stat.S_ISDIR()` nor `stat.S_ISREG()`
        (a FIFO, a socket, a device node, or any kind nobody
        anticipated) -- this is what keeps a non-regular file from ever
        reaching the streamed hasher, where a read could otherwise
        block indefinitely instead of producing a typed refusal.
      A symlinked/junctioned directory cannot be descended into without
      following it, so this module cannot know whether it hides cache
      files for the declared symbol, and a symlinked file could point
      outside the terminal's own price-cache tree entirely. Residual,
      disclosed rather than silently left closed: a HARDLINK is
      indistinguishable from an ordinary file at this layer and is NOT
      detected -- see the module docstring's restatement of why that is
      a provenance caveat, not an under-coverage channel.
    - ANY directory that cannot be LISTED while walking `bases/` (a
      deny-ACL, an in-flight lock, or any other `OSError`) ->
      `TickDataUnavailableError`. The directory listing is drained
      (`list(os.scandir(...))`) INSIDE the error handler, so a failure
      raised when the directory is opened OR while its iterator
      subsequently advances is caught either way -- never silently
      omitted the way `Path.rglob()`'s internal `scandir()` error
      handling would allow.
    - A matched file exceeds the per-file cap, or the matched files
      together exceed the per-snapshot cap -> `TickDataTooLargeError`.

    Symbol comparison is case-INSENSITIVE (`str.casefold()`): a
    case-sensitive compare on a case-insensitive filesystem would
    under-match cache files that are genuinely this symbol's own --
    again the permissive direction, avoided deliberately.

    RESIDUAL, now CLOSED (SDD change `tickdata-owned-walk-classification`
    closes the sliver a prior Judgment Day round-2 re-judgment left
    disclosed here as open). This docstring used to state that the
    refusal list above closed every silent-omission channel this module
    could SEE without making silent omission structurally impossible,
    because `os.walk()`'s internal `entry.is_dir()` and
    `Path.is_symlink()`/`Path.is_junction()` each swallowed a failed
    classification (`OSError`) into a negative answer routed nowhere --
    so on a filesystem where `scandir()` returns entries WITHOUT inline
    type information (POSIX `DT_UNKNOWN`), a real subdirectory could be
    misclassified as a file, pass those lstat-based checks, and take its
    whole subtree out of the fingerprint while the snapshot still
    succeeded. That is no longer true: classification now comes from
    this module's own lstat exclusively -- `os.lstat(bases_dir)` for the
    walk root, `entry.stat(follow_symlinks=False)` for every entry the
    walk encounters. For both, no stdlib helper that swallows a failed
    classification is consulted, and a failed lstat is itself a refusal
    rather than a fallback to "not a link, therefore a file". (`terminal_dir` is the one stated
    carve-out: its own existence check, `terminal_dir.is_dir()` below,
    does swallow `OSError` into `False` -- but that routes to a
    refusal, the fail-closed direction, so it does not reopen the
    sliver this note describes.) A stale disclosure misinforms
    exactly as much as an overclaim, so this note is rewritten rather
    than left in place once the gap it described no longer exists.

    Residual that DOES remain, and is not closable without a materially
    larger change: `entry.stat(follow_symlinks=False)` above and the
    `open()` inside `_hash_streamed()` below are still two separate
    syscalls, so an entry can change kind between classification and
    read. Only PART of that race is bounded, not the whole of it: if the
    classified regular file simply VANISHES or becomes UNREADABLE between
    the two calls, `_hash_streamed()`'s own `OSError` handler turns that
    into a typed refusal, and the stat-before-read size-bound loop
    re-stats every matched file before any bytes are read. But a SWAP is
    NOT detected -- if the classified regular file is replaced by a
    symlink (or by a different file) in that same window, neither
    `path.stat()` in the stat-before-read loop (default
    `follow_symlinks=True`) nor `path.open("rb")` inside
    `_hash_streamed()` refuses it: both FOLLOW the link and hash whatever
    it now points to, with no error raised. Closing this fully would
    require holding a handle open across the entire walk (from the
    classifying lstat through the read), which this change deliberately
    does not do; there is also no portable `O_NOFOLLOW`-equivalent open
    on Windows to close it more cheaply."""
    if not isinstance(symbol, str) or not symbol:
        raise TickDataError(f"symbol must be a non-empty str, got {symbol!r}")

    terminal_dir = Path(terminal_dir)
    if not terminal_dir.is_dir():
        raise TickDataUnavailableError(
            f"terminal directory {terminal_dir!r} does not exist or is not a directory -- "
            "refusing to snapshot a tick dataset with no terminal tree to read"
        )

    bases_dir = terminal_dir / "bases"

    # `bases_dir` is the traversal ROOT -- it is never itself an entry
    # YIELDED by the walk below, so it needs its OWN classification, and
    # (FIX 2, Judgment Day round 1) that classification is now the SAME
    # owned rule the walk entries get below, via the SAME shared helper,
    # rather than `Path.is_dir()` / `Path.is_symlink()` / `Path.is_junction()`
    # -- stdlib helpers that swallow a failed classification into `False`
    # and (for the link check) detect only two reparse tags, one directory
    # deeper than where the walk's own lstat-based rule already applies.
    # A junction/symlink HERE would be followed silently by those
    # swallowing helpers: `mklink /J <terminal>\bases D:\elsewhere\bases`
    # would make the snapshot attest bytes living outside the declared
    # terminal directory while recording them under `bases/...` relative
    # paths -- a redirect the caller never declared. `terminal_dir` itself
    # is deliberately NOT checked this way: the caller declared THAT path
    # explicitly, so following their own declaration is not an undeclared
    # redirect -- only `bases/`, which the caller never names directly, is.
    try:
        bases_lstat = os.lstat(bases_dir)
    except OSError as exc:
        raise TickDataUnavailableError(
            f"{bases_dir!r} does not exist or could not be classified (lstat "
            f"failed: {exc!r}) -- terminal directory {terminal_dir!r} holds "
            "no readable price-cache tree to snapshot"
        ) from exc

    _refuse_if_name_surrogate_or_symlink(bases_dir, bases_lstat, bases_dir=bases_dir)

    if not stat.S_ISDIR(bases_lstat.st_mode):
        raise TickDataUnavailableError(
            f"{bases_dir!r} is not a directory -- terminal directory "
            f"{terminal_dir!r} holds no price-cache tree to snapshot"
        )

    symbol_casefold = symbol.casefold()
    matched: list[Path] = []

    # Explicit `os.scandir()` LIFO stack walk, OWNED by this module (SDD
    # change `tickdata-owned-walk-classification`, design.md section 2)
    # -- replaces the earlier `os.walk()`-based traversal entirely.
    #
    # Every entry is classified from exactly ONE explicit
    # `entry.stat(follow_symlinks=False)` -- an lstat, which describes
    # the entry ITSELF and never a symlink's target, so a single call
    # answers both "is this a link" and "is this a real directory/file".
    # Classification is a POSITIVE ALLOWLIST, not an enumerated
    # blocklist: only an ordinary directory (descended into) or an
    # ordinary regular file (a selection candidate) is accepted, and
    # EVERY other outcome -- a failed lstat, a Windows reparse tag that is
    # a NAME SURROGATE, a POSIX symbolic link, or any other entry kind
    # (FIFO, socket, device node, and any kind nobody anticipated) --
    # REFUSES. A non-surrogate reparse tag is admitted (see
    # `_REPARSE_TAG_NAME_SURROGATE_MASK`).
    # This closes F1: the prior code refused symlinks and junctions and
    # accepted everything else, which is exactly what a FIFO slips past
    # -- neither a symlink, nor a junction, nor a directory -- so it was
    # handed to the streamed hasher below, where a read could block
    # indefinitely instead of producing a typed refusal. Flipping to
    # "accept `S_ISDIR` or `S_ISREG`, refuse the rest" makes an unknown
    # entry kind fail closed BY CONSTRUCTION -- the same
    # positive-allowlist philosophy `config_gen._ALLOWED_TESTER_INI_KEYS`
    # and `registry.models.TerminalConfig`'s `extra="forbid"` already
    # apply elsewhere in this codebase.
    #
    # This also closes F2 (the `DT_UNKNOWN` sliver, see
    # `snapshot_tick_dataset()`'s own docstring): the prior code asked
    # `os.walk()`'s internal `entry.is_dir()` (which swallows `OSError`
    # into `False`, routed nowhere) and `Path.is_symlink()`/
    # `Path.is_junction()` (which do the same). None of those helpers are
    # consulted anymore -- every entry's kind comes from this module's
    # own lstat, and a failed lstat is refused rather than silently
    # treated as "not a directory, not a link, therefore a file".
    #
    # An explicit STACK, never recursion: depth under `bases/` is
    # broker-controlled, so a recursive walk would trade a typed refusal
    # for an uncatchable `RecursionError` on a sufficiently deep tree.
    #
    # A refusal applies WHEREVER the entry sits under `bases/`, not only
    # inside a directory naming the declared symbol -- the same reason
    # the symlink rule this replaces already refused anywhere: this
    # module cannot know what an entry it could not classify (or that
    # falls outside the allowlist) was hiding, so refusing only under a
    # symbol-matching parent would leave an unclassifiable entry
    # elsewhere silently unexamined. On a real MT5 `bases/` tree there is
    # nothing but directories and regular files, so this costs nothing in
    # practice and is loud and recoverable when it does fire.
    #
    # No cycle guard is needed for a LINKED cycle: every link is refused
    # before it can be pushed onto the stack, and a hardlinked directory
    # is not constructible on the filesystems in play. A POSIX bind mount
    # is a DIFFERENT case, not covered by that reasoning: it is a
    # linkless, tag-less directory cycle that `S_ISDIR` classifies as an
    # ordinary directory and pushes just like any other -- the link
    # refusal above never sees it. Termination there comes from the
    # lengthening path eventually failing `os.scandir()` with
    # `ENAMETOOLONG`, itself a typed refusal (caught by the `except
    # OSError` below) -- not a new gap, since the prior `os.walk()`-based
    # code hit the exact same wall for the exact same reason.
    stack: list[Path] = [bases_dir]
    while stack:
        current_dir = stack.pop()
        # `os.scandir()` can raise `OSError` both when the directory is
        # first OPENED and while its iterator subsequently ADVANCES
        # (`next()`) -- `list(...)` is materialized INSIDE this `try` so
        # a failure at either point is caught. This is precisely the
        # coverage `os.walk()`'s own `onerror` callback used to provide
        # (a directory that cannot be LISTED -- a deny-ACL, an in-flight
        # lock, or any other `OSError` -- refuses rather than being
        # silently omitted, the way `Path.rglob()`'s internal
        # `try: ... except OSError: pass` around each `scandir()` call
        # would allow) and it must not be lost in this move to an
        # explicit walk.
        try:
            with os.scandir(current_dir) as raw_entries:
                entry_list = list(raw_entries)
        except OSError as exc:
            raise TickDataUnavailableError(
                f"directory {current_dir!r} under {bases_dir!r} could not be "
                f"listed while walking it: {exc!r} -- refusing to return a "
                "snapshot that may silently omit files under an unreadable "
                "subtree"
            ) from exc

        for entry in entry_list:
            entry_path = Path(entry.path)
            try:
                # `follow_symlinks=False` is an lstat: it describes the
                # entry ITSELF, never a symlink's target.
                entry_stat = entry.stat(follow_symlinks=False)
            except OSError as exc:
                raise TickDataUnavailableError(
                    f"{entry_path!r} under {bases_dir!r} could not be "
                    f"classified (lstat failed: {exc!r}) -- refusing rather "
                    "than silently treating an entry this module could not "
                    "classify as an ordinary file"
                ) from exc

            # Refuses on a name-surrogate reparse tag (mount-point
            # junction, `IO_REPARSE_TAG_SYMLINK` itself) or a POSIX
            # symbolic link -- the SAME shared rule `bases_dir` itself is
            # now classified with (FIX 2, Judgment Day round 1), so the
            # root and this loop can never drift apart on what counts as
            # a link again. A non-surrogate reparse tag (Windows Server
            # Data Deduplication, WOF/system compression, a cloud
            # placeholder) is NOT refused here: see
            # `_REPARSE_TAG_NAME_SURROGATE_MASK` for why that is the
            # correct line, not "any non-zero tag".
            _refuse_if_name_surrogate_or_symlink(entry_path, entry_stat, bases_dir=bases_dir)
            if stat.S_ISDIR(entry_stat.st_mode):
                stack.append(entry_path)
                continue
            if stat.S_ISREG(entry_stat.st_mode):
                if entry_path.parent.name.casefold() != symbol_casefold:
                    continue
                matched.append(entry_path)
                continue
            # Positive allowlist, not an enumerated blocklist: anything
            # that is neither a directory nor a regular file refuses --
            # a FIFO, a socket, a device node, or any other kind nobody
            # anticipated. This is F1 closed: such an entry is never
            # handed to `_hash_streamed()` below, where a read could
            # block indefinitely instead of producing a typed refusal.
            raise TickDataUnavailableError(
                f"{entry_path!r} under {bases_dir!r} is neither a directory "
                f"nor a regular file (st_mode={oct(entry_stat.st_mode)}) -- "
                "refusing to walk or hash it: a FIFO, socket, device node, or "
                "any other non-regular entry could block indefinitely if "
                "handed to the streamed hasher instead of being refused"
            )

    if not matched:
        raise TickDataUnavailableError(
            f"no cached price files found for symbol {symbol!r} under {bases_dir!r} -- "
            "refusing to return an empty snapshot: an empty snapshot would compare "
            "equal to any other empty snapshot (including one taken against a "
            "terminal holding no data for this symbol at all) and would therefore "
            "report a successful verification while attesting nothing"
        )

    # Stat-before-read (mirrors `hash_ea_source()`'s own discipline):
    # every matched file's SIZE is checked against both caps before any
    # bytes are read at all -- cheap, and fails fast on the common case
    # of a caller pointing this at an obviously-oversized tree.
    cumulative_stated_bytes = 0
    for path in matched:
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise TickDataUnavailableError(
                f"cache file {path!r} could not be stat()'d: {exc}"
            ) from exc
        if size > _MAX_FILE_SIZE_BYTES:
            raise TickDataTooLargeError(
                f"cache file {path!r} is {size} bytes, exceeding the "
                f"{_MAX_FILE_SIZE_BYTES}-byte per-file size bound; refusing to hash it"
            )
        cumulative_stated_bytes += size
        if cumulative_stated_bytes > _MAX_SNAPSHOT_SIZE_BYTES:
            raise TickDataTooLargeError(
                f"the matched cache files for symbol {symbol!r} under {bases_dir!r} "
                f"together are at least {cumulative_stated_bytes} bytes, exceeding the "
                f"{_MAX_SNAPSHOT_SIZE_BYTES}-byte per-snapshot size bound; refusing to "
                "hash this snapshot"
            )

    running_total_bytes = [0]
    entries: list[TickDatasetEntry] = []
    for path in matched:
        digest, total_read = _hash_streamed(path, running_total_bytes=running_total_bytes)
        entries.append(
            TickDatasetEntry(
                relative_path=path.relative_to(terminal_dir).as_posix(),
                size_bytes=total_read,
                sha256=digest,
            )
        )

    entries.sort(key=lambda entry: entry.relative_path)
    # `symbol_casefold`, NOT the caller's original-case `symbol`: the
    # matcher above is already case-insensitive, so an identity that is
    # NOT would let 'EURUSD' and 'eurusd' select byte-identical files
    # yet produce two DIFFERENT canonical documents -- and a repository
    # keyed on that string (`CampaignTickDatasetRepository`, SQLite's
    # default BINARY collation) would then persist two independent
    # write-once rows for what is genuinely one dataset. See
    # `TickDatasetSnapshot.symbol`'s own docstring for the full
    # reasoning.
    return TickDatasetSnapshot(
        snapshot_version=TICK_DATASET_SNAPSHOT_VERSION,
        symbol=symbol_casefold,
        entries=tuple(entries),
    )


def canonical_tick_dataset_json(snapshot: TickDatasetSnapshot) -> str:
    """The canonical, byte-stable JSON serialization of `snapshot` --
    `json.dumps(payload, sort_keys=True, separators=(",", ":"),
    allow_nan=False)`, mirroring
    `rtb.campaign.manifest.canonical_manifest_json()`'s exact recipe.
    Every value in this document is a `str` or an `int` -- there is no
    `float` anywhere, so `rtb.serialization.sanitize_non_finite()` has
    nothing to do here and is deliberately NOT called (calling it would
    imply a float path exists in this document, which it does not)."""
    payload = {
        "snapshot_version": snapshot.snapshot_version,
        "symbol": snapshot.symbol,
        "entries": [
            {
                "relative_path": entry.relative_path,
                "size_bytes": entry.size_bytes,
                "sha256": entry.sha256,
            }
            for entry in snapshot.entries
        ],
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)


def tick_dataset_sha256(canonical_json: str) -> str:
    """sha256 hex digest of `canonical_json`'s UTF-8 bytes, mirroring
    `rtb.campaign.manifest.package_sha256()`'s exact role: the stored
    `snapshot_json` column is exactly this canonical string, so
    re-encoding it and calling this function again always reproduces
    the SAME digest forever."""
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
