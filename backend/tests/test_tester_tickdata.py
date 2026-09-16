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
import json
import os
import stat
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from rtb.tester import tickdata
from rtb.tester.attestation import (
    IndependentTickEvidenceReader,
    TickRecord,
    canonical_tick_stream,
)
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


def _tick(second: int, *, volume_real: float = 2.0) -> dict[str, object]:
    return {
        "time": second,
        "time_msc": second * 1000,
        "bid": 1.0,
        "ask": 1.1,
        "last": 1.05,
        "volume": 2,
        "volume_real": volume_real,
        "flags": 2,
    }


class TestEvaluationScopedManifestV2:
    def test_manifest_does_not_build_segment_evidence_that_schema_discards(self) -> None:
        argument_counts: list[int] = []

        def read(*args):
            argument_counts.append(len(args))
            return canonical_tick_stream((TickRecord(1, 1000, 1.0, 1.1, 1.05, 2, 2.0, 2),))

        manifest = tickdata.build_evaluation_dataset_manifest(
            IndependentTickEvidenceReader(read),
            terminal_id="research_01",
            terminal_build=6000,
            model=4,
            symbol="EURUSD",
            symbol_contract_sha256="a" * 64,
            period="M15",
            windows=(("2024-01-01T00:00:00Z", "2024-02-01T00:00:00Z"),),
        )

        assert len(manifest.windows) == 1
        assert argument_counts == [4]

    def test_manifest_is_sorted_complete_and_ignores_out_of_range_mutation(self) -> None:
        windows = (
            ("2024-02-01T00:00:00Z", "2024-03-01T00:00:00Z"),
            ("2024-01-01T00:00:00Z", "2024-02-01T00:00:00Z"),
        )
        out_of_range = {"volume_real": 1.0}

        def copy(_symbol, start, end, _flags):
            rows = [
                _tick(int(start.timestamp())),
                _tick(1_735_689_600, volume_real=out_of_range["volume_real"]),
            ]
            return [
                row for row in rows
                if int(start.timestamp()) <= row["time"] <= int(end.timestamp())
            ]

        first = tickdata.build_evaluation_dataset_manifest(
            copy,
            terminal_id="research_01",
            terminal_build=6000,
            model=4,
            symbol="EURUSD",
            symbol_contract_sha256="a" * 64,
            period="M15",
            windows=windows,
        )
        out_of_range["volume_real"] = 9.0
        second = tickdata.build_evaluation_dataset_manifest(
            copy,
            terminal_id="research_01",
            terminal_build=6000,
            model=4,
            symbol="EURUSD",
            symbol_contract_sha256="a" * 64,
            period="M15",
            windows=reversed(windows),
        )
        assert first == second
        assert [window.start_utc for window in first.windows] == sorted(
            start for start, _end in windows
        )

    def test_relevant_tick_drift_and_window_expansion_change_or_refuse(self) -> None:
        window = ("2024-01-01T00:00:00Z", "2024-02-01T00:00:00Z")
        volume = {"value": 2.0}

        def copy(*_args):
            return [_tick(1_704_067_200, volume_real=volume["value"])]

        manifest = tickdata.build_evaluation_dataset_manifest(
            copy,
            terminal_id="research_01",
            terminal_build=6000,
            model=4,
            symbol="EURUSD",
            symbol_contract_sha256="a" * 64,
            period="M15",
            windows=(window,),
        )
        volume["value"] = 3.0
        drifted = tickdata.build_evaluation_dataset_manifest(
            copy,
            terminal_id="research_01",
            terminal_build=6000,
            model=4,
            symbol="EURUSD",
            symbol_contract_sha256="a" * 64,
            period="M15",
            windows=(window,),
        )
        assert tickdata.canonical_evaluation_manifest_json(manifest) != (
            tickdata.canonical_evaluation_manifest_json(drifted)
        )
        with pytest.raises(TickDataError, match="not pinned"):
            tickdata.require_evaluation_window(
                manifest,
                "2024-02-01T00:00:00Z",
                "2024-03-01T00:00:00Z",
            )

    def test_legacy_or_incomplete_manifest_cannot_authorize_decisive_run(self) -> None:
        legacy = json.dumps({"entries": [], "snapshot_version": 1, "symbol": "eurusd"})
        with pytest.raises(TickDataError, match="manifest v2"):
            tickdata.parse_evaluation_dataset_manifest(legacy, decisive=True)
        malformed = json.dumps({"manifest_version": 2, "windows": []})
        with pytest.raises(TickDataError, match="manifest"):
            tickdata.parse_evaluation_dataset_manifest(malformed, decisive=True)


class TestEvaluationScopedManifestV3:
    def _manifest(self) -> object:
        return tickdata.EvaluationDatasetManifestV3(
            3, "research_01", 6000, 4, "eurusd", "a" * 64, "M15",
            (tickdata.DatasetWindow("2024-01-01T00:00:00Z", "2024-01-01T00:03:00Z", 3, "b" * 64),),
            tickdata.RealTickCoverage(1, (tickdata.CoverageWindow(
                "2024-01-01T00:00:00Z", "2024-01-01T00:03:00Z", 3, 2,
                (tickdata.MinuteRange("2024-01-01T00:01:00Z", "2024-01-01T00:02:00Z"),),
                (tickdata.CoverageChunk(
                    "2024-01-01T00:00:00Z", "2024-01-01T00:03:00Z", 3, 2, 2, "c" * 64,
                ),),
            ),)),
        )

    def test_v3_round_trips_and_v2_has_an_explicit_insufficiency_marker(self) -> None:
        manifest = self._manifest()
        canonical = tickdata.canonical_evaluation_manifest_json(manifest)
        assert tickdata.parse_evaluation_dataset_manifest(canonical, decisive=True) == manifest
        assert tickdata.require_real_tick_coverage(manifest).windows[0].covered_minutes == 2
        legacy = tickdata.EvaluationDatasetManifestV2(
            2, "research_01", 6000, 4, "eurusd", "a" * 64, "M15", manifest.windows
        )
        parsed = tickdata.parse_evaluation_dataset_manifest(
            tickdata.canonical_evaluation_manifest_json(legacy), decisive=True
        )
        assert parsed == legacy
        with pytest.raises(TickDataError, match="lacks real-tick coverage"):
            tickdata.require_real_tick_coverage(parsed)

    @pytest.mark.parametrize("replacement", ["NaN", '3,"tradable_minutes":3'])
    def test_v3_rejects_non_finite_and_duplicate_keys(self, replacement: str) -> None:
        canonical = tickdata.canonical_evaluation_manifest_json(self._manifest())
        malformed = canonical.replace(
            '"tradable_minutes":3', f'"tradable_minutes":{replacement}', 1
        )
        with pytest.raises(TickDataError, match="coverage|manifest"):
            tickdata.parse_evaluation_dataset_manifest(malformed)

    def test_v3_rejects_coverage_window_that_does_not_match_dataset_binding(self) -> None:
        canonical = tickdata.canonical_evaluation_manifest_json(self._manifest())
        with pytest.raises(TickDataError, match="coverage"):
            tickdata.parse_evaluation_dataset_manifest(
                canonical.replace("2024-01-01T00:03:00Z", "2024-01-01T00:04:00Z", 1)
            )


class TestRealTickCoverageEngine:
    @staticmethod
    def _minute(value: str) -> datetime:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)

    def test_streams_gaps_closures_dst_boundary_and_chunks(self) -> None:
        window = ("2024-03-09T23:59:00Z", "2024-03-11T00:01:00Z")
        tradable = tuple(self._minute(value) for value in (
            "2024-03-09T23:59:00Z", "2024-03-10T00:00:00Z",
            "2024-03-10T00:02:00Z", "2024-03-11T00:00:00Z",
        ))

        def copy(_symbol, start, end, _flags):
            return [_tick(int(value.timestamp())) for value in tradable if value in {
                self._minute("2024-03-09T23:59:00Z"), self._minute("2024-03-10T00:02:00Z"),
            } and start <= value <= end]

        progress = []
        coverage = tickdata.build_real_tick_coverage(
            copy,
            symbol="EURUSD",
            windows=((*window, tradable),),
            chunk_days=1,
            progress=lambda *item: progress.append(item),
        )

        assert coverage.windows[0].tradable_minutes == 4
        assert coverage.windows[0].covered_minutes == 2
        assert coverage.windows[0].missing_ranges == (
            tickdata.MinuteRange("2024-03-10T00:00:00Z", "2024-03-10T00:01:00Z"),
            tickdata.MinuteRange("2024-03-11T00:00:00Z", "2024-03-11T00:01:00Z"),
        )
        assert len(coverage.windows[0].chunks) == 2
        assert progress == [
            (chunk.start_utc, chunk.end_utc, index, chunk.tick_count)
            for index, chunk in enumerate(coverage.windows[0].chunks)
        ]

    def test_mql_carry_forward_crosses_coverage_chunks(self) -> None:
        boundary = self._minute("2024-01-02T00:00:00Z")
        first = {
            **_tick(int((boundary.timestamp() * 1000 - 1) // 1000)),
            "time_msc": int(boundary.timestamp() * 1000) - 1,
            "bid": 1.25,
        }
        second = {
            **_tick(int(boundary.timestamp())),
            "bid": 0.0,
            "ask": 1.3,
            "flags": 4,
        }

        def copy(_symbol, provider_start, provider_end, _flags):
            return [
                row for row in (first, second)
                if provider_start.timestamp() * 1000
                <= row["time_msc"]
                <= provider_end.timestamp() * 1000
            ]

        coverage = tickdata.build_real_tick_coverage(
            copy,
            symbol="EURUSD",
            windows=(("2024-01-01T00:00:00Z", "2024-01-03T00:00:00Z", ()),),
            chunk_days=1,
        )

        expected_second = TickRecord(**{**second, "bid": 1.25})
        chunks = coverage.windows[0].chunks
        assert len(chunks) == 2
        assert chunks[1].tick_sha256 == canonical_tick_stream((expected_second,)).digest

    def test_two_symbols_are_deterministic_without_a_whole_window_tick_union(self) -> None:
        window = ("2024-01-01T00:00:00Z", "2024-01-03T00:00:00Z")
        minutes = tuple(self._minute(value) for value in (
            "2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z",
        ))

        def copy(symbol, start, end, _flags):
            offset = 0 if symbol == "EURUSD" else 60
            return [
                _tick(int(value.timestamp()) + offset)
                for value in minutes if start <= value <= end
            ]

        first = tickdata.build_real_tick_coverage(
            copy, symbol="EURUSD", windows=((*window, minutes),), chunk_days=1
        )
        second = tickdata.build_real_tick_coverage(
            copy, symbol="GBPUSD", windows=((*window, minutes),), chunk_days=1
        )

        assert first == tickdata.build_real_tick_coverage(
            copy, symbol="EURUSD", windows=((*window, minutes),), chunk_days=1
        )
        assert first.windows[0].chunks[0].tick_sha256 != second.windows[0].chunks[0].tick_sha256


class TestObservedTickMinutes:
    def test_structured_numpy_rows_use_bounded_vectorized_unique_calls(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        numpy = pytest.importorskip("numpy")
        block_size = 500_000
        rows = numpy.zeros(block_size * 2 + 1, dtype=[("time_msc", "<i8")])
        rows["time_msc"] = 1_704_067_200_000
        unique_sizes: list[int] = []
        original_unique = numpy.unique

        def record_unique(values):
            unique_sizes.append(len(values))
            return original_unique(values)

        monkeypatch.setattr(numpy, "unique", record_unique)

        result = tickdata._observed_tick_minutes(
            rows,
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 1, 0, 1, tzinfo=UTC),
        )

        assert result == {datetime(2024, 1, 1, tzinfo=UTC)}
        assert unique_sizes == [block_size, block_size, 1]

    def test_structured_numpy_rows_preserve_minute_and_range_semantics(self) -> None:
        numpy = pytest.importorskip("numpy")
        rows = numpy.array(
            [(1_704_067_200_001,), (1_704_067_259_999,), (1_704_067_260_000,)],
            dtype=[("time_msc", "<i8")],
        )

        assert tickdata._observed_tick_minutes(
            rows,
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 1, 0, 2, tzinfo=UTC),
        ) == {
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 1, 0, 1, tzinfo=UTC),
        }
        with pytest.raises(TickDataError, match="outside coverage chunk"):
            tickdata._observed_tick_minutes(
                rows,
                datetime(2024, 1, 1, tzinfo=UTC),
                datetime(2024, 1, 1, 0, 1, tzinfo=UTC),
            )

    def test_structured_numpy_rows_with_noninteger_time_msc_fail_closed(self) -> None:
        numpy = pytest.importorskip("numpy")
        rows = numpy.array([(1.0,)], dtype=[("time_msc", "<f8")])

        with pytest.raises(TickDataError, match="row is incomplete"):
            tickdata._observed_tick_minutes(
                rows,
                datetime(2024, 1, 1, tzinfo=UTC),
                datetime(2024, 1, 1, 0, 1, tzinfo=UTC),
            )

    def test_generic_rows_keep_existing_behavior(self) -> None:
        rows = [{"time_msc": 1_704_067_200_001}, {"time_msc": 1_704_067_259_999}]

        assert tickdata._observed_tick_minutes(
            rows,
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 1, 0, 1, tzinfo=UTC),
        ) == {datetime(2024, 1, 1, tzinfo=UTC)}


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

    def test_bases_dir_with_name_surrogate_reparse_tag_raises_unavailable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """FIX 2 regression vector (Judgment Day round 1): the walk ROOT
        must be classified by the SAME name-surrogate-or-symlink rule the
        walk entries get, one shared helper both call, not by
        `Path.is_symlink()`/`Path.is_junction()` (which swallow a failed
        lstat into `False` and detect only two reparse tags). A
        `bases_dir` carrying an ARBITRARY name-surrogate tag -- neither
        `IO_REPARSE_TAG_SYMLINK` nor `IO_REPARSE_TAG_MOUNT_POINT`, the two
        those stdlib helpers name individually -- must refuse just the
        same: pre-fix, this reparse tag was invisible to the root check
        (which only asked those two helpers), even though the identical
        tag on an entry one directory deeper was already refused."""
        terminal_dir = _make_terminal_dir(tmp_path, _STANDARD_TREE)
        bases_dir = terminal_dir / "bases"
        real_lstat = os.lstat

        _ARBITRARY_NAME_SURROGATE_REPARSE_TAG = 0xA0000027  # IO_REPARSE_TAG_WCI_LINK
        fake_bases_lstat = SimpleNamespace(
            st_mode=stat.S_IFDIR, st_reparse_tag=_ARBITRARY_NAME_SURROGATE_REPARSE_TAG
        )

        def _fake_lstat(path, *args, **kwargs):
            if Path(path) == bases_dir:
                return fake_bases_lstat
            return real_lstat(path, *args, **kwargs)

        monkeypatch.setattr(tickdata.os, "lstat", _fake_lstat)

        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

    def test_bases_dir_lstat_oserror_raises_unavailable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """FIX 2's other half: a `bases_dir` whose lstat genuinely fails
        (a deny-ACL, an in-flight rename) must refuse. Pre-fix,
        `Path.is_dir()` swallows a failed lstat into `False`, which
        happened to route to the same "missing or not a directory"
        refusal by coincidence, not by design; this pins the failure mode
        explicitly through the now-shared classification path rather than
        relying on that coincidence."""
        terminal_dir = _make_terminal_dir(tmp_path, _STANDARD_TREE)
        bases_dir = terminal_dir / "bases"
        real_lstat = os.lstat

        def _fake_lstat(path, *args, **kwargs):
            if Path(path) == bases_dir:
                raise OSError(5, "Access is denied")
            return real_lstat(path, *args, **kwargs)

        monkeypatch.setattr(tickdata.os, "lstat", _fake_lstat)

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
    symbol still matched, a `Path.rglob()`-based walk (used before FIX A)
    would SUCCEED while silently omitting an entire cache subtree, the
    exact "silently under-covers" class this module's docstring says is
    impossible.

    RE-POINTED, not retired, by SDD change
    `tickdata-owned-walk-classification`. FIX A originally landed on an
    `os.walk(..., onerror=...)` traversal; this module now owns an
    explicit `os.scandir()` stack instead (see that change's own tests,
    `TestPositiveAllowlistClassification`), and `os.walk` is no longer
    called anywhere in `tickdata.py`. The CONTRACT this test guards --
    a directory that cannot be LISTED must refuse the whole snapshot,
    never be silently omitted -- is UNCHANGED; only the mechanism that
    can produce the failure moved, from `os.walk`'s `onerror` callback to
    this module's own
    `try: with os.scandir(...) as ...: ... except OSError: raise`
    wrapped around the call that OPENS each directory. A test coupled to
    the old mechanism rather than the contract stops proving anything
    once that mechanism is deleted, so it is re-pointed at the new one
    here rather than deleted -- the property still needs a guard.

    This test pins the OPEN-time failure specifically: `os.scandir(path)`
    itself raising, exactly as a genuine deny-ACL directory would when
    merely opened. It is DISTINCT from
    `TestPositiveAllowlistClassification.
    test_directory_listing_failing_partway_refuses`, which pins the
    separate MID-ITERATION failure path (the directory opens fine, but a
    later `next()` on its iterator raises). Both failure points are
    drained inside the SAME `try` in `tickdata.py`, and each needs its
    own guard -- neither test supersedes the other.

    Making a directory genuinely unreadable is awkward on Windows (the
    platform this codebase targets) -- fighting real ACLs would be
    environment-dependent and flaky. Instead this monkeypatches
    `os.scandir` itself deterministically, via the shared
    `_make_intercepting_scandir()` harness already built for
    `TestPositiveAllowlistClassification`: calling `os.scandir()` on ONE
    specific subdirectory raises a REAL `PermissionError` (exactly as a
    genuine deny-ACL directory would when merely opened), while every
    OTHER directory -- including one holding a real, readable, matching
    cache file -- scans for real. An implementation that swallowed this
    error (the pre-FIX-A `Path.rglob()`-based walk) would SUCCEED with
    the "unreadable" subtree silently omitted rather than hitting the
    unrelated zero-match refusal, which is what makes this test
    discriminating rather than incidental."""

    def test_permission_error_during_scandir_open_refuses_not_silently_omits(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {
                # A real, readable, matching file under a server OTHER
                # than the one made "unreadable" below -- present so an
                # implementation that silently omitted the unreadable
                # subtree would SUCCEED (with that subtree missing from
                # the fingerprint) rather than hit the unrelated
                # zero-match refusal.
                "bases/Broker-Server/ticks/EURUSD/readable.tkc": b"readable-content",
            },
        )
        bases_dir = terminal_dir / "bases"
        unreadable_dir = bases_dir / "Broker-Server" / "history"
        # Must exist as a real directory so the real scandir() call on
        # its PARENT (`Broker-Server`) yields it as an entry to descend
        # into in the first place -- only the scandir() call ON this
        # directory itself is faked.
        unreadable_dir.mkdir(parents=True)

        monkeypatch.setattr(
            tickdata.os,
            "scandir",
            _make_intercepting_scandir(
                {unreadable_dir: PermissionError(13, "Permission denied", str(unreadable_dir))}
            ),
        )

        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")


class _FakeDirEntry:
    """Minimal stand-in for `os.DirEntry`, carrying only what the owned
    `os.scandir()` walk (SDD change `tickdata-owned-walk-classification`)
    reads: `.path`, `.name`, and `.stat(follow_symlinks=...)`. Used to
    fake entry kinds that cannot be constructed portably on a real
    filesystem -- Windows, the only platform this codebase targets, has
    no `os.mkfifo()` at all, and there is no portable way to force a
    genuine lstat failure or a non-zero reparse tag on demand. A
    `pytest.skip()` for any of these would leave the corresponding guard
    entirely untested on the only platform that matters.

    Deliberately exposes ONLY the surface the production walk actually
    reads -- `.path` and `.stat(follow_symlinks=...)` -- and nothing
    else (FIX 5, Judgment Day round 1): an earlier revision also
    implemented `is_dir()` / `is_file()` / `is_symlink()`, but no test in
    this module ever called them (the module under test does not use
    those `os.DirEntry` methods, and the external control-proof runs
    that execute the pre-fix `os.walk()`-based code do so against a real
    filesystem tree, never against this fake), so they were dead code
    that ACCEPTED a `follow_symlinks` argument and then ignored it --
    diverging from the real `os.DirEntry` contract in a way nothing here
    would have caught. A fake that models less is safer than one that
    models wrong; they were removed rather than fixed to honour the flag,
    since nothing needs them. The path named by `.path` is expected to
    exist as a REAL file or directory on disk (created by the test) so
    that a pre-fix run's real `Path.stat()` / `open()` calls -- which
    never consult this fake object at all -- succeed against real bytes;
    only the ONE lstat this fake answers is substituted, isolating
    exactly the classification decision under test."""

    def __init__(
        self,
        path: str,
        name: str,
        *,
        st_mode: int,
        st_reparse_tag: int = 0,
        stat_error: OSError | None = None,
    ) -> None:
        self.path = path
        self.name = name
        self._st_mode = st_mode
        self._st_reparse_tag = st_reparse_tag
        self._stat_error = stat_error

    def stat(self, *, follow_symlinks: bool = True) -> SimpleNamespace:
        """Consulted by the POST-FIX classification loop, which performs
        its OWN explicit lstat and does NOT swallow a failure the way
        the legacy predicates below do -- a raised `stat_error` here
        propagates to the caller unchanged."""
        if self._stat_error is not None:
            raise self._stat_error
        return SimpleNamespace(st_mode=self._st_mode, st_reparse_tag=self._st_reparse_tag)


class _FakeScandirCM:
    """Fakes the context manager `os.scandir()` returns: `__enter__`
    yields an iterator over a fixed, caller-supplied entry list."""

    def __init__(self, entries: list[_FakeDirEntry]) -> None:
        self._entries = list(entries)

    def __enter__(self):
        return iter(self._entries)

    def __exit__(self, *exc_info: object) -> bool:
        return False


class _PartwayFailingScandirCM:
    """Fakes `os.scandir()`'s return value as a context manager whose
    iterator yields exactly one entry successfully and then raises
    `OSError` on the SECOND `next()` -- a directory listing that opens
    fine but fails part-way through being READ, as opposed to failing
    when merely opened (task 3.5, design.md section 2: `list(...)` must
    be materialized INSIDE the same `try` that catches a failure at
    `scandir()`'s own open time, so a failure here is caught too)."""

    def __init__(self, first_entry: _FakeDirEntry) -> None:
        self._first_entry = first_entry
        self._yielded_first = False

    def __enter__(self) -> _PartwayFailingScandirCM:
        return self

    def __exit__(self, *exc_info: object) -> bool:
        return False

    def __iter__(self) -> _PartwayFailingScandirCM:
        return self

    def __next__(self) -> _FakeDirEntry:
        if not self._yielded_first:
            self._yielded_first = True
            return self._first_entry
        raise OSError(5, "Access is denied mid-listing")


def _make_intercepting_scandir(overrides: dict[Path, object]):
    """Returns a fake replacement for `os.scandir` that, for each path in
    `overrides`, either RAISES (if the override value is an `OSError`
    instance -- simulating `os.scandir()` itself failing to OPEN a
    directory, e.g. a deny-ACL directory) or RETURNS the override value
    as-is (a fake context manager, for every other override value --
    simulating a directory that opens fine but whose entries or
    iteration this test wants to control). Every path NOT in `overrides`
    delegates to the REAL `os.scandir` (captured BEFORE the monkeypatch
    is applied), so only the directory/directories under test are faked
    and the rest of the walk proceeds against the real filesystem.
    Patching `tickdata.os.scandir` (the `os` module's own attribute,
    since `tickdata.os is os`) affects both this module's owned walk AND
    CPython's `os.walk()` internals (which look up `scandir` in the same
    module namespace at call time) -- which is exactly what makes the
    control-proof runs against the pre-fix `os.walk()`-based code
    meaningful rather than inert."""
    real_scandir = os.scandir

    def _fake_scandir(path):
        key = Path(path)
        if key in overrides:
            override = overrides[key]
            if isinstance(override, OSError):
                raise override
            return override
        return real_scandir(path)

    return _fake_scandir


class TestPositiveAllowlistClassification:
    """New tests for SDD change `tickdata-owned-walk-classification`:
    the owned `os.scandir()` stack walk classifies every entry from ONE
    explicit lstat as a positive allowlist (design.md section 1)."""

    def test_fifo_entry_refuses_and_is_never_opened(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """F1 regression vector. A FIFO is neither a symlink, a
        junction, nor a directory, so the prior blocklist-style check
        accepted it and handed it to the streamed hasher, where a read
        could block indefinitely. Faked rather than built with a real
        FIFO: Windows -- the only platform this codebase targets -- has
        no `os.mkfifo()` at all, and skipping this test would leave the
        guard entirely untested on the only platform that matters."""
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {"bases/Broker-Server/ticks/EURUSD/a_fifo": b"stand-in bytes for a FIFO"},
        )
        bases_dir = terminal_dir / "bases"
        symbol_dir = bases_dir / "Broker-Server" / "ticks" / "EURUSD"
        fifo_path = symbol_dir / "a_fifo"

        fifo_entry = _FakeDirEntry(str(fifo_path), "a_fifo", st_mode=stat.S_IFIFO | 0o600)
        monkeypatch.setattr(
            tickdata.os,
            "scandir",
            _make_intercepting_scandir({symbol_dir: _FakeScandirCM([fifo_entry])}),
        )

        hash_calls: list[Path] = []
        original_hash_streamed = tickdata._hash_streamed

        def _spying_hash_streamed(path: Path, **kwargs: object):
            hash_calls.append(path)
            return original_hash_streamed(path, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(tickdata, "_hash_streamed", _spying_hash_streamed)

        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

        assert hash_calls == []

    def test_lstat_oserror_refuses_with_real_match_elsewhere(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """F2 regression vector. Pre-fix, `os.walk()`'s internal
        `entry.is_dir()` swallowed a failed lstat into `False` ("not a
        directory"), and `Path.is_symlink()`/`Path.is_junction()`
        likewise swallowed it into `False` ("not a link") -- so an entry
        whose lstat genuinely fails was silently treated as an ordinary,
        hashable file. A real matching file is present under a DIFFERENT
        server so the snapshot would otherwise SUCCEED (with the
        unclassifiable entry silently treated as a file) rather than hit
        the unrelated zero-match refusal."""
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {
                "bases/Other-Server/ticks/EURUSD/real.tkc": b"real-content-elsewhere",
                "bases/Broker-Server/ticks/EURUSD/unclassifiable.tkc": b"stand-in-bytes",
            },
        )
        bases_dir = terminal_dir / "bases"
        symbol_dir = bases_dir / "Broker-Server" / "ticks" / "EURUSD"
        broken_path = symbol_dir / "unclassifiable.tkc"

        broken_entry = _FakeDirEntry(
            str(broken_path),
            "unclassifiable.tkc",
            st_mode=stat.S_IFREG | 0o600,
            stat_error=OSError(5, "Access is denied"),
        )
        monkeypatch.setattr(
            tickdata.os,
            "scandir",
            _make_intercepting_scandir({symbol_dir: _FakeScandirCM([broken_entry])}),
        )

        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

    def test_directory_reported_without_type_info_is_descended_and_matched(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The POSITIVE half of F2 (task 3.3): closing the `DT_UNKNOWN`
        sliver must not turn a real directory into a refusal. The fake
        `DirEntry` reveals its kind ONLY through this module's own
        `entry.stat(follow_symlinks=False)` -- exactly as a real entry
        without inline type information would -- and must still be
        descended into, with its cache file appearing in the
        fingerprint."""
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {"bases/Broker-Server/history/Broker-Server/EURUSD/2020.hcc": b"real-history-content"},
        )
        bases_dir = terminal_dir / "bases"
        real_symbol_dir = bases_dir / "Broker-Server" / "history" / "Broker-Server" / "EURUSD"
        parent_of_symbol_dir = real_symbol_dir.parent

        dir_entry_without_type_hint = _FakeDirEntry(
            str(real_symbol_dir), "EURUSD", st_mode=stat.S_IFDIR | 0o700
        )
        monkeypatch.setattr(
            tickdata.os,
            "scandir",
            _make_intercepting_scandir(
                {parent_of_symbol_dir: _FakeScandirCM([dir_entry_without_type_hint])}
            ),
        )

        snapshot = tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

        assert len(snapshot.entries) == 1
        assert snapshot.entries[0].relative_path == (
            "bases/Broker-Server/history/Broker-Server/EURUSD/2020.hcc"
        )

    def test_unknown_tag_carrying_the_name_surrogate_bit_still_refuses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Pins the fail-closed-for-unknown-surrogates property design.md
        § 1.1 leans on to justify checking a BIT rather than an
        enumerated tag list: an UNKNOWN reparse tag -- one that names no
        real, documented Windows reparse tag at all -- still refuses as
        long as it carries `_REPARSE_TAG_NAME_SURROGATE_MASK`
        (`0x20000000`, Microsoft's `IsReparseTagNameSurrogate` bit).
        `0xA0000FFF` below is deliberately fabricated (no such tag is
        defined by Windows) and deliberately carries the bit (its top
        nibble is `0xA`, same as `IO_REPARSE_TAG_SYMLINK`/
        `IO_REPARSE_TAG_MOUNT_POINT`) -- this is what makes checking the
        bit, not a list of tags this codebase happened to name, the
        correct design: a genuinely novel Windows reparse tag nobody has
        written a case for yet still refuses.

        PROVENANCE: this test previously asserted the OPPOSITE rule --
        that ANY non-zero `st_reparse_tag` refuses, using
        `0x9000001A` (the real `IO_REPARSE_TAG_CLOUD`) as its example.
        Judgment Day round 1 confirmed that premise as a false-refusal
        REGRESSION (see `_REPARSE_TAG_NAME_SURROGATE_MASK`'s own
        docstring): `0x9000001A` does NOT carry the name-surrogate bit
        (`0x9000001A & 0x20000000 == 0`) -- a cloud placeholder is a
        storage FILTER, not a redirect -- so it is now CORRECTLY
        ACCEPTED, not refused (see
        `test_non_name_surrogate_reparse_tag_is_accepted_and_hashed`
        elsewhere in this class, which pins that acceptance with the
        real Windows Server Data Deduplication tag `0x80000013`). Do not
        restore the old assertion against `0x9000001A` -- that would
        reintroduce the very regression this change fixes."""
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {"bases/Broker-Server/ticks/EURUSD/unknown_surrogate.tkc": b"placeholder-bytes"},
        )
        bases_dir = terminal_dir / "bases"
        symbol_dir = bases_dir / "Broker-Server" / "ticks" / "EURUSD"
        placeholder_path = symbol_dir / "unknown_surrogate.tkc"

        _UNKNOWN_TAG_CARRYING_THE_NAME_SURROGATE_BIT = 0xA0000FFF
        weird_entry = _FakeDirEntry(
            str(placeholder_path),
            "unknown_surrogate.tkc",
            st_mode=stat.S_IFREG | 0o600,
            st_reparse_tag=_UNKNOWN_TAG_CARRYING_THE_NAME_SURROGATE_BIT,
        )
        monkeypatch.setattr(
            tickdata.os,
            "scandir",
            _make_intercepting_scandir({symbol_dir: _FakeScandirCM([weird_entry])}),
        )

        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

    def test_non_name_surrogate_reparse_tag_is_accepted_and_hashed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """FIX 1 regression vector (Judgment Day round 1 on SDD change
        `tickdata-owned-walk-classification`): refusing on ANY non-zero
        `st_reparse_tag` was a false-refusal REGRESSION -- the
        pre-change code hashed these files fine. `IO_REPARSE_TAG_DEDUP`
        (0x80000013, Windows Server Data Deduplication -- a shipping
        volume feature on Windows Server 2022, the platform this project
        runs on) does NOT carry the name-surrogate bit
        (`_REPARSE_TAG_NAME_SURROGATE_MASK`): it is a storage FILTER, not
        a redirect, and the bytes it exposes live at the same path the
        walk already sees. It must be ACCEPTED and hashed into the
        fingerprint, exactly like an ordinary regular file carrying no
        reparse tag at all -- this is the accept case that pins the
        regression, not merely the refuse case."""
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {"bases/Broker-Server/ticks/EURUSD/dedup.tkc": b"dedup-filtered-content"},
        )
        bases_dir = terminal_dir / "bases"
        symbol_dir = bases_dir / "Broker-Server" / "ticks" / "EURUSD"
        dedup_path = symbol_dir / "dedup.tkc"

        _IO_REPARSE_TAG_DEDUP = 0x80000013
        dedup_entry = _FakeDirEntry(
            str(dedup_path),
            "dedup.tkc",
            st_mode=stat.S_IFREG | 0o600,
            st_reparse_tag=_IO_REPARSE_TAG_DEDUP,
        )
        monkeypatch.setattr(
            tickdata.os,
            "scandir",
            _make_intercepting_scandir({symbol_dir: _FakeScandirCM([dedup_entry])}),
        )

        snapshot = tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

        assert len(snapshot.entries) == 1
        assert snapshot.entries[0].relative_path == (
            "bases/Broker-Server/ticks/EURUSD/dedup.tkc"
        )
        assert snapshot.entries[0].sha256 == hashlib.sha256(
            b"dedup-filtered-content"
        ).hexdigest()

    def test_name_surrogate_reparse_tag_still_refuses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The other half of FIX 1: a tag that DOES carry the
        name-surrogate bit (`_REPARSE_TAG_NAME_SURROGATE_MASK`) -- here
        `IO_REPARSE_TAG_MOUNT_POINT`, deliberately a DIFFERENT tag than
        the ones exercised by the real-symlink tests above, to pin the
        BIT check rather than an enumerated pair -- still refuses. Not
        every non-zero tag is exempt; only the ones that cannot
        redirect."""
        terminal_dir = _make_terminal_dir(
            tmp_path,
            {"bases/Broker-Server/ticks/EURUSD/mount_point.tkc": b"junction-stand-in-bytes"},
        )
        bases_dir = terminal_dir / "bases"
        symbol_dir = bases_dir / "Broker-Server" / "ticks" / "EURUSD"
        mount_point_path = symbol_dir / "mount_point.tkc"

        _IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003
        mount_point_entry = _FakeDirEntry(
            str(mount_point_path),
            "mount_point.tkc",
            st_mode=stat.S_IFREG | 0o600,
            st_reparse_tag=_IO_REPARSE_TAG_MOUNT_POINT,
        )
        monkeypatch.setattr(
            tickdata.os,
            "scandir",
            _make_intercepting_scandir({symbol_dir: _FakeScandirCM([mount_point_entry])}),
        )

        with pytest.raises(TickDataUnavailableError):
            tickdata.snapshot_tick_dataset(terminal_dir, "EURUSD")

    def test_directory_listing_failing_partway_refuses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The drain-inside-the-try contract (task 3.5, design.md
        section 2): a directory listing that opens successfully but
        raises `OSError` while its iterator is being ADVANCED (not when
        it is merely opened) must still refuse, rather than proceeding
        with the entries read so far."""
        terminal_dir = _make_terminal_dir(
            tmp_path, {"bases/Broker-Server/ticks/EURUSD/real.tkc": b"real-content"}
        )
        bases_dir = terminal_dir / "bases"
        server_dir_path = bases_dir / "Broker-Server"

        first_entry = _FakeDirEntry(
            str(server_dir_path), "Broker-Server", st_mode=stat.S_IFDIR | 0o700
        )
        monkeypatch.setattr(
            tickdata.os,
            "scandir",
            _make_intercepting_scandir(
                {bases_dir: _PartwayFailingScandirCM(first_entry)}
            ),
        )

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
