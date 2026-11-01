"""Public closure replay never repeats mission work or exposes raw diagnostics."""
from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import pytest

import rtb.reporting.pipeline_summary as projection
from tests.test_unattended_mission_runner import _forbid_mission_work, _runner, _write_config


def test_summary_only_replays_exact_normal_closure_without_any_mission_work(
    tmp_path, monkeypatch, capsys,
):
    runner = _runner()
    config = _write_config(tmp_path)
    evidence = {"status": "success", "outcome": {"mission_state": "NEEDS_DECISION"},
                "events": []}

    async def fake_run(config):
        return evidence

    monkeypatch.setattr(runner, "_run", fake_run)
    assert runner.main(["--config", str(config)]) == 0
    original = capsys.readouterr()
    assert original.err == ""
    (tmp_path / "stderr.log").write_text("retained diagnostic", encoding="utf-8")
    before = {p.relative_to(tmp_path): p.read_bytes()
              for p in tmp_path.rglob("*") if p.is_file()}
    calls = _forbid_mission_work(runner, monkeypatch)
    assert runner.main(["--config", str(config), "--summary-only"]) == 0
    replay = capsys.readouterr()
    assert replay.out == original.out
    assert replay.err == ""
    assert calls == []
    assert before == {p.relative_to(tmp_path): p.read_bytes()
                      for p in tmp_path.rglob("*") if p.is_file()}


@pytest.mark.parametrize("contents", [
    None, "{broken", "[]", '{"status":[]}', '{"status":{}}',
])
def test_summary_only_refuses_missing_or_invalid_evidence_without_writes(
    tmp_path, monkeypatch, capsys, contents,
):
    runner = _runner()
    config = _write_config(tmp_path)
    if contents is not None:
        (tmp_path / "evidence.json").write_text(contents, encoding="utf-8")
    before = {p.relative_to(tmp_path): p.read_bytes()
              for p in tmp_path.rglob("*") if p.is_file()}
    calls = _forbid_mission_work(runner, monkeypatch)
    assert runner.main(["--config", str(config), "--summary-only"]) == 1
    output = capsys.readouterr()
    assert output.err == (
        "run_unattended_mission: retained closure evidence unavailable or invalid\n"
    )
    assert "Outcome: error\n" in output.out
    assert calls == []
    assert before == {p.relative_to(tmp_path): p.read_bytes()
                      for p in tmp_path.rglob("*") if p.is_file()}


@pytest.mark.parametrize("matching, diagnostic, expected", [
    (True, "rtb.tester.errors.ProcessLaunchError: IPC send failed; "
     "owned terminal lease lost authenticated identity: inventory_empty; PRIVATE_TOKEN",
     "MT5 communication failed (IPC); the owned terminal identity was lost"),
    (True, "unrecognized PRIVATE_TOKEN", None),
    (False, "rtb.tester.errors.ProcessLaunchError: IPC send failed; "
     "owned terminal lease lost authenticated identity", None),
])
def test_failed_job_cause_is_concrete_only_for_exact_candidate_and_known_failure(
    tmp_path, monkeypatch, matching, diagnostic, expected,
):
    path = tmp_path / "state.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE operator_jobs "
                 "(id TEXT, kind TEXT, candidate_public_id TEXT, state TEXT, error TEXT)")
    conn.execute("INSERT INTO operator_jobs VALUES (?, 'drive', ?, 'failed', ?)",
                 ("job-exact", "candidate" if matching else "other", diagnostic))
    conn.execute("CREATE TABLE unattended_mission_transitions "
                 "(mission_id TEXT, ordinal INTEGER, to_state TEXT, measured_outcome TEXT)")
    conn.execute("INSERT INTO unattended_mission_transitions VALUES "
                 "('mission', 1, 'NEEDS_DECISION', 'technical_execution_failure')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(projection, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1, state="BACKTESTED")))
    monkeypatch.setattr(projection, "TransitionLogRepository", lambda conn: SimpleNamespace(
        list_for_candidate=lambda candidate: []))
    before = path.read_bytes()
    result = projection.project(path, "candidate", {"status": "success", "outcome": {
        "mission_id": "mission", "job_id": "job-exact", "job_state": "failed",
        "mission_state": "NEEDS_DECISION"}})
    output = projection.render(result)
    assert result.outcome == "NEEDS_DECISION"
    assert "technical_execution_failure" in output
    assert "PRIVATE_TOKEN" not in output
    if expected:
        assert expected in output
    else:
        assert "MT5 communication failed" not in output
    assert path.read_bytes() == before


@pytest.mark.parametrize("exit_code, candidate_state, expected", [
    (3, "CANDIDATE_REJECTED",
     "| job | finished | exit 3: gate rejection, not a technical failure |"),
    (1, "CANDIDATE_REJECTED", "| job | failed |"),
    (3, "BACKTESTED", "| job | failed |"),
])
def test_gate_rejection_exit_is_not_presented_as_a_technical_job_failure(
    tmp_path, monkeypatch, exit_code, candidate_state, expected,
):
    path = tmp_path / "state.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE operator_jobs (id TEXT, kind TEXT, candidate_public_id TEXT, "
                 "state TEXT, exit_code INTEGER, error TEXT)")
    conn.execute("INSERT INTO operator_jobs VALUES ('job-exact', 'drive', 'candidate', "
                 "'failed', ?, NULL)", (exit_code,))
    conn.commit()
    conn.close()
    monkeypatch.setattr(projection, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1, state=candidate_state)))
    monkeypatch.setattr(projection, "TransitionLogRepository", lambda conn: SimpleNamespace(
        list_for_candidate=lambda candidate: []))
    before = path.read_bytes()
    output = projection.render(projection.project(path, "candidate", {
        "status": "success",
        "outcome": {"job_id": "job-exact", "job_state": "failed", "mission_state": "REJECTED"},
    }))
    assert expected in output
    assert path.read_bytes() == before


@pytest.mark.parametrize("code, job_id", [(4, "job-exact"), (3, "another-job"), (3, None)])
def test_nonmatching_job_or_exit_never_becomes_finished(tmp_path, monkeypatch, code, job_id):
    path = tmp_path / "state.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE operator_jobs (id TEXT, candidate_public_id TEXT, kind TEXT, "
                 "state TEXT, exit_code INTEGER)")
    conn.execute("INSERT INTO operator_jobs VALUES ('job-exact', 'candidate', 'drive', "
                 "'failed', ?)", (code,))
    conn.commit()
    conn.close()
    monkeypatch.setattr(projection, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1, state="CANDIDATE_REJECTED")))
    monkeypatch.setattr(projection, "TransitionLogRepository", lambda conn: SimpleNamespace(
        list_for_candidate=lambda candidate: []))
    before = path.read_bytes()
    result = projection.project(path, "candidate", {
        "status": "success", "outcome": {"job_id": job_id, "job_state": "failed"}})
    assert next(s for s in result.stages if s.name == "job") == projection.Stage("job", "failed")
    assert path.read_bytes() == before
