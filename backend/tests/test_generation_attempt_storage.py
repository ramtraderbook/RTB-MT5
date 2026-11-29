from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest

from rtb.storage.campaigns import CampaignRepository
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.storage.schema import apply_migrations


def _subject(tmp_path):
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    campaign = CampaignRepository(conn).create(
        campaign_id="campaign", spec_json="{}",
        limits={"max_candidates": 2, "max_generations": 3,
                "max_optimization_passes": 2, "max_campaign_runtime_seconds": 60,
                "max_parameter_count": 3, "max_strategy_complexity_score": 3.0},
        train_start_utc="2025-01-01T00:00:00Z", train_end_utc="2025-02-01T00:00:00Z",
        validation_start_utc="2025-02-02T00:00:00Z",
        validation_end_utc="2025-02-10T00:00:00Z",
        oos_start_utc="2025-03-01T00:00:00Z", oos_end_utc="2025-04-01T00:00:00Z",
        created_at_utc="2025-01-01T00:00:00Z",
    )
    conn.execute(
        "INSERT INTO strategy_designs "
        "(design_id,campaign_id,design_json,created_at_utc) "
        "VALUES ('design',?,'{}','2025-01-01T00:00:00Z')",
        (campaign.id,),
    )
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    return conn, "candidate", ex5, GenerationAttemptRepository(conn)


def _seed(repo, candidate_key, ex5):
    attempt = repo.allocate(
        design_id="design", candidate_key=candidate_key, generation_input_sha256="1" * 64,
        recorded_at_utc="2026-08-18T00:00:00Z",
    )
    seed = repo.append_seed(
        attempt_id=attempt.attempt_id, source_text="// instrumented",
        plan_json='{"dependencies":[]}', recorded_at_utc="2026-08-18T00:00:01Z",
    )
    repo.append_code_authority(
        attempt_id=attempt.attempt_id, seed_sha256=seed.seed_sha256,
        ex5_sha256=hashlib.sha256(ex5.read_bytes()).hexdigest(),
        recorded_at_utc="2026-08-18T00:00:02Z",
    )
    return attempt, seed


def test_success_and_selection_require_exact_seed_code_and_ex5(tmp_path) -> None:
    _conn, candidate, ex5, repo = _subject(tmp_path)
    attempt, _seed_row = _seed(repo, candidate, ex5)
    succeeded = repo.finish_success(
        attempt_id=attempt.attempt_id, ex5_path=ex5,
        recorded_at_utc="2026-08-18T00:00:03Z",
    )
    selected = repo.select_success(
        candidate_key=candidate, attempt_id=attempt.attempt_id,
        recorded_at_utc="2026-08-18T00:00:04Z",
    )
    assert succeeded.state == "SUCCEEDED"
    assert selected.attempt_id == attempt.attempt_id
    assert repo.selected(candidate).seed is not None


@pytest.mark.parametrize("fault", (
    None, "authored-hash", "baked-content", "staged-source", "staged-ex5", "unselected",
))
def test_selected_limit_build_requires_the_complete_bound_generation(tmp_path, monkeypatch, fault):
    from rtb.orchestrator import limit_dispatch
    from tests.test_tester_limit_requirements import _ea08_baked_case

    _conn, candidate, ex5, repo = _subject(tmp_path)
    design, authored, baked = _ea08_baked_case("H1")
    authored = authored.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    if fault == "baked-content":
        baked = baked.replace(b"RTBUserOnTick();}", b"RTBUserOnTick(); RTBUserOnTick();}")
    digest = hashlib.sha256(ex5.read_bytes()).hexdigest()
    attempt = repo.allocate(design_id="design", candidate_key=candidate,
                            generation_input_sha256="a" * 64,
                            recorded_at_utc="2026-08-18T00:00:00Z")
    seed = repo.append_seed(
        attempt_id=attempt.attempt_id, source_text=baked.decode(),
        plan_json=json.dumps({
            "authored_source": authored,
            "authored_source_sha256": (
                "b" * 64 if fault == "authored-hash"
                else hashlib.sha256(authored.encode()).hexdigest()
            ),
            "generation_input_sha256": "a" * 64,
        }, sort_keys=True, separators=(",", ":")),
        recorded_at_utc="2026-08-18T00:00:01Z",
    )
    repo.append_code_authority(
        attempt_id=attempt.attempt_id, seed_sha256=seed.seed_sha256,
        ex5_sha256=digest, recorded_at_utc="2026-08-18T00:00:02Z",
    )
    repo.finish_success(attempt_id=attempt.attempt_id, ex5_path=ex5,
                        recorded_at_utc="2026-08-18T00:00:03Z")
    if fault != "unselected":
        repo.select_success(candidate_key=candidate, attempt_id=attempt.attempt_id,
                            recorded_at_utc="2026-08-18T00:00:04Z")
    args = dict(
        candidate_key=candidate, design_id="design", candidate_ex5_sha256=digest,
        staged_source=baked + b"\n" if fault == "staged-source" else baked,
        staged_ex5_sha256="f" * 64 if fault == "staged-ex5" else digest,
    )
    if fault is None:
        assert limit_dispatch.verify_selected_limit_build(repo, design, **args) == digest
        _exercise_limit_driver_binding(
            _conn, monkeypatch, tmp_path, candidate, design, baked, ex5.read_bytes(), digest,
        )
    else:
        with pytest.raises(ValueError):
            limit_dispatch.verify_selected_limit_build(repo, design, **args)


def _exercise_limit_driver_binding(conn, monkeypatch, tmp_path, key, design, baked, code, digest):
    from dataclasses import replace
    from types import SimpleNamespace

    from rtb.orchestrator.errors import InputBindingError
    from rtb.orchestrator.limit_dispatch import install_limit_dispatch
    from rtb.orchestrator.models import CandidateArtifacts, TesterDeps
    from rtb.storage.campaigns import ExecutionProfileRepository
    from rtb.storage.strategy_designs import StrategyDesignRepository
    from rtb.tester.pending_registry import PendingRegistryAuthority

    terminal = tmp_path / "Research-01"
    expert = terminal / "MQL5" / "Experts" / "candidate.ex5"
    expert.parent.mkdir(parents=True)
    expert.write_bytes(code)
    source = expert.with_suffix(".mq5")
    source.write_bytes(baked)
    started = []
    custody = SimpleNamespace(recheck=lambda: started.append("custody"))
    monkeypatch.setattr(PendingRegistryAuthority, "from_profile", lambda _profile: custody)
    monkeypatch.setattr(ExecutionProfileRepository, "project_for_campaign",
                        lambda *_args: SimpleNamespace(profile_id=1))
    profile = SimpleNamespace(terminal_id="research_01", symbol="EURUSD",
                              require_professional_decisive=lambda: None)
    monkeypatch.setattr(ExecutionProfileRepository, "runtime_projection",
                        lambda *_args: SimpleNamespace(runtime_profile=profile))
    # The minted code digest lives on the design row; storage Candidate has none.
    design_row = SimpleNamespace(campaign_id=1, design_id="design", code_sha256=digest,
                                 design_json=design.model_dump_json())
    monkeypatch.setattr(StrategyDesignRepository, "get_by_candidate", lambda *_args: design_row)
    target = SimpleNamespace(path=str(terminal / "terminal64.exe"), terminal_id="research_01")
    from rtb.storage.campaigns import Candidate
    candidate = Candidate(id=1, campaign_id=1, candidate_id=key, state="GENERATED",
                          params_json="{}", lineage_strategy_id=None, generation=1,
                          optimization_passes=0, parameter_count=1, complexity_score=1.0,
                          created_at_utc="2026-11-29T00:00:00Z")
    artifacts = CandidateArtifacts(expert, "EURUSD", "H1", digest, mq5_path=source,
                                   design_id="design")
    deps = TesterDeps(run_backtest_fn=lambda *args, **kwargs: started.append((args, kwargs)))

    bound, wired = install_limit_dispatch(conn, target, candidate, artifacts, deps)
    assert bound.verified_limit_ex5_sha256 == digest
    assert artifacts.verified_limit_ex5_sha256 is None
    wired.run_backtest_fn(target, expert, model=1)
    assert started == ["custody", ((target, expert), {
        "model": 1, "pending_registry_authority": custody, "require_limit_completion": True,
        "expected_limit_ex5_sha256": digest,
    })]
    job = tmp_path / "jobs" / "smoke"
    wired.run_backtest_fn(target, expert, model=1, cwd=job)
    wired.run_backtest_fn(target, expert, model=1, cwd=job)
    first, second = (entry[1]["cwd"] for entry in started[2:])
    assert first != second and job not in (first, second)
    assert first.parent == second.parent == job.parent
    profile.terminal_id = "research_02"
    with pytest.raises(InputBindingError, match="terminal"):
        install_limit_dispatch(conn, target, candidate, artifacts, deps)
    with pytest.raises(InputBindingError, match="program-owned"):
        wired.run_backtest_fn(target, expert, require_limit_completion=False)
    with pytest.raises(InputBindingError, match="program-owned"):
        install_limit_dispatch(conn, target, candidate,
                               replace(artifacts, verified_limit_ex5_sha256=digest), deps)
    assert len(started) == 4


def test_reading_generation_seed_refuses_a_plan_with_the_wrong_outer_binding(tmp_path):
    from types import SimpleNamespace

    conn, candidate, ex5, repository = _subject(tmp_path)
    attempt, _ = _seed(repository, candidate, ex5)

    class CorruptedReadback:
        def execute(self, statement, values):
            cursor = conn.execute(statement, values)
            if "FROM generation_seeds WHERE" not in statement:
                return cursor
            row = list(cursor.fetchone())
            row[3] = '{"dependencies":[],"different":true}'
            row[4] = hashlib.sha256(row[3].encode()).hexdigest()
            return SimpleNamespace(fetchone=lambda: tuple(row))

    reader = GenerationAttemptRepository(CorruptedReadback())
    with pytest.raises(ValueError, match="seed authority"):
        reader.seed(attempt.attempt_id)


def test_missing_foreign_or_drifted_authority_never_succeeds(tmp_path) -> None:
    _conn, candidate, ex5, repo = _subject(tmp_path)
    attempt = repo.allocate(
        design_id="design", candidate_key=candidate, generation_input_sha256="1" * 64,
        recorded_at_utc="2026-08-18T00:00:00Z",
    )
    with pytest.raises(ValueError, match="seed"):
        repo.finish_success(attempt_id=attempt.attempt_id, ex5_path=ex5,
                            recorded_at_utc="2026-08-18T00:00:03Z")
    attempt, _seed_row = _seed(repo, candidate, ex5)
    ex5.write_bytes(b"drifted")
    with pytest.raises(ValueError, match="EX5"):
        repo.finish_success(attempt_id=attempt.attempt_id, ex5_path=ex5,
                            recorded_at_utc="2026-08-18T00:00:03Z")


@pytest.mark.parametrize("state", ["FAILED", "ABORTED"])
def test_non_success_attempt_cannot_be_selected(tmp_path, state) -> None:
    _conn, candidate, _ex5, repo = _subject(tmp_path)
    attempt = repo.allocate(design_id="design", candidate_key=candidate,
                            generation_input_sha256="1" * 64,
                            recorded_at_utc="2026-08-18T00:00:00Z")
    repo.finish_non_success(attempt_id=attempt.attempt_id, state=state,
                            recorded_at_utc="2026-08-18T00:00:01Z")
    with pytest.raises(ValueError, match="SUCCEEDED"):
        repo.select_success(candidate_key=candidate, attempt_id=attempt.attempt_id,
                            recorded_at_utc="2026-08-18T00:00:02Z")


def test_code_before_status_crash_resumes_without_recompile(tmp_path) -> None:
    _conn, candidate, ex5, repo = _subject(tmp_path)
    attempt, _seed_row = _seed(repo, candidate, ex5)
    assert repo.get(attempt.attempt_id).state == "SEEDED"
    assert repo.finish_success(attempt_id=attempt.attempt_id, ex5_path=ex5,
                               recorded_at_utc="2026-08-18T00:00:03Z").state == "SUCCEEDED"
    assert repo.finish_success(attempt_id=attempt.attempt_id, ex5_path=ex5,
                               recorded_at_utc="2026-08-18T00:00:03Z").state == "SUCCEEDED"
