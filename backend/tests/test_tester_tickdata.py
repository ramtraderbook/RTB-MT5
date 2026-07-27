"""Tests for `rtb.tester.tickdata` (SDD change
`campaign-tick-data-pinning`) -- the per-campaign tick-dataset snapshot
primitive: `snapshot_tick_dataset()`, `canonical_tick_dataset_json()`,
`tick_dataset_sha256()`.

Real temp terminal trees with real files throughout -- no mocked
filesystem. Covers determinism, digest sensitivity, ordering
independence from creation order, both real MT5 cache layouts picked up
by the single parent-directory-name rule, case-insensitive symbol
matching, sibling-symbol exclusion, every fail-closed rule in design.md
section 2.4 (the zero-match refusal named explicitly as the
load-bearing one), and the independent verification vector (task 4.2):
a hand-checkable SHA-256 literal computed OUTSIDE this test, reproduced
by BOTH the module's own streamed chunked hasher and a plain one-shot
`hashlib.sha256(...).hexdigest()`.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from rtb.tester import tickdata
from rtb.tester.errors import TickDataError, TickDataTooLargeError, TickDataUnavailableError


def _write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def _make_terminal_dir(tmp_path: Path, files: dict[str, bytes]) -> Path:
    terminal_dir = tmp_path / "terminal"
    for relative, content in files.items():
        _write(terminal_dir / relative, content)
    return terminal_dir


_STANDARD_TREE = {
    "bases/Broker-Server/ticks/EURUSD/2020.01.tkc": b"real-tick-cache-content-eurusd",
    "bases/Broker-Server/history/Broker-Server/EURUSD/2020.hcc": b"m1-history-cache-eurusd",
    "bases/Broker-Server/ticks/GBPUSD/2020.01.tkc": b"real-tick-cache-content-gbpusd-sibling",
}


class TestDeterminism:
    def test_same_tree_hashes_identically_twice(self, tmp_path: Path) -> None:
        terminal_dir = _make_terminal_dir(tmp_path, _STANDARD_TREE)

        first = tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")
        second = tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

        first_json = tickdata.canonical_tick_dataset_json(first)
        second_json = tickdata.canonical_tick_dataset_json(second)
        assert first_json == second_json
        assert tickdata.tick_dataset_sha256(first_json) == tickdata.tick_dataset_sha256(
            second_json
        )

    def test_one_byte_content_change_same_size_changes_digest(self, tmp_path: Path) -> None:
        terminal_dir = _make_terminal_dir(tmp_path, _STANDARD_TREE)
        before = tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")
        before_sha = tickdata.tick_dataset_sha256(tickdata.canonical_tick_dataset_json(before))

        tick_file = terminal_dir / "bases/Broker-Server/ticks/EURUSD/2020.01.tkc"
        original = bytearray(tick_file.read_bytes())
        original[0] ^= 0xFF  # flip a byte -- size is unchanged
        tick_file.write_bytes(bytes(original))

        after = tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")
        after_sha = tickdata.tick_dataset_sha256(tickdata.canonical_tick_dataset_json(after))

        assert after_sha != before_sha
        # Size is unaffected by a same-size content edit -- only the digest moved.
        before_sizes = sorted(entry.size_bytes for entry in before.entries)
        after_sizes = sorted(entry.size_bytes for entry in after.entries)
        assert before_sizes == after_sizes

    def test_entry_order_independent_of_filesystem_walk_order(self, tmp_path: Path) -> None:
        # Deliberately create files in the OPPOSITE order their relative
        # paths would sort in, across several server/cache subdirectories.
        terminal_dir = tmp_path / "terminal"
        _write(
            terminal_dir / "bases/ZServer/ticks/EURUSD/z_last.tkc",
            b"z-content",
        )
        _write(
            terminal_dir / "bases/AServer/ticks/EURUSD/a_first.tkc",
            b"a-content",
        )
        _write(
            terminal_dir / "bases/MServer/history/MServer/EURUSD/m_middle.hcc",
            b"m-content",
        )

        snapshot = tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

        relative_paths = [entry.relative_path for entry in snapshot.entries]
        assert relative_paths == sorted(relative_paths)
        assert len(relative_paths) == 3


class TestCacheLayouts:
    """Both real MT5 cache layouts are picked up by the ONE
    parent-directory-name rule -- no layout-specific path template."""

    def test_ticks_cache_layout_is_picked_up(self, tmp_path: Path) -> None:
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {"bases/Broker-Server/ticks/EURUSD/2020.01.tkc": b"real-tick-content"},
        )
        snapshot = tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")
        assert len(snapshot.entries) == 1
        assert snapshot.entries[0].relative_path == "bases/Broker-Server/ticks/EURUSD/2020.01.tkc"

    def test_history_cache_layout_is_picked_up(self, tmp_path: Path) -> None:
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {"bases/Broker-Server/history/Broker-Server/EURUSD/2020.hcc": b"m1-history-content"},
        )
        snapshot = tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")
        assert len(snapshot.entries) == 1
        assert snapshot.entries[0].relative_path == (
            "bases/Broker-Server/history/Broker-Server/EURUSD/2020.hcc"
        )

    def test_both_layouts_together_produce_two_entries(self, tmp_path: Path) -> None:
        terminal_dir = _make_terminal_dir(tmp_path, _STANDARD_TREE)
        snapshot = tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")
        # _STANDARD_TREE has 2 EURUSD files (ticks + history) and 1 GBPUSD
        # sibling that must NOT be included.
        assert len(snapshot.entries) == 2
        assert all("EURUSD" in entry.relative_path for entry in snapshot.entries)


class TestSymbolMatching:
    def test_case_insensitive_symbol_match(self, tmp_path: Path) -> None:
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {"bases/Broker-Server/ticks/EURUSD/2020.01.tkc": b"real-tick-content"},
        )
        snapshot = tickdata.snapshot_tick_dataset(terminal_dir, "eurusd")
        assert len(snapshot.entries) == 1

    def test_sibling_symbol_is_excluded(self, tmp_path: Path) -> None:
        terminal_dir = _make_terminal_dir(tmp_path, _STANDARD_TREE)
        snapshot = tickdata.snapshot_tick_dataset(terminal_dir, "GBPUSD")
        assert len(snapshot.entries) == 1
        assert "GBPUSD" in snapshot.entries[0].relative_path

    def test_original_case_and_casefolded_symbol_produce_identical_canonical_json(
        self, tmp_path: Path
    ) -> None:
        """The matcher is already case-insensitive; the IDENTITY
        (`TickDatasetSnapshot.symbol`) must be too, or `'EURUSD'` and
        `'eurusd'` -- which select byte-identical files -- would
        serialize to two DIFFERENT canonical documents and defeat
        `CampaignTickDatasetRepository`'s write-once guarantee (BINARY
        collation keying on the caller's original-case string)."""
        terminal_dir = _make_terminal_dir(tmp_path, _STANDARD_TREE)

        upper = tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")
        lower = tickdata.snapshot_tick_dataset(terminal_dir, "eurusd")

        upper_json = tickdata.canonical_tick_dataset_json(upper)
        lower_json = tickdata.canonical_tick_dataset_json(lower)
        assert upper_json == lower_json
        assert tickdata.tick_dataset_sha256(upper_json) == tickdata.tick_dataset_sha256(
            lower_json
        )


class TestFailClosedRules:
    """Every rule in design.md section 2.4 refuses rather than skipping
    or returning a partial/empty snapshot."""

    def test_missing_terminal_dir_raises_unavailable(self, tmp_path: Path) -> None:
        missing = tmp_path / "does_not_exist"
        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(missing, "EURUSD")

    def test_terminal_dir_that_is_a_file_raises_unavailable(self, tmp_path: Path) -> None:
        not_a_dir = tmp_path / "a_file.txt"
        not_a_dir.write_text("not a directory")
        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(not_a_dir, "EURUSD")

    def test_missing_bases_dir_raises_unavailable(self, tmp_path: Path) -> None:
        terminal_dir = tmp_path / "terminal"
        terminal_dir.mkdir()
        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

    def test_bases_dir_that_is_a_file_raises_unavailable(self, tmp_path: Path) -> None:
        terminal_dir = tmp_path / "terminal"
        terminal_dir.mkdir()
        (terminal_dir / "bases").write_text("not a directory")
        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

    def test_zero_match_raises_unavailable_the_load_bearing_refusal(
        self, tmp_path: Path
    ) -> None:
        """THE load-bearing refusal (design.md section 2.4): an empty
        snapshot would compare equal to any other empty snapshot
        (including one taken against a terminal with no data at all for
        this symbol) and would therefore report a successful
        verification while attesting nothing. It must be impossible to
        construct."""
        terminal_dir = _make_terminal_dir(tmp_path, _STANDARD_TREE)
        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(terminal_dir, "USDJPY")

    def test_symlinked_matched_file_raises_unavailable(self, tmp_path: Path) -> None:
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {"bases/Broker-Server/ticks/EURUSD/real.tkc": b"real-content"},
        )
        symlink_path = terminal_dir / "bases/Broker-Server/ticks/EURUSD/linked.tkc"
        target = tmp_path / "outside_target.tkc"
        target.write_bytes(b"outside-tree-content")
        try:
            os.symlink(target, symlink_path)
        except OSError as exc:  # pragma: no cover - environment-dependent
            pytest.skip(f"symlink creation not permitted in this environment: {exc}")

        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

    def test_symlinked_symbol_directory_raises_unavailable_even_with_other_real_match(
        self, tmp_path: Path
    ) -> None:
        """Regression vector for the "silently excluded symlinked
        directory" defect: a symlinked DIRECTORY named exactly as the
        declared symbol, PLUS a genuinely real matching file elsewhere,
        so the snapshot would otherwise SUCCEED (with the symlinked
        subtree silently omitted) rather than hit the unrelated
        zero-match refusal -- which would make a broken fix look
        correct for the wrong reason. `Path.is_dir()` FOLLOWS symlinks,
        so without the fix a symlink-to-directory named `EURUSD` is
        treated as an ordinary directory, skipped by the `is_dir()`
        check, and (with `recurse_symlinks=False`) never descended into
        -- its entire subtree silently excluded from the fingerprint."""
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {"bases/Broker-Server/history/Broker-Server/EURUSD/2020.hcc": b"real-history-content"},
        )
        real_target_dir = tmp_path / "outside_symbol_dir"
        real_target_dir.mkdir()
        (real_target_dir / "hidden.tkc").write_bytes(b"hidden-outside-tree-content")

        symlinked_symbol_dir = terminal_dir / "bases/Broker-Server/ticks/EURUSD"
        symlinked_symbol_dir.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(real_target_dir, symlinked_symbol_dir, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:  # pragma: no cover - environment-dependent
            pytest.skip(f"symlink creation not permitted in this environment: {exc}")

        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

    def test_symlinked_intermediate_directory_raises_unavailable(self, tmp_path: Path) -> None:
        """A symlinked INTERMEDIATE directory (e.g. `bases/<Server>`
        itself, not the symbol directory) that hides a symbol directory
        underneath it must also refuse -- the rule applies to ANY
        symlink encountered while walking `bases/`, not merely one whose
        own name equals the declared symbol. A genuinely real matching
        file is present under a DIFFERENT (non-symlinked) server so the
        snapshot would otherwise SUCCEED, with the symlinked subtree
        silently omitted, rather than hit the unrelated zero-match
        refusal -- the same regression-vector reasoning as the symlinked
        symbol-directory test above."""
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {
                "bases/Other-Server/history/Other-Server/EURUSD/2020.hcc": (
                    b"real-history-content"
                )
            },
        )

        real_server_dir = tmp_path / "outside_server_dir"
        (real_server_dir / "ticks/EURUSD").mkdir(parents=True)
        (real_server_dir / "ticks/EURUSD/hidden.tkc").write_bytes(b"hidden-outside-tree-content")

        symlinked_server_dir = terminal_dir / "bases/Broker-Server"
        try:
            os.symlink(real_server_dir, symlinked_server_dir, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:  # pragma: no cover - environment-dependent
            pytest.skip(f"symlink creation not permitted in this environment: {exc}")

        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

    def test_bases_dir_itself_symlinked_raises_unavailable(self, tmp_path: Path) -> None:
        """FIX B (Judgment Day round 2 re-judgment): the walk ROOT
        (`bases_dir`) is never itself an entry YIELDED by the walk, and
        `Path.is_dir()` (used to validate it) FOLLOWS a symlink/junction
        transparently -- so `mklink /J <terminal>\\bases D:\\elsewhere`
        would be followed silently pre-fix, letting the snapshot attest
        bytes living outside the declared terminal directory while
        recording them under `bases/...` relative paths. Real content
        sits behind the redirect so a pre-fix run would otherwise
        SUCCEED (attesting the wrong tree) rather than hit the unrelated
        missing-`bases/`-directory refusal."""
        real_target_dir = tmp_path / "real_bases_target"
        (real_target_dir / "Broker-Server" / "ticks" / "EURUSD").mkdir(parents=True)
        (real_target_dir / "Broker-Server" / "ticks" / "EURUSD" / "real.tkc").write_bytes(
            b"real-content-behind-the-bases-redirect"
        )

        terminal_dir = tmp_path / "terminal"
        terminal_dir.mkdir()
        symlinked_bases = terminal_dir / "bases"
        try:
            os.symlink(real_target_dir, symlinked_bases, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:  # pragma: no cover - environment-dependent
            pytest.skip(f"symlink creation not permitted in this environment: {exc}")

        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

    def test_oversized_file_raises_too_large_not_an_omission(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(tickdata, "_MAX_FILE_SIZE_BYTES", 4)
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {"bases/Broker-Server/ticks/EURUSD/big.tkc": b"this-file-is-too-large"},
        )
        with pytest.raises(TickDataTooLargeError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

    def test_oversized_snapshot_raises_too_large(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(tickdata, "_MAX_FILE_SIZE_BYTES", 100)
        monkeypatch.setattr(tickdata, "_MAX_SNAPSHOT_SIZE_BYTES", 10)
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {
                "bases/Broker-Server/ticks/EURUSD/a.tkc": b"12345",
                "bases/Broker-Server/ticks/EURUSD/b.tkc": b"67890",
                "bases/Broker-Server/ticks/EURUSD/c.tkc": b"abcde",
            },
        )
        with pytest.raises(TickDataTooLargeError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

    def test_empty_symbol_raises_tick_data_error(self, tmp_path: Path) -> None:
        terminal_dir = _make_terminal_dir(tmp_path, _STANDARD_TREE)
        with pytest.raises(TickDataError):
            tickdata.snapshot_tick_dataset(terminal_dir, "")

    def test_non_str_symbol_raises_tick_data_error(self, tmp_path: Path) -> None:
        terminal_dir = _make_terminal_dir(tmp_path, _STANDARD_TREE)
        with pytest.raises(TickDataError):
            tickdata.snapshot_tick_dataset(terminal_dir, None)  # type: ignore[arg-type]


class TestUnreadableSubtreeRefusesInsteadOfSilentlyOmitting:
    """FIX A (Judgment Day round 2 re-judgment): CPython's globber
    (`Lib/glob.py`, `select_recursive_step`) wraps its own internal
    `scandir()` call in `try: ... except OSError: pass`, so a directory
    that cannot be scanned (a deny-ACL, an in-flight lock, any other
    `PermissionError`) yields NOTHING from that subtree with no
    exception ever reaching this module -- if any OTHER file for the
    symbol still matched, a `Path.rglob()`-based walk (used before this
    fix) would SUCCEED while silently omitting an entire cache subtree,
    the exact "silently under-covers" class this module's docstring
    says is impossible.

    Making a directory genuinely unreadable is awkward on Windows (the
    platform this codebase targets) -- fighting real ACLs would be
    environment-dependent and flaky. Instead this monkeypatches
    `os.walk`'s own error path deterministically: `fake_walk` invokes
    the `onerror` callback the module passes it with a REAL
    `PermissionError` (exactly as CPython's real `os.walk` would for an
    unscannable directory), then still yields the readable part of the
    tree -- which contains a real matching file for the symbol, so the
    PRE-FIX code would have SUCCEEDED with the "unreadable" subtree
    silently omitted rather than hitting the unrelated zero-match
    refusal. This tests the module's OWN contract (an `OSError` during
    the walk must refuse), not a real filesystem permission."""

    def test_permission_error_during_walk_refuses_not_silently_omits(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {
                # A real, readable, matching file -- present so the
                # pre-fix (rglob-based) code would have SUCCEEDED with
                # the simulated "unreadable" subtree below silently
                # omitted, rather than hitting the unrelated zero-match
                # refusal.
                "bases/Broker-Server/ticks/EURUSD/readable.tkc": b"readable-content",
            },
        )
        bases_dir = terminal_dir / "bases"
        unreadable_dir = bases_dir / "Broker-Server" / "history"

        def fake_walk(top, topdown=True, onerror=None, followlinks=False):
            assert Path(top) == bases_dir
            # Simulate a subtree the real os.walk's own scandir() could
            # not list (e.g. a deny-ACL directory) by invoking the
            # caller-supplied onerror callback with a real
            # PermissionError, exactly as CPython's os.walk would.
            onerror(PermissionError(13, "Permission denied", str(unreadable_dir)))
            # The readable part of the tree is still yielded -- this is
            # what would let the pre-fix code SUCCEED while silently
            # omitting the unreadable subtree.
            yield (
                str(bases_dir / "Broker-Server" / "ticks" / "EURUSD"),
                [],
                ["readable.tkc"],
            )

        monkeypatch.setattr(tickdata.os, "walk", fake_walk)

        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")


class TestCanonicalSerialization:
    def test_canonical_json_has_no_insignificant_whitespace_and_sorted_keys(
        self, tmp_path: Path
    ) -> None:
        terminal_dir = _make_terminal_dir(tmp_path, _STANDARD_TREE)
        snapshot = tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")
        canonical = tickdata.canonical_tick_dataset_json(snapshot)

        assert ", " not in canonical
        assert ": " not in canonical
        # Top-level keys sorted alphabetically: entries < snapshot_version < symbol.
        assert canonical.index('"entries"') < canonical.index('"snapshot_version"')
        assert canonical.index('"snapshot_version"') < canonical.index('"symbol"')

    def test_tick_dataset_sha256_is_sha256_of_utf8_canonical_bytes(self, tmp_path: Path) -> None:
        terminal_dir = _make_terminal_dir(tmp_path, _STANDARD_TREE)
        snapshot = tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")
        canonical = tickdata.canonical_tick_dataset_json(snapshot)

        assert tickdata.tick_dataset_sha256(canonical) == hashlib.sha256(
            canonical.encode("utf-8")
        ).hexdigest()


class TestIndependentVerificationVector:
    """Task 4.2 (delivery gate): a hand-checkable SHA-256 literal
    computed OUTSIDE this test and outside the module under test --
    `hashlib.sha256(b'rtb-tick-dataset-verification-vector').hexdigest()`,
    run once from a plain interpreter shell, never from code this test
    exercises. Two INDEPENDENT paths must both reproduce it: a one-shot
    `hashlib.sha256(...).hexdigest()` call, and the module's own streamed
    chunked hasher (`tickdata._hash_streamed()`), fed the same bytes via
    a real temp file with a chunk size small enough to force multiple
    chunks."""

    _VECTOR_BYTES = b"rtb-tick-dataset-verification-vector"
    _EXPECTED_SHA256 = "5a55cd5c11a6737cc6e3be2f6fba7b3bc7ed190cc00205f8bb4b7dcc09a8ae2d"

    def test_one_shot_hashlib_reproduces_the_literal(self) -> None:
        assert hashlib.sha256(self._VECTOR_BYTES).hexdigest() == self._EXPECTED_SHA256

    def test_module_streamed_chunked_hasher_reproduces_the_literal(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Force a chunk size far smaller than the vector's own length
        # (37 bytes) so the streamed read loop genuinely executes
        # multiple chunks, not a single one -- proving the chunking
        # itself is correct, not merely a pass-through.
        monkeypatch.setattr(tickdata, "_HASH_CHUNK_SIZE_BYTES", 4)

        vector_path = tmp_path / "vector.bin"
        vector_path.write_bytes(self._VECTOR_BYTES)

        digest, total_read = tickdata._hash_streamed(vector_path, running_total_bytes=[0])

        assert total_read == len(self._VECTOR_BYTES)
        assert digest == self._EXPECTED_SHA256
