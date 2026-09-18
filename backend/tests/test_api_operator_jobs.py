"""HTTP coverage for the shared operator-job outcomes listing."""
# ruff: noqa: E501

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.campaign.service import record_oos_result
from rtb.operator_jobs.progress import JOB_ID_ENV, JOB_OWNER_ENV
from rtb.storage import db
from rtb.storage.operator_jobs import OperatorJobRepository
from tests.test_campaign_service import _SAFE_USAGE, _make_campaign, _make_optimized_candidate


def _client(path: Path) -> TestClient:
    return TestClient(
        create_app(ApiSettings(db_path=path, registry_path=path.with_suffix(".yaml"))),
        base_url="http://127.0.0.1",
    )


def _job(
    repository: OperatorJobRepository,
    candidate: str,
    *,
    kind: str = "export",
    campaign: str = "camp",
):
    return repository.create(
        kind=kind, candidate_public_id=candidate, campaign_public_id=campaign,
        terminal_id=None, arguments=("python",), owner_kind="windows-job",
        deadline_at_utc="2099-01-01T00:00:00Z" if kind == "drive" else None,
    )


def _seed(path: Path) -> tuple[str, str, str]:
    conn = db.connect(path)
    repository = OperatorJobRepository(conn, terminal_notification_emitter=lambda _job: None)
    old = _job(repository, "old")
    middle = _job(repository, "middle", kind="export")
    new = _job(repository, "new", kind="drive")
    dated_jobs = (
        (old, "2026-01-01T00:00:00Z"),
        (middle, "2026-01-02T00:00:00Z"),
        (new, "2026-01-03T00:00:00Z"),
    )
    for job, created in dated_jobs:
        conn.execute("UPDATE operator_jobs SET created_at_utc=? WHERE id=?", (created, job.id))
    repository.finish(new.id, state="failed", exit_code=1, stdout="secret-out", stderr="secret-err")
    conn.commit()
    conn.close()
    return old.id, middle.id, new.id


def test_list_preserves_items_and_adds_shared_outcomes_summary_and_filters(tmp_path: Path) -> None:
    path = tmp_path / "rtb.db"
    old, middle, new = _seed(path)
    body = _client(path).get("/operator-jobs?limit=1").json()
    assert body["summary"]["execution_jobs_total"] == 3
    item = body["items"][0]
    legacy_fields = {
        "job_id", "kind", "state", "campaign_public_id", "candidate_public_id",
        "created_at_utc", "finished_at_utc", "exit_code", "phase", "completed_units",
        "total_units", "unit", "recorded_at_utc",
    }
    additive_fields = {
        "execution_outcome", "research_outcome", "research_stage", "research_reason",
        "evaluation_identity", "family_fingerprint", "diagnostic_category",
    }
    assert set(item) == legacy_fields | additive_fields
    assert item["job_id"] == new and item["research_outcome"] == "unknown"
    assert item["diagnostic_category"] == "present"
    assert "secret-out" not in str(item) and "secret-err" not in str(item)
    assert item["evaluation_identity"] is None

    client = _client(path)

    def ids(query: str) -> list[str]:
        return [row["job_id"] for row in client.get(f"/operator-jobs?{query}").json()["items"]]

    assert ids("kind=export") == [middle, old]
    assert ids("state=queued") == [middle, old]
    assert ids("candidate=middle") == [middle]
    assert ids("research=unknown") == [new, middle, old]
    assert ids("created_from=2026-01-02T00:00:00Z&created_to=2026-01-03T00:00:00Z") == [middle]


def test_list_accepts_native_insufficient_evidence_filter_without_changing_oos_summary(tmp_path: Path) -> None:
    path = tmp_path / "rtb.db"
    _old, _middle, job_id = _seed(path)
    conn = db.connect(path)
    conn.execute(
        "UPDATE operator_jobs SET exit_code=4,stdout=? WHERE id=?",
        ('{"kind":"INCONCLUSIVE","exit_code":4,"candidate_id":"new","campaign_id":"camp","failure":"no tick history"}', job_id),
    )
    conn.commit()
    conn.close()
    body = _client(path).get("/operator-jobs?research=insufficient_evidence").json()
    assert body["items"][0]["job_id"] == job_id
    assert body["items"][0]["state"] == "failed"
    assert body["items"][0]["research_outcome"] == "insufficient_evidence"
    assert body["items"][0]["research_reason"] == "no tick history"
    assert body["summary"]["verified_evaluations_total"] == 0


def test_list_cursor_pages_only_and_invalid_query_is_read_only(tmp_path: Path) -> None:
    path = tmp_path / "rtb.db"
    _seed(path)
    client = _client(path)
    first = client.get("/operator-jobs?limit=1").json()
    second = client.get(f"/operator-jobs?limit=1&cursor={first['next_cursor']}").json()
    assert first["summary"] == second["summary"]
    before = path.read_bytes()
    for query in (
        "state=nope", "kind=nope", "research=nope",
        "created_from=2026-01-01T00:00:00%2B00:00",
        "created_from=2026-01-01T00:00:00.000Z",
        "created_from=2026-01-01T00:00:00-00:00",
        "created_from=2026-01-01T00:00:00",
        "created_from=2026-01-01 00:00:00Z",
        "created_from=2026-01-02T00:00:00Z&created_to=2026-01-02T00:00:00Z", "cursor=not-a-cursor",
    ):
        assert client.get(f"/operator-jobs?{query}").status_code == 422
    assert path.read_bytes() == before


def test_list_serializes_database_local_oos_identity_and_empty_scope(
    tmp_path: Path, monkeypatch,
) -> None:
    path = tmp_path / "rtb.db"
    conn = db.connect(path)
    repository = OperatorJobRepository(conn, terminal_notification_emitter=lambda _job: None)
    expected: dict[str, tuple[str, int]] = {}
    for candidate_id, passed in (("candidate-pass", True), ("candidate-failed", False)):
        campaign = _make_campaign(conn, campaign_id=f"campaign-{candidate_id}")
        candidate = _make_optimized_candidate(conn, campaign.id, candidate_id=candidate_id)
        job = _job(repository, candidate_id, kind="drive", campaign=campaign.campaign_id)
        repository.mark_running(
            job.id, pid=1, process_started_at_utc="2026-01-01T00:00:00Z",
            executable="python", fingerprint="a" * 64,
        )
        monkeypatch.setenv(JOB_ID_ENV, job.id)
        monkeypatch.setenv(JOB_OWNER_ENV, job.owner_name)
        _, result = record_oos_result(
            conn, campaign=campaign, candidate=candidate, usage=_SAFE_USAGE, passed=passed,
            backtest_id=None, metrics_json="{}", now_utc="2026-01-01T00:00:00Z",
        )
        repository.finish(job.id, state="succeeded", exit_code=0, stdout="", stderr="")
        expected["oos_passed" if passed else "oos_failed"] = (job.id, result.id)
    conn.commit()
    conn.close()
    client = _client(path)
    for research, (job_id, result_id) in expected.items():
        item = client.get(f"/operator-jobs?research={research}").json()["items"][0]
        assert item["job_id"] == job_id
        assert item["evaluation_identity"] == {"kind": "oos_result", "id": result_id}
    empty = client.get("/operator-jobs?candidate=absent").json()
    assert empty["items"] == [] and empty["next_cursor"] is None
    assert empty["summary"]["execution_jobs_total"] == 0
    assert empty["summary"]["verified_evaluations_total"] == 0
    assert empty["summary"]["oos_passed"] == empty["summary"]["oos_failed"] == 0
    assert empty["summary"]["oos_pass_percent"] is None
    assert empty["summary"]["oos_failed_percent"] is None


def test_list_caps_page_at_200_without_capping_the_summary(tmp_path: Path) -> None:
    path = tmp_path / "rtb.db"
    conn = db.connect(path)
    repository = OperatorJobRepository(conn, terminal_notification_emitter=lambda _job: None)
    for number in range(201):
        _job(repository, f"candidate-{number}")
    conn.close()
    client = _client(path)
    first = client.get("/operator-jobs?limit=200").json()
    second = client.get(f"/operator-jobs?cursor={first['next_cursor']}").json()
    assert len(first["items"]) == 200 and len(second["items"]) == 1
    assert first["summary"]["execution_jobs_total"] == 201
    assert second["summary"]["execution_jobs_total"] == 201
    assert client.get("/operator-jobs?limit=201").status_code == 422
