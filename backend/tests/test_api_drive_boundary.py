"""Durable drive admission retains the declared OOS boundary."""

from unittest.mock import Mock

import pytest
from backend.tests.test_api_operator_workflow import _setup
from fastapi.testclient import TestClient

from rtb.api.app import create_app


def test_drive_boundary_survives_api_restart_and_replay(tmp_path, monkeypatch):
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    client, _database, settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    request = {
        "terminal_id": "research_01", "profile": "config/pipeline.json",
        "oos_spend_confirmed": False, "idempotency_key": "bounded-drive",
    }
    first = client.post("/candidates/cand-one/drive", json=request)
    assert first.status_code == 202, first.text
    job_id = first.json()["job_id"]
    arguments = launch.call_args.args[2]
    assert arguments[arguments.index("--oos-spend-confirmed") + 1] == "false"
    restarted = TestClient(create_app(settings), base_url="http://127.0.0.1")
    assert restarted.get(f"/operator-jobs/{job_id}").status_code == 200
    replay = restarted.post("/candidates/cand-one/drive", json=request)
    assert replay.status_code == 202
    assert replay.json()["job_id"] == job_id
    escalation = restarted.post(
        "/candidates/cand-one/drive", json={**request, "oos_spend_confirmed": True},
    )
    assert escalation.status_code == 409
    assert launch.call_count == 1


@pytest.mark.parametrize("symbol", ["EURUSD", "USDJPY"])
def test_staged_job_replay_is_exact_scope(tmp_path, monkeypatch, symbol):
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    client, _database, settings = _setup(tmp_path, symbol=symbol)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    body = {
        "dispatch_id": "d" * 64, "terminal_id": "research_01",
        "profile": "config/pipeline.json", "wall_clock_seconds": 600,
        "idempotency_key": "exact-staged",
    }
    path = "/candidates/cand-one/staged-executions"
    first = client.post(path, json=body)
    assert first.status_code == 202, first.text
    arguments = launch.call_args.args[2]
    for flag, value in (("--candidate-id", "cand-one"), ("--dispatch-id", "d" * 64),
                        ("--terminal-id", "research_01"), ("--symbol", symbol)):
        assert arguments[arguments.index(flag) + 1] == value
    assert "--authorize-execution" in arguments
    restarted = TestClient(create_app(settings), base_url="http://127.0.0.1")
    replay = restarted.post(path, json=body)
    assert replay.status_code == 202
    assert replay.json()["job_id"] == first.json()["job_id"]
    conflict = restarted.post(path, json={**body, "dispatch_id": "e" * 64})
    assert conflict.status_code == 409
    assert launch.call_count == 1
