"""The conftest guard watches the real program library for added, removed or changed files.

`conftest._program_library_root_untouched` fails any test that changes the
real strategy library root. These checks pin the two things it relies on: the
path it watches is the one production writes to by default, and its snapshot
notices a file being added or removed, or a change of its size or modification
time (metadata only; a rewrite that keeps both is not detected). They run against a
temporary root only; nothing here touches the real library.
"""

from __future__ import annotations

import os

from rtb.mcp.session import DEFAULT_STRATEGY_LIBRARY_ROOT
from tests.conftest import PROGRAM_LIBRARY_ROOT, snapshot_library_root


def test_the_guard_watches_the_production_default_library_root() -> None:
    assert PROGRAM_LIBRARY_ROOT.resolve() == DEFAULT_STRATEGY_LIBRARY_ROOT.resolve()


def test_an_absent_root_snapshots_as_empty(tmp_path) -> None:
    assert snapshot_library_root(tmp_path / "missing") == {}


def test_the_snapshot_changes_when_a_file_is_added_rewritten_or_removed(tmp_path) -> None:
    root = tmp_path / "strategy-library"
    descriptor = root / "origins" / "a.json"
    descriptor.parent.mkdir(parents=True)
    descriptor.write_text("{}", encoding="utf-8")
    original = snapshot_library_root(root)
    assert original == {"origins/a.json": (2, descriptor.stat().st_mtime_ns)}

    added = root / "sources" / "blob"
    added.parent.mkdir()
    added.write_bytes(b"x")
    assert snapshot_library_root(root) != original
    added.unlink()
    assert snapshot_library_root(root) == original

    descriptor.write_text('{"k":1}', encoding="utf-8")
    assert snapshot_library_root(root) != original

    descriptor.unlink()
    assert snapshot_library_root(root) == {}


def test_a_same_size_rewrite_is_detected_by_its_modification_time(tmp_path) -> None:
    root = tmp_path / "strategy-library"
    descriptor = root / "a.json"
    root.mkdir()
    descriptor.write_text("{}", encoding="utf-8")
    original = snapshot_library_root(root)
    stamp = descriptor.stat().st_mtime_ns
    descriptor.write_text("[]", encoding="utf-8")
    os.utime(descriptor, ns=(stamp + 1_000_000_000, stamp + 1_000_000_000))
    assert snapshot_library_root(root) != original
