"""The admission logic of `scripts/candidate_isolation_check.py`, tested without a candidate.

WHY THE LOGIC IS TESTABLE ON ITS OWN
------------------------------------
The isolation check has two halves: an expensive half that extracts a committed tree and runs
real suites inside it, and a PURE half that decides whether the tree and the observed paths are
the candidate's at all. Only the pure half is pinned here, because it is the half whose failure
would be silent -- a predicate that says "inside" for this checkout's editable install would let
every expensive stage pass while measuring the wrong bytes, and a name-only tree comparison
would accept a reused tree whose files were edited in place.

Four groups, each fast (no child process, no archive, no import of `rtb`):

* the path-inside predicate,
* the CONTENT proof (real `git hash-object` over a two-file tree, and fabricated maps for the
  missing/extra/content-differ refusals),
* the generated-subdirectory exclusion, which must exclude by NAME and never when the ref
  tracks that name,
* the loaded-module sweep and the exit-code split, including the fact that the negative proof
  requires the SPECIFIC rejection rather than any failure at all.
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

# The blob OID git computes for the bytes `hello\n`, independent of this repository: the value
# the raw-bytes comparison must produce for a file whose bytes are exactly those.
HELLO_BLOB = "ce013625030ba8dba906f756967f9e9ca394464a"


def _probe(
    candidate: Path,
    *,
    rtb: Path | None = None,
    asset_root: Path | None = None,
    inlined: bool = True,
) -> dict:
    """One admission report in the shape the probe prints, every path chosen by the caller.

    `modules_all` is the probe's whole loaded-module snapshot, which is what the sweep reads: a
    report that carried only the three names would prove three modules and nothing about the
    rest of the graph.
    """
    resolved_asset_root = (
        asset_root if asset_root is not None else candidate / "frontend" / "report"
    )
    modules = {
        "rtb": str(
            rtb if rtb is not None else candidate / "backend" / "src" / "rtb" / "__init__.py"
        ),
        "rtb.backtest_snapshot_contract": str(
            candidate / "backend" / "src" / "rtb" / "backtest_snapshot_contract.py"
        ),
        "rtb.reporting.assets": str(
            candidate / "backend" / "src" / "rtb" / "reporting" / "assets.py"
        ),
    }
    return {
        "executable": "python.exe",
        "cwd": str(candidate),
        "pythonpath": str(candidate / "backend" / "src"),
        "sys_path": [str(candidate / "backend" / "src")],
        "modules": dict(modules),
        "modules_all": {
            **modules,
            "json": str(ROOT / "stdlib" / "json" / "__init__.py"),
            "pathlib": str(ROOT / "stdlib" / "pathlib.py"),
        },
        "modules_scanned": 6,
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
        with pytest.raises(CHECKER.ResolvedPathOutsideCandidate) as refused:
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
        with pytest.raises(CHECKER.ResolvedPathOutsideCandidate) as refused:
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


class TestTheLoadedModuleSweep:
    """The probe imports three names; the sweep is what makes the claim about the whole graph."""

    def test_a_straggler_module_outside_the_candidate_is_rejected_by_name(
        self, tmp_path: Path
    ) -> None:
        candidate = tmp_path / "candidate-01"
        asset_root = candidate / "frontend" / "report"
        straggler = ROOT / "backend" / "src" / "rtb" / "reporting" / "assets.py"
        probe = _probe(candidate, asset_root=asset_root)
        probe["modules_all"]["rtb.reporting.assets"] = str(straggler)
        probe["modules"]["rtb.reporting.assets"] = str(straggler)
        with pytest.raises(CHECKER.ResolvedPathOutsideCandidate) as refused:
            CHECKER.check_module_sweep(probe, candidate, asset_root)
        message = str(refused.value)
        assert "rtb.reporting.assets" in message
        assert str(straggler) in message
        assert str(candidate) in message

    def test_a_sweep_that_selects_nothing_is_not_a_sweep(self, tmp_path: Path) -> None:
        candidate = tmp_path / "candidate-01"
        asset_root = candidate / "frontend" / "report"
        probe = _probe(candidate, asset_root=asset_root)
        probe["modules"] = {}
        probe["modules_all"] = {"json": str(ROOT / "stdlib" / "json" / "__init__.py")}
        with pytest.raises(CHECKER.CandidateIsolationError) as refused:
            CHECKER.check_module_sweep(probe, candidate, asset_root)
        assert "inspecting nothing" in str(refused.value)
        assert not isinstance(refused.value, CHECKER.ResolvedPathOutsideCandidate)

    def test_the_predicate_selects_loadable_rtb_files_and_nothing_else(
        self, tmp_path: Path
    ) -> None:
        candidate = tmp_path / "candidate-01"
        asset_root = candidate / "frontend" / "report"
        assert CHECKER.is_candidate_relevant_module(
            candidate / "backend" / "src" / "rtb" / "sharpe.py", asset_root
        )
        # A file from ANOTHER checkout qualifies too: that is exactly what the sweep must catch.
        assert CHECKER.is_candidate_relevant_module(
            ROOT / "backend" / "src" / "rtb" / "sharpe.py", asset_root
        )
        assert CHECKER.is_candidate_relevant_module(
            asset_root / "shared" / "charts.js", asset_root
        )
        assert not CHECKER.is_candidate_relevant_module(
            ROOT / "frontend" / "src" / "main.tsx", asset_root
        )
        assert not CHECKER.is_candidate_relevant_module(
            ROOT / "backend" / "tests" / "test_candidate_isolation.py", asset_root
        )


class TestTheContentProof:
    """Names matching is not content matching: the comparison is by git blob OID."""

    def test_a_file_whose_bytes_differ_is_refused_even_though_every_name_matches(
        self, tmp_path: Path
    ) -> None:
        candidate = tmp_path / "candidate-01"
        candidate.mkdir()
        (candidate / "kept.txt").write_text("hello\n", encoding="utf-8", newline="\n")
        (candidate / "edited.txt").write_text("edited\n", encoding="utf-8", newline="\n")
        oids = CHECKER.hash_object_oids(candidate, ["edited.txt", "kept.txt"])
        # `kept.txt` holds `hello\n`, and the clean filter leaves those bytes alone, so the
        # comparison reproduces the OID git itself stores for that content. (Filters are applied,
        # not bypassed: `git archive` writes working-tree bytes here — measured, see the
        # checker's `hash_object_oids`.)
        assert oids["kept.txt"] == HELLO_BLOB
        expected = dict(oids)
        expected["edited.txt"] = "0" * 40
        with pytest.raises(CHECKER.Refused) as refused:
            CHECKER.compare_blob_maps(expected, oids)
        message = str(refused.value)
        assert "edited.txt" in message
        assert "content differs" in message
        assert "kept.txt" not in message

    def test_a_missing_or_an_extra_path_is_refused_with_its_name(self) -> None:
        expected = {"a.py": "1" * 40, "b.py": "2" * 40}
        with pytest.raises(CHECKER.Refused) as refused:
            CHECKER.compare_blob_maps(expected, {"a.py": "1" * 40, "c.py": "3" * 40})
        message = str(refused.value)
        assert "missing" in message and "b.py" in message
        assert "extra" in message and "c.py" in message

    def test_the_oid_map_is_read_from_git_ls_tree_output(self) -> None:
        text = (
            "100644 blob 3b811d41b90882301f23542da424bbe564f41c62\tbackend/a.py\n"
            "100755 blob aacb4c6948e77eea1e39cd2090b03b2788076ba1\tbackend/b.py\n"
        )
        assert CHECKER.parse_ls_tree(text) == {
            "backend/a.py": "3b811d41b90882301f23542da424bbe564f41c62",
            "backend/b.py": "aacb4c6948e77eea1e39cd2090b03b2788076ba1",
        }
        with pytest.raises(CHECKER.Refused):
            CHECKER.parse_ls_tree("100644 blob 3b811d41b90882301f23542da424bbe564f41c62\n")


class TestTheGeneratedSubdirectories:
    """`tmp/`, `proof/`, `logs/` and the manifest are this script's own output, by NAME."""

    def test_the_generated_names_are_excluded_one_by_one(self, tmp_path: Path) -> None:
        candidate = tmp_path / "candidate-01"
        for relative in (
            "backend/src/rtb/__init__.py",
            "backend/src/rtb/sharpe.py",
            "tmp/scratch.json",
            "proof/u4b-reopen-proof.json",
            "logs/candidate-isolation-run.log",
            CHECKER.MANIFEST_NAME,
        ):
            target = candidate / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("x\n", encoding="utf-8")
        expected = {
            "backend/src/rtb/__init__.py": "a" * 40,
            "backend/src/rtb/sharpe.py": "b" * 40,
        }
        assert CHECKER.tree_file_paths(candidate, expected) == [
            "backend/src/rtb/__init__.py",
            "backend/src/rtb/sharpe.py",
        ]

    def test_an_exclusion_is_refused_when_the_ref_itself_tracks_that_name(
        self, tmp_path: Path
    ) -> None:
        candidate = tmp_path / "candidate-01"
        (candidate / "tmp").mkdir(parents=True)
        (candidate / "tmp" / "scratch.json").write_text("x\n", encoding="utf-8")
        tracked = {"tmp/scratch.json": "c" * 40}
        with pytest.raises(CHECKER.Refused) as refused:
            CHECKER.tree_file_paths(candidate, tracked)
        message = str(refused.value)
        assert "tmp" in message
        assert "hide a real tracked-file edit" in message

    def test_a_nested_directory_of_the_same_name_is_not_excluded(self, tmp_path: Path) -> None:
        candidate = tmp_path / "candidate-01"
        nested = candidate / "frontend" / "tmp" / "kept.txt"
        nested.parent.mkdir(parents=True)
        nested.write_text("x\n", encoding="utf-8")
        expected = {"frontend/tmp/kept.txt": "d" * 40}
        assert CHECKER.tree_file_paths(candidate, expected) == ["frontend/tmp/kept.txt"]


class TestTheNegativeProofRequiresTheSpecificRejection:
    """`--negative-proof` must accept ONE condition: a resolved path outside the candidate."""

    def test_an_escape_is_exit_three_and_an_incomplete_check_is_not(self) -> None:
        escape = CHECKER.ResolvedPathOutsideCandidate("rtb resolved outside")
        incomplete = CHECKER.CandidateIsolationError("the probe printed no JSON report")
        assert issubclass(CHECKER.ResolvedPathOutsideCandidate, CHECKER.CandidateIsolationError)
        assert CHECKER.exit_code_for(escape) == 3
        assert CHECKER.exit_code_for(incomplete) == 4
        assert CHECKER.exit_code_for(CHECKER.Refused("destinations outside the repository")) == 2
        assert CHECKER.EXIT_ESCAPE == 3
        assert CHECKER.EXIT_INCOMPLETE == 4

    def test_a_probe_failure_is_incomplete_rather_than_an_escape(self, tmp_path: Path) -> None:
        candidate = tmp_path / "candidate-01"
        probe = _probe(candidate)
        probe["failure"] = "rtb: ModuleNotFoundError: no module named rtb"
        with pytest.raises(CHECKER.CandidateIsolationError) as refused:
            CHECKER.check_admission(probe, candidate)
        assert not isinstance(refused.value, CHECKER.ResolvedPathOutsideCandidate)
        assert CHECKER.exit_code_for(refused.value) == 4

    def test_an_unreadable_probe_is_incomplete_rather_than_an_escape(self, tmp_path: Path) -> None:
        candidate = tmp_path / "candidate-01"
        for broken in ({}, {"modules": {}}, {"modules": {"rtb": "x"}}):
            with pytest.raises(CHECKER.CandidateIsolationError) as refused:
                CHECKER.check_admission(broken, candidate)
            assert not isinstance(refused.value, CHECKER.ResolvedPathOutsideCandidate)
            assert CHECKER.exit_code_for(refused.value) == 4
