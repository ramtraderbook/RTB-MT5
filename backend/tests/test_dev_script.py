from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


def _module():
    path = Path(__file__).parents[2] / "scripts" / "dev.py"
    spec = importlib.util.spec_from_file_location("rtb_dev_script", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_web_preflight_reports_missing_node_modules(monkeypatch, tmp_path: Path) -> None:
    module = _module()
    monkeypatch.setattr(module, "FRONTEND", tmp_path / "frontend")
    monkeypatch.setattr(module.shutil, "which", lambda _name: "C:/node/npm.cmd")

    error = module._preflight(("web",))

    assert error is not None
    assert "npm ci" in error


def test_api_only_preflight_does_not_require_frontend(monkeypatch) -> None:
    module = _module()
    monkeypatch.setattr(module.shutil, "which", lambda _name: None)

    assert module._preflight(("api",)) is None


def test_api_launch_is_provider_free(monkeypatch) -> None:
    module = _module()
    launched = []
    monkeypatch.setattr(
        module.subprocess,
        "Popen",
        lambda argv, **kwargs: launched.append((argv, kwargs)),
    )

    module._launch("api")

    argv, _kwargs = launched[0]
    assert "--research-composition" not in argv
    assert "--read-only" not in argv


def test_running_matches_vite_server_but_not_vitest(monkeypatch) -> None:
    module = _module()
    frontend = str(module.FRONTEND)
    monkeypatch.setattr(module, "os_pid", lambda: 999)
    monkeypatch.setattr(
        module,
        "_powershell",
        lambda _script: json.dumps(
            [
                {
                    "ProcessId": 41,
                    "CommandLine": (f"node.exe {frontend}\\node_modules\\vite\\bin\\vite.js"),
                },
                {
                    "ProcessId": 42,
                    "CommandLine": (f"node.exe {frontend}\\node_modules\\vitest\\vitest.mjs run"),
                },
                {
                    "ProcessId": 43,
                    "CommandLine": f"npm.cmd --prefix {frontend} test",
                },
            ]
        ),
    )

    running = module._running()

    assert [(process.pid, process.kind) for process in running] == [(41, "web")]


def test_failed_web_preflight_never_stops_a_healthy_process(monkeypatch) -> None:
    module = _module()
    running = SimpleNamespace(kind="web", pid=41)
    kill = Mock()
    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.setattr(module, "_running", lambda: [running])
    monkeypatch.setattr(module, "_report", lambda _rows: None)
    monkeypatch.setattr(
        module,
        "_preflight",
        lambda _wanted, **_kwargs: "frontend/node_modules is missing",
    )
    monkeypatch.setattr(module, "_kill", kill)

    assert module.main(["--only", "web"]) == 2
    kill.assert_not_called()


def test_ensure_running_never_restarts_a_live_api(monkeypatch) -> None:
    module = _module()
    running = SimpleNamespace(kind="api", pid=41)
    launch = Mock(return_value=SimpleNamespace(pid=42))
    kill = Mock()
    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.setattr(module, "_running", lambda: [running])
    monkeypatch.setattr(module, "_report", lambda _rows: None)
    monkeypatch.setattr(module, "_preflight", lambda _wanted: None)
    monkeypatch.setattr(module, "_port_holder", lambda _port: None)
    monkeypatch.setattr(module, "_launch", launch)
    monkeypatch.setattr(module, "_kill", kill)

    assert module.main(["--ensure-running"]) == 0

    kill.assert_not_called()
    launch.assert_called_once_with("web")
