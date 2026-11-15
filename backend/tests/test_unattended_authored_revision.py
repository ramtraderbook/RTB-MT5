from __future__ import annotations

import asyncio
import json

import pytest

from rtb.mcp.unattended_client import MissionClientError, UnattendedMissionClient
from tests.test_unattended_mission_client import FakeSession, _args, _config, _success
from tests.test_unattended_mission_runner import (
    _compact_config,
    _runner,
    _write_config,
)
from tests.test_unattended_mission_runner import (
    _config as _runner_config,
)

SELECTOR = {"version_id": "v-parent", "expected_manifest_sha256": "a" * 64}


def test_client_forwards_selector_and_retains_event():
    session = FakeSession(_success())
    events = []
    config = _config(authored_revision=SELECTOR)
    asyncio.run(UnattendedMissionClient(session, evidence_sink=events.append).run(config))
    args = _args(session, "register_strategy_design")
    assert args["authored_revision"] == SELECTOR
    assert args["design"] == config.design
    assert any(event.get("tool") == "register_strategy_design"
               and event.get("arguments", {}).get("authored_revision") == SELECTOR
               for event in events)
    assert "authored_revision" not in config.bundle


def test_client_omission_preserves_tool_arguments():
    session = FakeSession(_success())
    asyncio.run(UnattendedMissionClient(session).run(_config()))
    assert "authored_revision" not in _args(session, "register_strategy_design")


@pytest.mark.parametrize("selector", [None, {}, [], {**SELECTOR, "extra": 1},
                                      {**SELECTOR, "expected_manifest_sha256": "A" * 64}])
def test_client_invalid_selector_never_transports(selector):
    session = FakeSession({})
    with pytest.raises(MissionClientError):
        asyncio.run(UnattendedMissionClient(session).run(_config(authored_revision=selector)))
    assert session.calls == []


def test_client_library_selector_refused_before_transport():
    session = FakeSession({})
    with pytest.raises(MissionClientError):
        asyncio.run(UnattendedMissionClient(session).run(
            _config(source_mode="library", source="", source_relpath="",
                    authored_revision=SELECTOR)))
    assert session.calls == []


@pytest.mark.parametrize("compact", [False, True])
def test_loader_accepts_selector(tmp_path, monkeypatch, compact):
    runner = _runner()
    body = _compact_config(tmp_path) if compact else _runner_config()
    body["prepare" if compact else "mission"]["authored_revision"] = SELECTOR
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _: object())
    path = tmp_path / "mission.json"
    if compact:
        path.write_text(json.dumps(body), encoding="utf-8")
    else:
        path = _write_config(tmp_path, body)
    loaded = runner.load_config(path)
    assert loaded.mission.authored_revision == SELECTOR
    assert "authored_revision" not in loaded.mission.bundle
    assert not loaded.evidence_path.exists()


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("selector", [None, {}, {**SELECTOR, "extra": True},
                                      {**SELECTOR, "version_id": "../foreign"}])
def test_loader_refuses_invalid_before_artifacts(tmp_path, monkeypatch, compact, selector):
    runner = _runner()
    body = _compact_config(tmp_path) if compact else _runner_config()
    body["prepare" if compact else "mission"]["authored_revision"] = selector
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _: object())
    path = tmp_path / "mission.json"
    if compact:
        path.write_text(json.dumps(body), encoding="utf-8")
    else:
        path = _write_config(tmp_path, body)
    with pytest.raises(runner.ConfigError):
        runner.load_config(path)
    assert not (tmp_path / "evidence.json").exists()
    assert not (tmp_path / "mission root").exists()


@pytest.mark.parametrize("compact", [False, True])
def test_library_mode_refuses_revision_before_effects(tmp_path, monkeypatch, compact):
    runner = _runner()
    body = _compact_config(tmp_path) if compact else _runner_config()
    section = body["prepare" if compact else "mission"]
    section["source_mode"] = "library"
    section["authored_revision"] = SELECTOR
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _: object())
    path = tmp_path / "mission.json"
    if compact:
        path.write_text(json.dumps(body), encoding="utf-8")
    else:
        path = _write_config(tmp_path, body)
    with pytest.raises(runner.ConfigError, match="authored_revision requires authored mode"):
        runner.load_config(path)
    assert not (tmp_path / "mission root").exists()
    assert not (tmp_path / "evidence.json").exists()


def test_cli_null_selector_exact_error_and_no_work(tmp_path, monkeypatch, capsys):
    runner = _runner()
    body = _runner_config()
    body["mission"]["authored_revision"] = None
    path = _write_config(tmp_path, body)
    monkeypatch.setattr(runner, "_print_closure", lambda *_: print("closure"))
    assert runner.main(["--config", str(path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == "closure\n"
    assert captured.err == (
        "run_unattended_mission: authored revision selector requires two fields\n"
    )
    assert not (tmp_path / "evidence.json").exists()
    assert not (tmp_path / "stderr.log").exists()


def test_resume_with_selector_refuses_before_transport():
    session = FakeSession({})
    with pytest.raises(MissionClientError, match="cannot resume without binding proof"):
        asyncio.run(UnattendedMissionClient(session).run(
            _config(authored_revision=SELECTOR, resume_existing_registration=True)))
    assert session.calls == []
