"""Ordinary pytest runs isolate the per-user evidence-signer path (T1c).

`backend/tests/conftest.py` points `LOCALAPPDATA` at a session root it owns in the
OS temp directory BEFORE collection, so module-level code, every test and every
subprocess that spreads `os.environ` resolve the program's local signer path
there, never in the user's profile. The root is removed and the caller's
environment restored when pytest ends.

The OUTER tests here drive a real pytest subprocess over the PROBE tests below
(selected by `RTB_ISOLATION_PROBE`) with `LOCALAPPDATA` set to a synthetic
"outer profile" directory that stands in for a real user profile; the probes
record what they observe. Nothing real is opened: the outer profile is a
temporary directory compared by path and by its unchanged contents.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

import rtb.storage.evidence as evidence

_PROBE = "RTB_ISOLATION_PROBE"
_THIS = Path(__file__).resolve()
_REPO = _THIS.parents[2]
_EXTERNAL_KEY = "RTB_PROFESSIONAL_EVIDENCE_KEY"

# Collection-time observation: module-level code runs while pytest COLLECTS.
_COLLECTED = (
    {"localappdata": os.environ.get("LOCALAPPDATA"),
     "authority_path": str(evidence._local_authority_path())}
    if os.environ.get(_PROBE) else None
)


def _record(**facts: object) -> None:
    out = Path(os.environ[_PROBE])
    data = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    data.update(facts)
    out.write_text(json.dumps(data), encoding="utf-8")


probe = pytest.mark.skipif(not os.environ.get(_PROBE), reason="only inside an isolation probe")


@pytest.fixture(autouse=True)
def _only_probes_inside_a_probe_child(request: pytest.FixtureRequest) -> None:
    """Inside a probe child only probes run, so an outer test can never recurse."""
    if os.environ.get(_PROBE) and not request.node.name.startswith("test_probe_"):
        pytest.skip("outer tests do not run inside an isolation probe child")


# --------------------------------------------------------------------------
# probes: run only inside the child pytest the outer tests launch
# --------------------------------------------------------------------------


@probe
def test_probe_paths() -> None:
    child = subprocess.run(
        [sys.executable, "-B", "-c",
         "import rtb.storage.evidence as e; print(e._local_authority_path())"],
        capture_output=True, text=True, env={**os.environ}, check=True)
    _record(collected=_COLLECTED, test_localappdata=os.environ.get("LOCALAPPDATA"),
            test_authority_path=str(evidence._local_authority_path()),
            subprocess_authority_path=child.stdout.strip())


@probe
def test_probe_optional_and_required_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(_EXTERNAL_KEY, raising=False)
    root = Path(os.environ["LOCALAPPDATA"])
    optional = evidence.load_professional_evidence_authority()
    after_optional = sorted(p.name for p in root.rglob("*")) if root.exists() else []
    # The existing fake crypto of test_evidence_authority_config: no DPAPI, no real key.
    monkeypatch.setattr(evidence, "_protect_local_authority", lambda key: key)
    monkeypatch.setattr(evidence, "_unprotect_local_authority", lambda key: key)
    required = evidence.load_professional_evidence_authority(required=True)
    created = sorted(str(p) for p in root.rglob("*") if p.is_file())
    _record(optional_is_none=optional is None, after_optional=after_optional,
            required_created=required is not None, created_files=created,
            expected_file=str(evidence._local_authority_path()))


@probe
def test_probe_monkeypatched_localappdata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    _record(monkeypatched_path=str(evidence._local_authority_path()),
            monkeypatched_root=str(tmp_path))


@probe
def test_probe_session_value_after_a_monkeypatch() -> None:
    _record(after_monkeypatch=os.environ.get("LOCALAPPDATA"))


@probe
def test_probe_nested_pytest_leaves_this_root() -> None:
    own = Path(os.environ["LOCALAPPDATA"])
    nested_out = Path(os.environ[_PROBE]).with_name("nested.json")
    env = {**os.environ, _PROBE: str(nested_out)}
    subprocess.run(_pytest_command("test_probe_paths"), cwd=_REPO, env=env,
                   capture_output=True, text=True, check=True)
    nested = json.loads(nested_out.read_text(encoding="utf-8"))
    _record(own_root_exists_after_nested=own.exists(),
            nested_localappdata=nested["collected"]["localappdata"])


@probe
def test_probe_fails_on_purpose() -> None:
    _record(failing_localappdata=os.environ.get("LOCALAPPDATA"))
    raise AssertionError("intentional failure: cleanup must still happen")


@probe
def test_probe_moves_the_tempfile_cache(tmp_path: Path) -> None:
    _record(drift_localappdata=os.environ.get("LOCALAPPDATA"))
    tempfile.tempdir = str(tmp_path)  # deliberately not restored


@probe
def test_probe_moves_the_temp_environment(tmp_path: Path) -> None:
    _record(drift_localappdata=os.environ.get("LOCALAPPDATA"))
    for name in ("TMP", "TEMP", "TMPDIR"):
        os.environ[name] = str(tmp_path)  # deliberately not restored
    tempfile.tempdir = None


# --------------------------------------------------------------------------
# outer tests: launch real pytest children and inspect what they recorded
# --------------------------------------------------------------------------


def _pytest_command(name: str) -> list[str]:
    return [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
            "-c", str(_REPO / "pyproject.toml"), "--rootdir", str(_REPO), str(_THIS),
            "-k", name]


def _outer_profile(tmp_path: Path) -> Path:
    """A stand-in for the user's real profile: opaque, compared, never used."""
    profile = tmp_path / "outer-profile"
    (profile / "RTB-MT5").mkdir(parents=True)
    (profile / "RTB-MT5" / "sentinel.txt").write_text("untouched", encoding="utf-8")
    return profile


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _run_child(tmp_path: Path, name: str, *, expect_ok: bool = True):
    profile = _outer_profile(tmp_path)
    before = _tree(profile)
    out = tmp_path / f"{name}.json"
    env = {**os.environ, "LOCALAPPDATA": str(profile), _PROBE: str(out)}
    result = subprocess.run(_pytest_command(name), cwd=_REPO, env=env,
                            capture_output=True, text=True)
    assert (result.returncode == 0) is expect_ok, result.stdout + result.stderr
    assert _tree(profile) == before  # the stand-in profile is never written
    return json.loads(out.read_text(encoding="utf-8")), profile


def _session_root(localappdata: str) -> Path:
    return Path(localappdata).parent


def _in_os_temp(path: str | Path) -> bool:
    return Path(os.path.realpath(path)).is_relative_to(os.path.realpath(tempfile.gettempdir()))


def test_collection_tests_and_subprocesses_see_the_session_root(tmp_path: Path) -> None:
    facts, profile = _run_child(tmp_path, "test_probe_paths")

    collected = facts["collected"]
    assert collected["localappdata"] != str(profile)
    assert _in_os_temp(collected["localappdata"])
    assert Path(collected["authority_path"]).is_relative_to(collected["localappdata"])
    assert facts["test_localappdata"] == collected["localappdata"]
    assert facts["test_authority_path"] == collected["authority_path"]
    assert facts["subprocess_authority_path"] == collected["authority_path"]
    assert not _session_root(collected["localappdata"]).exists()  # removed at the end


def test_an_optional_load_creates_nothing_and_a_required_one_only_in_the_root(
    tmp_path: Path,
) -> None:
    facts, _profile = _run_child(tmp_path, "test_probe_optional_and_required_loads")

    assert facts["optional_is_none"] is True and facts["after_optional"] == []
    assert facts["required_created"] is True
    assert facts["created_files"] == [facts["expected_file"]]
    assert _in_os_temp(facts["expected_file"])


def test_a_per_test_monkeypatch_still_wins_and_is_undone(tmp_path: Path) -> None:
    facts, profile = _run_child(tmp_path, "monkeypatched_localappdata or after_a_monkeypatch")

    assert Path(facts["monkeypatched_path"]).is_relative_to(facts["monkeypatched_root"])
    assert facts["after_monkeypatch"] != facts["monkeypatched_root"]
    assert facts["after_monkeypatch"] != str(profile) and _in_os_temp(facts["after_monkeypatch"])


def test_a_nested_pytest_never_removes_the_parent_root(tmp_path: Path) -> None:
    facts, _profile = _run_child(tmp_path, "test_probe_nested_pytest_leaves_this_root")

    assert facts["own_root_exists_after_nested"] is True
    assert _in_os_temp(facts["nested_localappdata"])


def test_a_failed_session_still_removes_its_root(tmp_path: Path) -> None:
    facts, profile = _run_child(tmp_path, "test_probe_fails_on_purpose", expect_ok=False)

    assert facts["failing_localappdata"] != str(profile)
    assert not _session_root(facts["failing_localappdata"]).exists()


@pytest.mark.parametrize("probe_name", ["test_probe_moves_the_tempfile_cache",
                                        "test_probe_moves_the_temp_environment"],
                         ids=["cache", "environment"])
def test_a_test_moving_the_temp_directory_cannot_strand_the_root(
    tmp_path: Path, probe_name: str
) -> None:
    """Independent-verifier regression (T1c B1): removal uses the root's creation parent."""
    facts, _profile = _run_child(tmp_path, probe_name)

    assert _in_os_temp(facts["drift_localappdata"])
    assert not _session_root(facts["drift_localappdata"]).exists()


def test_repeated_in_process_runs_restore_the_callers_environment(tmp_path: Path) -> None:
    profile = _outer_profile(tmp_path)
    out = tmp_path / "probe.json"
    script = (
        "import json, os, sys, pytest\n"
        f"command = {json.dumps(_pytest_command('test_probe_paths')[3:])}\n"
        "seen = [os.environ.get('LOCALAPPDATA')]\n"
        "for _ in range(2):\n"
        "    pytest.main(command)\n"
        "    seen.append(os.environ.get('LOCALAPPDATA'))\n"
        "print(json.dumps(seen))\n"
    )
    result = subprocess.run([sys.executable, "-B", "-c", script], cwd=_REPO, text=True,
                            capture_output=True,
                            env={**os.environ, "LOCALAPPDATA": str(profile), _PROBE: str(out)})
    assert result.returncode == 0, result.stdout + result.stderr
    seen = json.loads(result.stdout.strip().splitlines()[-1])
    assert seen == [str(profile)] * 3


# --------------------------------------------------------------------------
# the owned-root removal refuses anything it did not create
# --------------------------------------------------------------------------


def test_removal_refuses_an_unowned_or_redirected_root(tmp_path: Path) -> None:
    from tests.conftest import _create_owned_session_root, _remove_owned_session_root

    unowned = tmp_path / "not-created-by-the-session"
    (unowned / "localappdata").mkdir(parents=True)
    assert _remove_owned_session_root(unowned, token="whatever") is False
    assert unowned.exists()

    root, token = _create_owned_session_root()
    assert _in_os_temp(root)
    assert _remove_owned_session_root(root, token="a different token") is False
    assert root.exists()
    if sys.platform == "win32":
        import _winapi

        alias = tmp_path / "junction-to-root"
        _winapi.CreateJunction(str(root), str(alias))
        assert _remove_owned_session_root(alias, token=token) is False
        assert root.exists()
    assert _remove_owned_session_root(root, token=token) is True
    assert not root.exists()


@pytest.mark.parametrize("change", ["cache", "environment"])
def test_session_cleanup_keeps_the_roots_creation_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """Independent-verifier regression (T1c B1), driven through the real hooks."""
    from types import SimpleNamespace

    from tests import conftest as isolation

    config = SimpleNamespace(stash={})
    previous = os.environ.get("LOCALAPPDATA")
    isolation.pytest_configure(config)
    root = Path(os.environ["LOCALAPPDATA"]).parent
    elsewhere = tmp_path / "another-temp"
    elsewhere.mkdir()
    with monkeypatch.context() as patch:
        if change == "cache":
            patch.setattr(tempfile, "tempdir", str(elsewhere))
        else:
            for name in ("TMPDIR", "TEMP", "TMP"):
                patch.setenv(name, str(elsewhere))
            patch.setattr(tempfile, "tempdir", None)
        isolation.pytest_unconfigure(config)

    assert os.environ.get("LOCALAPPDATA") == previous
    assert not root.exists(), f"owned signer root leaked after the {change} changed: {root}"


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows reparse point")
def test_a_creation_parent_replaced_by_a_junction_is_never_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Independent-verifier regression (T1c B1, second correction): the recorded
    parent is used as recorded, never resolved again through a later redirect."""
    import _winapi

    from tests import conftest as isolation

    parent = tmp_path / "creation-parent"
    parent.mkdir()
    with monkeypatch.context() as patch:
        patch.setattr(tempfile, "tempdir", str(parent))
        root, token = isolation._create_owned_session_root()
    recorded = Path(os.path.realpath(root)).parent
    moved = tmp_path / "moved-original-parent"
    parent.rename(moved)
    _winapi.CreateJunction(str(moved), str(parent))
    try:
        assert isolation._remove_owned_session_root(root, token=token, parent=recorded) is False
        assert (moved / root.name).is_dir()
    finally:
        parent.rename(tmp_path / "parked-junction")
        moved.rename(parent)
    assert isolation._remove_owned_session_root(root, token=token, parent=recorded) is True
