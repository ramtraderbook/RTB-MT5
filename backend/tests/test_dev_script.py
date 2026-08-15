from __future__ import annotations

import importlib.util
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
