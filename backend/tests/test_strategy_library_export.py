"""Portable library export exercises published fixture data, never production state."""
from __future__ import annotations

import hashlib
import io
import subprocess
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from tests.test_strategy_library_preview import _DESIGN_ID, _SOURCE, _build_env

STRATEGY = f"strategy-{_DESIGN_ID}"


def test_bundle_and_no_overwrite(tmp_path: Path) -> None:
    from rtb.strategy_library.export import ExportRefused, build_bundle, write_bundle

    env = _build_env(tmp_path)
    bundle = build_bundle(env.service(), STRATEGY, env.version_id)
    expert = next(key for key in bundle if key.endswith('.mq5'))
    assert bundle[expert] == _SOURCE.encode()
    detail = env.service().get_version(env.version_id, library_strategy_id=STRATEGY)
    for dep in detail.version.dependencies.dependencies:
        assert hashlib.sha256(bundle['MQL5/' + dep.path]).hexdigest() == dep.sha256
    assert env.version_id in bundle['README.md'].decode()
    target = tmp_path / 'output'
    assert write_bundle(target, bundle, dry_run=True) == 'exported'
    assert not target.exists()
    assert write_bundle(target, bundle) == 'exported'
    assert write_bundle(target, bundle) == 'unchanged'
    (target / expert).write_bytes(b'changed')
    with pytest.raises(ExportRefused, match='existing'):
        write_bundle(target, bundle)
    assert (target / expert).read_bytes() == b'changed'


def test_junction_refuses_before_any_write(tmp_path: Path) -> None:
    from rtb.strategy_library.export import ExportRefused, write_bundle

    target = tmp_path / 'output'
    target.mkdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    link = target / 'MQL5'
    try:
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(outside)],
                       check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip('Windows junction creation unavailable')
    bundle = {'README.md': b'readme', 'MQL5/Experts/ea.mq5': b'source',
              'MQL5/Include/RTB/header.mqh': b'header'}
    for dry_run in (True, False):
        with pytest.raises(ExportRefused):
            write_bundle(target, bundle, dry_run=dry_run)
        assert not (target / 'README.md').exists()
        assert list(outside.iterdir()) == []


def test_path_escape_refuses_before_any_write(tmp_path: Path) -> None:
    from rtb.strategy_library.export import ExportRefused, write_bundle

    target = tmp_path / 'output'
    with pytest.raises(ExportRefused):
        write_bundle(target, {'README.md': b'readme', '../escape': b'escape'})
    assert not target.exists()
    assert not (tmp_path / 'escape').exists()


def test_symlink_target_refuses_even_when_files_match(tmp_path: Path) -> None:
    from rtb.strategy_library.export import ExportRefused, write_bundle

    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'README.md').write_bytes(b'readme')
    target = tmp_path / 'output'
    try:
        target.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip('symlink creation unavailable')
    with pytest.raises(ExportRefused):
        write_bundle(target, {'README.md': b'readme'})
    assert (outside / 'README.md').read_bytes() == b'readme'


def test_missing_pinned_dependency_refuses(tmp_path: Path) -> None:
    from rtb.strategy_library.export import ExportRefused, build_bundle

    env = _build_env(tmp_path)
    empty = tmp_path / 'empty-kernel'
    empty.mkdir()
    with pytest.raises(ExportRefused, match='[.]mqh'):
        build_bundle(env.service(kernel_root=empty), STRATEGY, env.version_id)


def test_http_zip_and_refusals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import rtb.api.routes.strategy_library as route
    from rtb.strategy_library.preview import StrategyLibraryPreviewService

    root = tmp_path / 'var' / 'generation'
    env = _build_env(tmp_path, artifact_root=root.parent / 'strategy-library')
    monkeypatch.setattr(route, '_preview_service', lambda settings, conn:
        StrategyLibraryPreviewService(
            conn, artifact_root=env.artifact_root, kernel_root=env.kernel_root))
    client = TestClient(create_app(ApiSettings(db_path=tmp_path / 'research.db',
                                              registry_path=tmp_path / 'registry',
                                              generation_root=root)),
                        base_url='http://127.0.0.1')
    url = f'/strategy-library/{STRATEGY}/versions/{env.version_id}/export.zip'
    response = client.get(url)
    assert response.status_code == 200
    assert response.headers['content-type'] == 'application/zip'
    expected = f'attachment; filename="{STRATEGY}-{env.version_id}.zip"'
    assert response.headers['content-disposition'] == expected
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
        expert = next(name for name in names if name.endswith('.mq5'))
        assert archive.read(expert) == _SOURCE.encode()
        assert 'README.md' in names
    unknown = f'/strategy-library/{STRATEGY}/versions/unknown/export.zip'
    assert client.get(unknown).status_code == 404
    empty = tmp_path / 'empty-kernel'
    empty.mkdir()
    monkeypatch.setattr(route, '_preview_service', lambda settings, conn:
        StrategyLibraryPreviewService(conn, artifact_root=env.artifact_root, kernel_root=empty))
    assert client.get(url).status_code == 409



def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_a_superseded_kernel_file_is_recovered_byte_exact_from_git_history(tmp_path: Path) -> None:
    from rtb.strategy_library.export import pinned_kernel_bytes

    repo = tmp_path / "repo"
    kernel = repo / "backend" / "mql5" / "kernel"
    kernel.mkdir(parents=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "core.autocrlf", "false")
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "user.name", "test")
    (kernel / "Ctx.mqh").write_bytes(b"old line\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "old")
    (kernel / "Ctx.mqh").write_bytes(b"new line\r\n")
    _git(repo, "commit", "-q", "-am", "new")

    assert pinned_kernel_bytes(kernel, "Ctx.mqh", _sha(b"new line\r\n")) == b"new line\r\n"
    assert pinned_kernel_bytes(kernel, "Ctx.mqh", _sha(b"old line\n")) == b"old line\n"
    # The working copy may hold CRLF while history holds LF: the pinned digest decides.
    assert pinned_kernel_bytes(kernel, "Ctx.mqh", _sha(b"old line\r\n")) == b"old line\r\n"
    assert pinned_kernel_bytes(kernel, "Ctx.mqh", _sha(b"never committed")) is None
    assert (kernel / "Ctx.mqh").read_bytes() == b"new line\r\n"


def test_a_kernel_outside_any_git_repository_only_matches_its_current_bytes(tmp_path: Path) -> None:
    from rtb.strategy_library.export import pinned_kernel_bytes

    kernel = tmp_path / "kernel"
    kernel.mkdir()
    (kernel / "Ctx.mqh").write_bytes(b"current")
    assert pinned_kernel_bytes(kernel, "Ctx.mqh", _sha(b"current")) == b"current"
    assert pinned_kernel_bytes(kernel, "Ctx.mqh", _sha(b"other")) is None


def test_the_script_reports_a_storage_refusal_and_keeps_going(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import importlib.util
    import sys

    from rtb.storage.errors import StorageError

    env = _build_env(tmp_path)
    env.conn.close()
    spec = importlib.util.spec_from_file_location(
        "export_strategy_library_under_test",
        Path(__file__).resolve().parents[2] / "scripts" / "export_strategy_library.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    def refuse(service, strategy_id, version_id):
        raise StorageError("pending durable proof")

    monkeypatch.setattr(script, "build_bundle", refuse)
    monkeypatch.setattr(sys, "argv", [
        "export_strategy_library.py", "--db", str(tmp_path / "research.db"),
        "--artifact-root", str(env.artifact_root), "--out", str(tmp_path / "out"),
        "--include-unqualified"])

    assert script.main() == 1
    out = capsys.readouterr().out
    assert f"refused: {STRATEGY}/{env.version_id}: pending durable proof" in out
    assert "summary: exported=0, unchanged=0, refused=1" in out
    assert not (tmp_path / "out").exists()
