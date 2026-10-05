"""The admission logic of `scripts/candidate_isolation_check.py`, tested without a candidate.

WHY THE LOGIC IS TESTABLE ON ITS OWN
------------------------------------
The isolation check has two halves: an expensive half that extracts a committed tree and runs
real suites inside it, and a PURE half that decides whether one resolved path belongs to the
candidate at all. Only the pure half is pinned here, because it is the half whose failure would
be silent -- a predicate that says "inside" for this checkout's editable install would let every
expensive stage pass while measuring the wrong bytes. Each case below builds a probe report by
hand, so nothing spawns a child, extracts an archive or imports `rtb`.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load_checker():
    """The checker itself, loaded by path: `scripts/` is not an importable package."""
    spec = importlib.util.spec_from_file_location(
        "candidate_isolation_check", ROOT / "scripts" / "candidate_isolation_check.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CHECKER = _load_checker()


def _probe(
    candidate: Path,
    *,
    rtb: Path | None = None,
    asset_root: Path | None = None,
    inlined: bool = True,
) -> dict:
    """One admission report in the shape the probe prints, every path chosen by the caller."""
    resolved_asset_root = (
        asset_root if asset_root is not None else candidate / "frontend" / "report"
    )
    return {
        "executable": "python.exe",
        "cwd": str(candidate),
        "pythonpath": str(candidate / "backend" / "src"),
        "sys_path": [str(candidate / "backend" / "src")],
        "modules": {
            "rtb": str(
                rtb if rtb is not None else candidate / "backend" / "src" / "rtb" / "__init__.py"
            ),
            "rtb.backtest_snapshot_contract": str(
                candidate / "backend" / "src" / "rtb" / "backtest_snapshot_contract.py"
            ),
            "rtb.reporting.assets": str(
                candidate / "backend" / "src" / "rtb" / "reporting" / "assets.py"
            ),
        },
        "asset_search_paths": [str(resolved_asset_root), str(ROOT / "packaged-assets")],
        "assets": {
            "page": "backtest",
            "root": str(resolved_asset_root),
            "search_paths": [str(resolved_asset_root)],
            "css_bytes": 10,
            "js_bytes": 20,
            "js_sha256": "b" * 64,
            "files": {
                "shared/snapshot-renderer.js": {
                    "path": str(resolved_asset_root / "shared" / "snapshot-renderer.js"),
                    "sha256": "a" * 64,
                    "inlined": inlined,
                }
            },
        },
    }


class TestThePathInsideCandidatePredicate:
    def test_a_candidate_path_and_a_sibling_prefix_are_told_apart(self, tmp_path: Path) -> None:
        candidate = tmp_path / "candidate-01"
        inside = candidate / "backend" / "src" / "rtb" / "__init__.py"
        sibling = tmp_path / "candidate-011"
        assert CHECKER.resolved_inside(inside, candidate) is True
        assert CHECKER.resolved_inside(candidate, candidate) is True
        assert CHECKER.resolved_inside(sibling, candidate) is False
        assert CHECKER.resolved_inside(tmp_path / "candidate-01-extra", candidate) is False

    def test_an_escaping_relative_path_is_not_inside_the_candidate(self, tmp_path: Path) -> None:
        candidate = tmp_path / "candidate-01"
        candidate.mkdir()
        # `candidate/../outside.py` RESOLVES outside the tree even though its text starts with it.
        assert CHECKER.resolved_inside(candidate / ".." / "outside.py", candidate) is False

    def test_the_same_tree_written_with_another_separator_or_case_still_matches(
        self, tmp_path: Path
    ) -> None:
        candidate = tmp_path / "candidate-01"
        candidate.mkdir()
        variant = str(candidate).replace("\\", "/")
        assert CHECKER.resolved_inside(variant, candidate) is True
        assert CHECKER.resolved_inside(candidate, Path(variant)) is True


class TestTheAdmissionVerdict:
    def test_every_resolved_path_inside_the_candidate_is_accepted(self, tmp_path: Path) -> None:
        candidate = tmp_path / "candidate-01"
        confirmed = CHECKER.check_admission(_probe(candidate), candidate)
        assert str(candidate / "backend" / "src" / "rtb" / "__init__.py") in confirmed
        inlined = candidate / "frontend" / "report" / "shared" / "snapshot-renderer.js"
        assert str(inlined) in confirmed

    def test_a_module_resolved_outside_the_candidate_is_rejected_naming_both_paths(
        self, tmp_path: Path
    ) -> None:
        # The exact failure the earlier dispatch produced: `rtb` resolves to THIS checkout's
        # editable install while the candidate's own test file is what runs.
        candidate = tmp_path / "candidate-01"
        outside = ROOT / "backend" / "src" / "rtb" / "__init__.py"
        with pytest.raises(CHECKER.CandidateIsolationError) as refused:
            CHECKER.check_admission(_probe(candidate, rtb=outside), candidate)
        message = str(refused.value)
        assert str(outside) in message
        assert str(candidate) in message
        assert "OUTSIDE the candidate tree" in message

    def test_a_derived_asset_root_that_escapes_the_candidate_is_rejected(
        self, tmp_path: Path
    ) -> None:
        # `rtb.reporting.assets` derives the repository root from its own `__file__`, so this is
        # the page-asset half of the same escape: the CSS/JS a generated page inlines would come
        # from another checkout.
        candidate = tmp_path / "candidate-01"
        escaped = ROOT / "frontend" / "report"
        with pytest.raises(CHECKER.CandidateIsolationError) as refused:
            CHECKER.check_admission(_probe(candidate, asset_root=escaped), candidate)
        message = str(refused.value)
        assert str(escaped) in message
        assert str(candidate) in message

    def test_an_asset_root_whose_files_were_never_inlined_is_rejected(
        self, tmp_path: Path
    ) -> None:
        candidate = tmp_path / "candidate-01"
        with pytest.raises(CHECKER.CandidateIsolationError) as refused:
            CHECKER.check_admission(_probe(candidate, inlined=False), candidate)
        assert "cannot be traced to candidate bytes" in str(refused.value)
