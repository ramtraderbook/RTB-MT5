import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from rtb.storage import isolated_upgrade as u
from tests.test_isolated_db_upgrade import _old_database, _repo, _run

NOW = "2026-11-20T12:00:00Z"


@pytest.mark.parametrize("kind", ["symlink", "junction"])
@pytest.mark.parametrize("level", ["base", "run", "child"])
def test_interrupted_scan_never_follows_aliases(tmp_path, kind, level):
    root = _repo(tmp_path)
    base = root / "backend/var/db-backups"
    run = base / "isolated-upgrade-20261001T000000Z"
    link = {"base": base, "run": run, "child": run / "backend"}[level]
    target = tmp_path / "target"
    relative = {"base": Path("isolated-upgrade-20261001T000000Z/backend"),
                "run": Path("backend"), "child": Path(".")}[level]
    aside = target / relative / "var/missions/m1/research.db.original"
    _old_database(aside)
    before = aside.read_bytes()
    link.parent.mkdir(parents=True, exist_ok=True)
    if kind == "symlink":
        link.symlink_to(target, target_is_directory=True)
    else:
        result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                                capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
    report = _run(root)
    assert report.exit_code == 0 and not report.entries, report
    assert aside.read_bytes() == before


def test_manual_missing_original_cli_exit(tmp_path, monkeypatch, capsys):
    from rtb.api import __main__ as api
    root = _repo(tmp_path)
    aside = (root / "backend/var/db-backups/isolated-upgrade-20261001T000000Z"
             / "backend/var/missions/m1/research.db.original")
    _old_database(aside)
    registry = root / "config/final-results-sources.json"
    data = json.loads(registry.read_text())
    data["sources"].append({
        "id": "m1", "label": "Manual m1", "database": "backend/var/missions/m1/research.db",
    })
    registry.write_text(json.dumps(data))
    monkeypatch.setattr(api, "_repository_root", lambda: root)
    for _ in range(2):
        with pytest.raises(SystemExit) as exit:
            api.main(["--db", str(root / "research.db"), "--upgrade-isolated-databases"])
        output = capsys.readouterr().out
        print(exit.value.code, output)
        assert exit.value.code == 1 and "attention:" in output and "research.db.original" in output


@pytest.mark.parametrize("output", [
    "failed: migration refused", "attention: original is aside", "",
])
def test_launcher_wording(tmp_path, monkeypatch, capsys, output):
    script = Path(__file__).resolve().parents[2] / "scripts/dev.py"
    spec = importlib.util.spec_from_file_location("dev_probe", script)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.subprocess, "run", lambda *a, **kw: SimpleNamespace(
        returncode=1, stdout=output, stderr="registry error" if not output else ""))
    module._upgrade_isolated_databases()
    text = capsys.readouterr()
    assert "restored" not in text.out + text.err
    assert text.err.splitlines()[-1] == (
        "  some isolated databases need attention (see the lines above; nothing was "
        "changed unless a line says so); the API starts anyway"
    )
    assert output in text.out


def test_partial_deletion_report_keeps_prior_success(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    base = root / "backend/var/db-backups"
    first = base / "isolated-upgrade-20261001T000000Z"
    second = base / "isolated-upgrade-20261002T000000Z"
    for run in (first, second):
        run.mkdir(parents=True)
        (run / "a").write_bytes(b"123")
        (run / "b").write_bytes(b"456")
    real = u.shutil.rmtree
    def partial(path):
        if path == second:
            (path / "a").unlink()
            raise PermissionError("locked b")
        real(path)
    monkeypatch.setattr(u.shutil, "rmtree", partial)
    report = u.prune_isolated_upgrade_backups(root, now_utc=NOW)
    assert [r.name for r in report.pruned] == [first.name]
    assert report.freed_bytes == 6 and not first.exists() and (second / "b").exists()
    assert report.kept[0].name == second.name
    assert "locked b" in report.kept[0].reason
    print(report.summary_lines())


def test_original_symlink_only_copy_is_kept(tmp_path):
    # Parent adaptation: the verifier's observational advisory asserted the
    # baseline deletion; it now pins the fix (a run holding any alias is kept).
    root = tmp_path / "repo"
    run = root / "backend/var/db-backups/isolated-upgrade-20261001T000000Z"
    aside = run / "backend/var/missions/m1/research.db.original"
    target = run / "retained.db"
    _old_database(target)
    aside.parent.mkdir(parents=True)
    aside.symlink_to(target)
    report = u.prune_isolated_upgrade_backups(root, now_utc=NOW)
    assert not report.pruned and target.exists() and aside.is_symlink()
    assert report.kept and "alias" in report.kept[0].reason
