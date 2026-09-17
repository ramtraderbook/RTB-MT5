from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).parents[2] / "scripts" / "results_viewer.py"


def _module():
    spec = importlib.util.spec_from_file_location("results_viewer_script", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_prebound_loopback_socket_is_retained_until_uvicorn_adopts_it() -> None:
    module = _module()
    listener = module.reserve_listener()
    try:
        assert listener.getsockname()[0] == "127.0.0.1"
        assert listener.getsockname()[1] != 0
    finally:
        listener.close()


def test_publication_waits_for_readiness_and_uses_reserved_port(tmp_path: Path) -> None:
    module = _module()
    listener = module.reserve_listener()
    instance = tmp_path / "viewer.json"
    args = module._parse([
        "--db", "a.db", "--reports-root", "reports", "--source-id", "s",
        "--campaign-id", "c",
    ])

    class Server:
        started = False

    class Thread:
        def __init__(self): self.calls = 0
        def is_alive(self):
            self.calls += 1
            if self.calls == 2:
                Server.started = True
            return True

    try:
        assert module._publish_when_ready(Server(), instance, args, listener, Thread()) == 0
        record = json.loads(instance.read_text(encoding="utf-8"))
        assert record["url"] == f"http://127.0.0.1:{listener.getsockname()[1]}/"
    finally:
        listener.close()


def test_stop_requires_script_and_exact_identity_without_killing(
    tmp_path: Path, monkeypatch
) -> None:
    module = _module()
    instance = tmp_path / "viewer.json"
    record = {
        "pid": 123,
        "executable": str(Path(module.sys.executable).resolve()),
        "script": str(module.SCRIPT_PATH),
        "cwd": str(Path.cwd()),
        "db_path": str((tmp_path / "a.db").resolve()),
        "reports_root": str((tmp_path / "reports").resolve()),
        "source_id": "source",
        "campaign_id": "campaign",
    }
    instance.write_text(json.dumps(record), encoding="utf-8")
    command = " ".join([
        record["executable"], str(module.SCRIPT_PATH), "--db", record["db_path"], "--reports-root",
        record["reports_root"], "--source-id", "source", "--campaign-id", "campaign",
    ])
    monkeypatch.setattr(module, "_command_line", lambda _: command)
    signalled: list[int] = []
    assert module.stop_owned_instance(instance, terminate=lambda pid, _: signalled.append(pid))
    assert signalled == [123]
    monkeypatch.setattr(module, "_command_line", lambda _: command.replace("campaign", "other"))
    assert module.stop_owned_instance(instance, terminate=lambda *_: None) is False


def test_ownership_recognizes_relative_paths_only_when_they_resolve_to_record(monkeypatch) -> None:
    module = _module()
    monkeypatch.setattr(module.sys, "platform", "linux")
    cwd = Path.cwd()
    db_path = cwd / "research.db"
    reports_root = cwd / "backend" / "var" / "reports"
    record = {
        "executable": str(Path(module.sys.executable).resolve()),
        "script": str(module.SCRIPT_PATH),
        "cwd": str(cwd),
        "db_path": str(db_path.resolve()),
        "reports_root": str(reports_root.resolve()),
        "source_id": "source",
        "campaign_id": "campaign",
    }
    command = (
        f'"{record["executable"]}" scripts/results_viewer.py --db research.db '
        '--reports-root backend/var/reports --source-id source --campaign-id campaign'
    )

    assert module._owned_command(record, command)
    assert not module._owned_command(
        record, command.replace("research.db", "other.db")
    )
    assert not module._owned_command(
        record, command.replace("backend/var/reports", "backend/var/../other-reports")
    )
    assert not module._owned_command(record, command.replace("--db", "--database"))
    assert not module._owned_command(
        record, command.replace("--reports-root", "--report-root")
    )


def test_ownership_parses_quoted_paths_and_refuses_near_matches(monkeypatch) -> None:
    module = _module()
    monkeypatch.setattr(module.sys, "platform", "linux")
    record = {
        "executable": str(Path(module.sys.executable).resolve()),
        "script": str(module.SCRIPT_PATH),
        "cwd": str(Path.cwd()),
        "db_path": str(Path("C:/with space/archive.db").resolve()),
        "reports_root": str(Path("C:/with space/reports").resolve()),
        "source_id": "source",
        "campaign_id": "campaign",
    }
    command = (
        f'"{record["executable"]}" "{module.SCRIPT_PATH}" --db "C:/with space/archive.db" '
        '--reports-root "C:/with space/reports" --source-id source --campaign-id campaign'
    )
    assert module._owned_command(record, command)
    documented = command.replace(f'"{module.SCRIPT_PATH}"', "scripts/results_viewer.py")
    assert module._owned_command(record, documented)
    assert not module._owned_command(record, command.replace("campaign", "campaign-extra"))
    assert not module._owned_command(record, f"{command} --status")
    assert not module._owned_command(record, f"{record['executable']} other.py {command}")
    assert not module._owned_command(record, command.replace(record["executable"], "python -X dev"))
    wrong_executable = command.replace(record["executable"], "C:/other/python.exe")
    assert not module._owned_command(record, wrong_executable)
