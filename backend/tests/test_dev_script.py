from __future__ import annotations

import importlib.util
import json
import subprocess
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


def test_serving_api_command_requires_exact_non_path_tokens(monkeypatch) -> None:
    module = _module()
    serving = module._api_command()
    case_distinct_option = [*serving]
    case_distinct_option[3] = "--DB"
    monkeypatch.setattr(
        module,
        "_command_tokens",
        lambda command: serving if command == "serving" else case_distinct_option,
    )
    monkeypatch.setattr(module, "os_path_norm", str.lower)

    assert module._is_serving_api_command("serving")
    assert not module._is_serving_api_command("case-distinct-option")


def test_running_selects_only_the_exact_serving_api_command(monkeypatch) -> None:
    module = _module()
    serving = module._api_command()
    detached = [
        sys.executable, "-m", "rtb.api", "--own-operator-job", "a" * 32,
        "--owner-handoff-token", "b" * 64, "--db", str(module.REPO_ROOT / "research.db"),
    ]
    hypothetical_owner = [
        str(module.VENV_PYTHON), "-m", "rtb.api", "--future-owner", "a" * 32,
        "--db", "research.db",
    ]
    monkeypatch.setattr(module, "os_pid", lambda: 999)
    monkeypatch.setattr(
        module,
        "_powershell",
        lambda _script: json.dumps([
            {"ProcessId": 41, "CommandLine": subprocess.list2cmdline(serving)},
            {"ProcessId": 42, "CommandLine": subprocess.list2cmdline(detached)},
            {"ProcessId": 43, "CommandLine": subprocess.list2cmdline(hypothetical_owner)},
        ]),
    )

    assert [(process.pid, process.kind) for process in module._running()] == [(41, "api")]


def test_running_tolerates_control_characters_in_foreign_command(monkeypatch) -> None:
    module = _module()
    raw = json.dumps([
        {"ProcessId": 40, "CommandLine": "foreign.exe control\x1a"},
        {
            "ProcessId": 41,
            "CommandLine": subprocess.list2cmdline(module._api_command()),
        },
    ]).replace("\\u001a", "\x1a")
    monkeypatch.setattr(module, "os_pid", lambda: 999)
    monkeypatch.setattr(module, "_powershell", lambda _script: raw)

    assert [(process.pid, process.kind) for process in module._running()] == [(41, "api")]


def test_running_does_not_normalise_control_characters_in_api_command(
    monkeypatch, capsys,
) -> None:
    module = _module()
    serving = subprocess.list2cmdline(module._api_command())
    altered = serving.replace("research.db", "research\x1a.db")
    raw = json.dumps([
        {"ProcessId": 41, "CommandLine": serving},
        {"ProcessId": 42, "CommandLine": altered},
    ]).replace("\\u001a", "\x1a")
    monkeypatch.setattr(module, "os_pid", lambda: 999)
    monkeypatch.setattr(module, "_powershell", lambda _script: raw)

    running = module._running()

    assert [(process.pid, process.kind) for process in running] == [(41, "api")]
    assert running[0].command == serving
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_running_warns_when_inventory_cannot_be_parsed(monkeypatch, capsys) -> None:
    module = _module()
    monkeypatch.setattr(module, "_powershell", lambda _script: "not JSON")

    assert module._running() == []
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        "warning: could not parse process inventory: Expecting value: line 1 column 1 (char 0)\n"
    )


def test_powershell_uses_utf8_output_and_replaces_decode_errors(monkeypatch) -> None:
    module = _module()
    run = Mock(return_value=SimpleNamespace(stdout="inventory"))
    monkeypatch.setattr(module.subprocess, "run", run)

    assert module._powershell("inventory-command") == "inventory"
    run.assert_called_once_with(
        [
            "powershell", "-NoProfile", "-NonInteractive", "-Command",
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;inventory-command",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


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


def _restart_doubles(monkeypatch, module, *, running=()):
    calls: list[str] = []
    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.setattr(module, "_running", lambda: list(running))
    monkeypatch.setattr(module, "_report", lambda _rows: None)
    monkeypatch.setattr(module, "_preflight", lambda _wanted: None)
    monkeypatch.setattr(module, "_port_holder", lambda _port: None)
    monkeypatch.setattr(module, "_kill", lambda _process: True)
    monkeypatch.setattr(
        module, "_launch", lambda kind: calls.append(f"launch:{kind}") or SimpleNamespace(pid=7)
    )
    monkeypatch.setattr(
        module, "_upgrade_isolated_databases", lambda: calls.append("upgrade")
    )
    return calls


def test_restarting_the_api_upgrades_isolated_databases_first(monkeypatch) -> None:
    module = _module()
    calls = _restart_doubles(monkeypatch, module, running=[SimpleNamespace(kind="api", pid=41)])

    assert module.main(["--only", "api"]) == 0

    assert calls == ["upgrade", "launch:api"]


def test_restarting_only_the_web_does_not_upgrade_databases(monkeypatch) -> None:
    module = _module()
    calls = _restart_doubles(monkeypatch, module)

    assert module.main(["--only", "web"]) == 0

    assert calls == ["launch:web"]


def test_ensure_running_upgrades_only_when_it_starts_the_api(monkeypatch) -> None:
    module = _module()
    calls = _restart_doubles(monkeypatch, module, running=[SimpleNamespace(kind="web", pid=9)])

    assert module.main(["--ensure-running"]) == 0

    assert calls == ["upgrade", "launch:api"]


def test_upgrade_runs_the_sanctioned_command_and_never_blocks(monkeypatch, capsys) -> None:
    module = _module()
    seen = {}

    def fake_run(argv, **kwargs):
        seen["argv"], seen["kwargs"] = argv, kwargs
        return SimpleNamespace(
            returncode=1, stdout="isolated databases: 2 checked, 1 upgraded\n  restored: x\n",
            stderr="",
        )

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    module._upgrade_isolated_databases()

    assert seen["argv"][1:] == [
        "-m", "rtb.api", "--db", "research.db", "--upgrade-isolated-databases"
    ]
    assert seen["kwargs"]["cwd"] == str(module.REPO_ROOT)
    out = capsys.readouterr()
    assert "isolated databases: 2 checked, 1 upgraded" in out.out
    assert "the API starts anyway" in out.err


def test_upgrade_that_cannot_run_is_reported_and_never_blocks(monkeypatch, capsys) -> None:
    module = _module()

    def broken(argv, **kwargs):
        raise OSError("python missing")

    monkeypatch.setattr(module.subprocess, "run", broken)
    module._upgrade_isolated_databases()

    assert "could not run" in capsys.readouterr().err


def test_the_upgrade_command_is_never_mistaken_for_the_serving_api(monkeypatch) -> None:
    module = _module()
    command = " ".join(module._upgrade_command())

    assert not module._is_serving_api_command(command)


def test_a_failed_upgrade_never_claims_databases_were_restored(monkeypatch, capsys) -> None:
    """JD-A-003/JD-B-002: attention means the original is NOT back in place."""
    module = _module()
    monkeypatch.setattr(
        module.subprocess, "run",
        lambda argv, **kwargs: SimpleNamespace(
            returncode=1,
            stdout="isolated databases: 1 checked, 0 upgraded\n  attention: m1 needs a person\n",
            stderr="",
        ),
    )
    module._upgrade_isolated_databases()

    err = capsys.readouterr().err
    assert "restored" not in err
    assert "need attention" in err and "the API starts anyway" in err
