from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3

import pytest
from backend.tests.test_professional_evidence import _receipt

from rtb.campaign.limits import CampaignUsage
from rtb.campaign.staged_optimization_gate import (
    evaluate_funnel_selection_gate,
    evaluate_staged_optimization_gate,
    reconstruct_funnel_selection,
    reconstruct_staged_optimization,
)
from rtb.optimization.config import PromotionPolicyV1
from rtb.orchestrator.staged_optimization import (
    StagedAttemptSelection,
    StagedOptimizationBlocked,
    execute_existing_staged_dispatch,
    resolve_staged_attempt,
    run_funnel_selection,
    run_staged_optimization,
)
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.db import connect
from rtb.storage.evidence import (
    ProfessionalAttemptRepository,
    StagedAttemptAdmissionKind,
    StagedDispatchRecord,
    StagedOptimizationRepository,
)
from rtb.storage.operator_jobs import OperatorJobRepository
from rtb.tester.exploratory import ExploratoryExecutionReceipt, ExploratoryReservation
from rtb.walkforward.professional import TrueWalkForwardCheckpointRepository


@pytest.fixture(autouse=True)
def _professional_evidence_authority():
    authority_patch = pytest.MonkeyPatch()
    authority_patch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    yield
    authority_patch.undo()


def _policy() -> PromotionPolicyV1:
    return PromotionPolicyV1(
        quantum="0.01", normalization_bounds={"p": ("0", "2")},
        plateau_radius="1", plateau_epsilon="100", minimum_neighbours=0,
        shortlist_k=2, minimum_k=2, objective_name="mar-v1",
    )


def _run(conn, calls, *, crash=None, receipt_model=4, decisive_scores=None, full_grid=False,
         decisive_trades=10, decisive_drawdown=1, points=None, profile_plan=None):
    def execute(stage, point, dispatch):
        calls.append((stage, point["p"], dispatch.attempt_ordinal))
        if crash == (stage, point["p"]):
            raise RuntimeError("injected crash after durable claim")
        score = ({0: 9, 1: 8, 2: 7} if stage.startswith("SCREENING")
                 else {0: 1, 1: 5, 2: 3})[point["p"]]
        if decisive_scores is not None and not stage.startswith("SCREENING"):
            score = decisive_scores[point["p"]]
        receipt = _receipt(model=receipt_model)
        reservation = dataclasses.replace(
            receipt.reservation_identity, attempt_nonce=dispatch.dispatch_id[:32]
        )
        receipt = dataclasses.replace(
            receipt, reservation_identity=reservation,
            post_run_evidence=dataclasses.replace(
                receipt.post_run_evidence,
                reservation_sha256=reservation.canonical_sha256(),
            ),
        )
        if stage.startswith("SCREENING"):
            if profile_plan is not None:
                exploration = ExploratoryReservation(
                    "cand-1", dispatch.dispatch_id, dispatch.plan_sha256, "1" * 64,
                    "a" * 64, "b" * 64,
                    json.dumps(point, sort_keys=True, separators=(",", ":")),
                    "EURUSD", "M1", "2025-01-01T00:00:00Z", "2025-02-01T00:00:00Z",
                    "c" * 64,
                )
                receipt = ExploratoryExecutionReceipt(
                    1, exploration, 1, "M1_OHLC", "c" * 64, "c" * 64, "c" * 64,
                    "d" * 64, "e" * 64, "f" * 64, "2026-08-27T00:00:00Z",
                )
            return ({"objective": score, "selectable": True},
                    json.loads(receipt.canonical_json()))
        parameters_json = json.dumps(point, sort_keys=True, separators=(",", ":"))
        professional_ordinal = int(json.loads(dispatch.identity_json)["professional_ordinal"])
        reservation = dataclasses.replace(
            receipt.reservation_identity,
            candidate_id="cand-1", campaign_id="c-1",
            requested_parameters_json=parameters_json,
            requested_window_from_utc="2025-01-01T00:00:00Z",
            requested_window_to_utc="2025-02-01T00:00:00Z",
            attempt_nonce=hashlib.sha256(
                f"cand-1:optimization:{professional_ordinal}".encode()
            ).hexdigest()[:32],
        )
        receipt = dataclasses.replace(
            receipt, reservation_identity=reservation,
            post_run_evidence=dataclasses.replace(
                receipt.post_run_evidence,
                reservation_sha256=reservation.canonical_sha256(),
                effective_parameters_json=parameters_json,
                actual_window_from_utc=reservation.requested_window_from_utc,
                actual_window_to_utc=reservation.requested_window_to_utc,
            ),
        )
        attempts = ProfessionalAttemptRepository(conn)
        attempt = attempts.reserve_durable(
            candidate_id=1, stage="optimization", ordinal=professional_ordinal,
            identity=reservation, dispatched_at_utc="2026-08-14T00:00:00Z",
        )
        claim = hashlib.sha256(f"claim:{attempt.attempt_id}".encode()).hexdigest()
        attempts.claim_execution_durable(
            attempt.attempt_id, claim_token=claim,
            claimed_at_utc="2026-08-14T00:00:01Z",
        )
        attempt = attempts.commit(
            attempt.attempt_id,
            outcome_json=json.dumps(
                {"max_drawdown": decisive_drawdown, "net_profit": score, "status": "completed",
                 "total_trades": decisive_trades}, sort_keys=True, separators=(",", ":"),
            ), verdict="PASS", receipt=receipt,
            committed_at_utc="2026-08-14T00:00:03Z", execution_claim_token=claim,
        )
        return ({"attempt_id": attempt.attempt_id,
                 "attempt_outcome_sha256": hashlib.sha256(
                     (attempt.outcome_json or "").encode()
                 ).hexdigest(),
                 "metrics": {"max_drawdown": decisive_drawdown, "net_profit": score,
                             "total_trades": decisive_trades},
                 "objective": score if score > 0 else None,
                 "receipt_sha256": receipt.canonical_sha256(),
                 "reservation_sha256": reservation.canonical_sha256(),
                 "selectable": score > 0}, json.loads(receipt.canonical_json()))

    return run_staged_optimization(
        StagedOptimizationRepository(conn), candidate_id=1,
        points=points if points is not None else ({"p": 0}, {"p": 1}, {"p": 2}),
        **({"profile_plan": profile_plan} if profile_plan is not None else {}),
        policy=dataclasses.replace(_policy(), shortlist_k=3) if full_grid else _policy(),
        execute=execute, now_fn=lambda: "2026-08-19T00:00:00.000000Z",
        decisive_context={
            "profile_sha256": _receipt().requested_profile_sha256,
            "window_from_utc": "2025-01-01T00:00:00Z",
            "window_to_utc": "2025-02-01T00:00:00Z",
        },
    )


def _db():
    conn = connect()
    campaign = conn.execute(
        "INSERT INTO campaigns (campaign_id,spec_json,limits_json,train_start_utc,"
        "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,"
        "oos_end_utc,state,created_at_utc) VALUES "
        "('c-1','{}','{\"max_candidates\":10,\"max_generations\":10,"
        "\"max_optimization_passes\":1,\"max_campaign_runtime_seconds\":1000,"
        "\"max_parameter_count\":10,\"max_strategy_complexity_score\":10}',"
        "'2025-01-01T00:00:00Z','2025-01-31T00:00:00Z','2025-02-01T00:00:00Z',"
        "'2025-02-01T00:00:00Z','2025-02-02T00:00:00Z','2025-02-03T00:00:00Z',"
        "'ACTIVE','now') "
        "RETURNING id"
    ).fetchone()[0]
    profile = conn.execute(
        "INSERT INTO tester_execution_profiles "
        "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
        "VALUES (2,4,'{}',?,'now') RETURNING id", (_receipt().requested_profile_sha256,),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO campaign_execution_profiles "
        "(campaign_id,profile_id,recorded_at_utc) VALUES (?,?,'now')", (campaign, profile)
    )
    candidate = conn.execute(
        "INSERT INTO candidates (campaign_id,candidate_id,state,params_json,generation,"
        "optimization_passes,parameter_count,complexity_score,created_at_utc) "
        "VALUES (?,'cand-1','IDEA','{}',1,0,1,1,'now') RETURNING id", (campaign,),
    ).fetchone()[0]
    assert candidate == 1
    return conn


def test_exact_dispatch_executes_only_latest_existing_point(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    identity = {
        "minimum_trades": 1, "objective_name": "objective", "parameters": {"p": 0},
        "professional_stage": "optimization", "profile_sha256": "a" * 64,
        "window_from_utc": "2025-01-01T00:00:00Z",
        "window_to_utc": "2025-02-01T00:00:00Z",
    }
    dispatch = StagedDispatchRecord(
        "d" * 64, 1, "p" * 64, "DECISIVE_MODEL4", 0, 1,
        json.dumps(identity), "i" * 64, 1, "now",
    )
    repository = type("Repository", (), {"get_dispatch": lambda self, _: dispatch})()
    exact_calls: list[tuple[str, int]] = []

    def execute(stage, point, selected):
        exact_calls.append((stage, point["p"]))
        return {"objective": 42, "selectable": True}, json.loads(_receipt().canonical_json())

    monkeypatch.setattr(
        "rtb.orchestrator.staged_optimization.resolve_staged_attempt",
        lambda *_args, **_kwargs: StagedAttemptSelection(
            dispatch, None, (), False, StagedAttemptAdmissionKind.CURRENT_LIVE,
        ),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.staged_optimization._execute_point",
        lambda *_args, **kwargs: execute(
            kwargs["stage"], kwargs["parameters"], dispatch,
        )[0] | {"dispatch_id": dispatch.dispatch_id},
    )
    outcome = execute_existing_staged_dispatch(
        repository, candidate_id=1, dispatch_id=dispatch.dispatch_id,
        execute=execute, now_fn=lambda: "later",
    )

    assert outcome["dispatch_id"] == dispatch.dispatch_id
    assert exact_calls == [("DECISIVE_MODEL4", 0)]


def test_exact_dispatch_refuses_nonlatest_or_claimed_attempt() -> None:
    conn = _db()
    with pytest.raises(RuntimeError):
        _run(conn, [], crash=("SCREENING_MODEL1_M1_OHLC", 0))
    dispatch = StagedOptimizationRepository(conn).list_dispatches(1)[0]

    with pytest.raises(StagedOptimizationBlocked, match="decisive|unclaimed"):
        execute_existing_staged_dispatch(
            StagedOptimizationRepository(conn), candidate_id=1,
            dispatch_id=dispatch.dispatch_id,
            execute=lambda *_: ({}, {}), now_fn=lambda: "later",
        )


def _wfo_plan(conn, result) -> None:
    promotion = json.loads(conn.execute(
        "SELECT shortlist_json FROM staged_promotions WHERE candidate_id=1"
    ).fetchone()[0])
    TrueWalkForwardCheckpointRepository(conn).append(
        candidate_id=1, kind="PLAN", fold_index=-1, ordinal=0,
        payload={
            "campaign_id": 1,
            "config": {"mode": "ROLLING", "n_windows": 1, "step_days": 31,
                       "train_days": 31, "validation_days": 1},
            "folds": [{
                "trials": [json.loads(point["parameters_json"])
                           for point in promotion["shortlist"]],
                "window": {"index": 0, "train_from": "2025-01-01",
                           "train_to": "2025-02-01", "validation_from": "2025-02-01",
                           "validation_to": "2025-02-02"},
            }],
            "staged_shortlist_binding": {
                "promotion_sha256": result.promotion_sha256,
                "shortlist": [json.loads(point["parameters_json"])
                              for point in promotion["shortlist"]],
                "staged_plan_sha256": result.plan_sha256,
            },
        }, recorded_at_utc="now",
    )


def _wfo_identity(result, **changes) -> str:
    value = {
        "fold_index": 0, "frozen_point_ordinal": 0, "minimum_trades": 0,
        "objective_name": "net_profit", "parameters": {"p": 0},
        "professional_ordinal": 1, "professional_stage": "wfo-train-0",
        "profile_sha256": _receipt().requested_profile_sha256,
        "promotion_sha256": result.promotion_sha256,
        "stage": "WFO_SELECTION_MODEL4", "window_from": "2025-01-01",
        "window_to": "2025-02-01", "window_from_utc": "2025-01-01T00:00:00Z",
        "window_to_utc": "2025-02-01T00:00:00Z",
    }
    value.update(changes)
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def test_staged_resume_is_zero_spawn_and_model1_never_selects_winner() -> None:
    conn, calls = _db(), []
    result = _run(conn, calls)
    assert result.winner_ordinal == 2
    assert calls == [
        ("SCREENING_MODEL1_M1_OHLC", 0, 1),
        ("SCREENING_MODEL1_M1_OHLC", 1, 1),
        ("SCREENING_MODEL1_M1_OHLC", 2, 1),
        ("DECISIVE_MODEL4", 0, 1), ("DECISIVE_MODEL4", 2, 1),
    ]
    assert sum(row.search_cost_charge for row in
               StagedOptimizationRepository(conn).list_dispatches(1)) == 5
    assert _run(conn, []).canonical_json() == result.canonical_json()


def _abandonment_proof(
    dispatch_id: str, failure_authority: dict[str, str] | None = None,
) -> str:
    proof = {"dispatch_id": dispatch_id, "no_report": True, "process_tree_dead": True}
    if failure_authority is not None:
        proof["failure_authority"] = failure_authority
    return json.dumps(proof, sort_keys=True, separators=(",", ":"))


def test_claimed_uncommitted_abandonment_mints_and_resumes_replacement() -> None:
    conn, calls = _db(), []
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, calls, crash=("SCREENING_MODEL1_M1_OHLC", 1))
    with pytest.raises(StagedOptimizationBlocked, match="audited recovery"):
        _run(conn, calls)
    assert calls == [("SCREENING_MODEL1_M1_OHLC", 0, 1),
                     ("SCREENING_MODEL1_M1_OHLC", 1, 1)]
    repo = StagedOptimizationRepository(conn)
    stuck = repo.list_dispatches(1)[1]
    with pytest.raises(ValueError, match="bare staged abandonment"):
        repo.abandon(stuck.dispatch_id, '{"process_tree_dead":true}', "now")
    replacement = repo.abandon_and_replace(
        stuck.dispatch_id, _abandonment_proof(stuck.dispatch_id), "later",
    )
    assert replacement.attempt_ordinal == 2
    assert replacement.dispatch_id != stuck.dispatch_id
    assert repo.replacement_for(stuck.dispatch_id) == replacement.dispatch_id
    assert repo.abandon_and_replace(
        stuck.dispatch_id, _abandonment_proof(stuck.dispatch_id), "much-later",
    ) == replacement
    assert conn.execute(
        "SELECT COUNT(*) FROM staged_attempt_recoveries WHERE dispatch_id=?",
        (stuck.dispatch_id,),
    ).fetchone()[0] == 1
    result = _run(conn, calls)
    assert result.winner_ordinal == 2
    assert ("SCREENING_MODEL1_M1_OHLC", 1, 2) in calls
    assert conn.execute(
        "SELECT COUNT(*) FROM staged_attempt_claims WHERE dispatch_id=?",
        (stuck.dispatch_id,),
    ).fetchone()[0] == 1
    assert sum(row.search_cost_charge for row in repo.list_dispatches(1)) == 6
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 0


def test_signed_v2_abandonment_binds_exact_failure_authority() -> None:
    conn = _db()
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("SCREENING_MODEL1_M1_OHLC", 0))
    repo = StagedOptimizationRepository(conn)
    stuck = repo.list_dispatches(1)[0]
    authority = {"kind": "staged_execution_job", "job_id": "job-1",
                 "intent_sha256": "a" * 64, "request_public_id": stuck.dispatch_id}
    replacement = repo.abandon_and_replace(
        stuck.dispatch_id, _abandonment_proof(stuck.dispatch_id, authority), "later",
    )
    assert repo.replacement_for(stuck.dispatch_id) == replacement.dispatch_id


def _failed_drive_authority(conn, dispatch_id: str, *, canonical_recovery: bool) -> dict[str, str]:
    claimed_at = conn.execute(
        "SELECT claimed_at_utc FROM staged_attempt_claims WHERE dispatch_id=?", (dispatch_id,)
    ).fetchone()[0]
    jobs = OperatorJobRepository(conn)
    original = jobs.create(
        kind="drive", candidate_public_id="cand-1", campaign_public_id="c-1",
        terminal_id="research_01", arguments=("python",), action="drive",
        intent_sha256="a" * 64, deadline_at_utc="2099-01-01T00:00:00Z",
    )
    jobs.mark_running(
        original.id, pid=1, process_started_at_utc=claimed_at,
        executable="python", fingerprint="a" * 64,
    )
    jobs.finish(original.id, state="failed", exit_code=1, stdout="", stderr="")
    if canonical_recovery:
        job, _recovery, _created = jobs.recover_failed_drive(original.id, owner_absent=True)
    else:
        job = jobs.create(
            kind="drive", candidate_public_id="cand-1", campaign_public_id="c-1",
            terminal_id="research_01", arguments=("python",), action="drive_recovery",
            intent_sha256="a" * 64, deadline_at_utc="2099-01-01T00:00:00Z",
        )
    jobs.mark_running(
        job.id, pid=2, process_started_at_utc=claimed_at,
        executable="python", fingerprint="b" * 64,
    )
    jobs.finish(job.id, state="failed", exit_code=1, stdout="", stderr="")
    return {
        "kind": "failed_drive_job", "job_id": job.id,
        "intent_sha256": "a" * 64, "request_public_id": dispatch_id,
    }


@pytest.mark.parametrize("canonical_recovery", [True, False])
def test_persistence_accepts_only_canonical_failed_drive_recovery_authority(
    canonical_recovery: bool,
) -> None:
    conn = _db()
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("SCREENING_MODEL1_M1_OHLC", 0))
    repo = StagedOptimizationRepository(conn)
    stuck = repo.list_dispatches(1)[0]
    authority = _failed_drive_authority(
        conn, stuck.dispatch_id, canonical_recovery=canonical_recovery,
    )

    if canonical_recovery:
        replacement = repo.abandon_and_replace(
            stuck.dispatch_id, _abandonment_proof(stuck.dispatch_id, authority), "later",
        )
        assert repo.replacement_for(stuck.dispatch_id) == replacement.dispatch_id
    else:
        with pytest.raises(ValueError, match="failure authority"):
            repo.abandon_and_replace(
                stuck.dispatch_id, _abandonment_proof(stuck.dispatch_id, authority), "later",
            )
        assert repo.replacement_for(stuck.dispatch_id) is None


@pytest.mark.parametrize(
    "authority",
    [
        {"kind": "staged_execution_job", "job_id": "job-1",
         "intent_sha256": "a" * 64, "request_public_id": "wrong"},
        {"kind": "staged_execution_job", "job_id": "job-1",
         "intent_sha256": "not-a-hash", "request_public_id": "PLACEHOLDER"},
    ],
)
def test_signed_v2_abandonment_rejects_dispatch_mismatch_or_malformed_hash(
    authority: dict[str, str],
) -> None:
    conn = _db()
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("SCREENING_MODEL1_M1_OHLC", 0))
    repo = StagedOptimizationRepository(conn)
    stuck = repo.list_dispatches(1)[0]
    authority["request_public_id"] = authority["request_public_id"].replace(
        "PLACEHOLDER", stuck.dispatch_id
    )
    with pytest.raises(ValueError, match="failure authority"):
        repo.abandon_and_replace(
            stuck.dispatch_id, _abandonment_proof(stuck.dispatch_id, authority), "later",
        )


def test_signed_v2_legacy_authority_refuses_post_migration_claim_without_mutation() -> None:
    conn = _db()
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("SCREENING_MODEL1_M1_OHLC", 0))
    repo = StagedOptimizationRepository(conn)
    stuck = repo.list_dispatches(1)[0]
    conn.execute("DROP TRIGGER staged_claims_no_update")
    conn.execute(
        "UPDATE staged_attempt_claims SET claimed_at_utc='2099-01-01T00:00:00Z' "
        "WHERE dispatch_id=?",
        (stuck.dispatch_id,),
    )
    claim = conn.execute(
        "SELECT claimed_at_utc FROM staged_attempt_claims WHERE dispatch_id=?",
        (stuck.dispatch_id,),
    ).fetchone()[0]
    migration = conn.execute(
        "SELECT applied_at_utc FROM schema_migrations WHERE version=48"
    ).fetchone()[0]
    authority = {
        "kind": "pre_schema_48_offline", "migration_applied_at_utc": migration,
        "reboot_at_utc": "2100-01-01T00:00:00Z", "staged_claimed_at_utc": claim,
    }

    with pytest.raises(ValueError, match="failure authority"):
        repo.abandon_and_replace(
            stuck.dispatch_id, _abandonment_proof(stuck.dispatch_id, authority), "later",
        )

    assert repo.list_dispatches(1) == (stuck,)
    assert conn.execute("SELECT COUNT(*) FROM staged_attempt_recoveries").fetchone()[0] == 0


def test_signed_v2_legacy_authority_binds_persisted_recovery_context() -> None:
    conn = _db()
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("SCREENING_MODEL1_M1_OHLC", 0))
    repo = StagedOptimizationRepository(conn)
    stuck = repo.list_dispatches(1)[0]
    claim = conn.execute(
        "SELECT claimed_at_utc FROM staged_attempt_claims WHERE dispatch_id=?",
        (stuck.dispatch_id,),
    ).fetchone()[0]
    migration = conn.execute(
        "SELECT applied_at_utc FROM schema_migrations WHERE version=48"
    ).fetchone()[0]
    authority = {
        "kind": "pre_schema_48_offline", "migration_applied_at_utc": migration,
        "reboot_at_utc": "2099-01-01T00:00:00Z", "staged_claimed_at_utc": claim,
    }
    malformed = dict(authority, staged_claimed_at_utc="2000-01-01T00:00:00Z")
    with pytest.raises(ValueError, match="failure authority"):
        repo.abandon_and_replace(
            stuck.dispatch_id, _abandonment_proof(stuck.dispatch_id, malformed), "later",
        )
    replacement = repo.abandon_and_replace(
        stuck.dispatch_id, _abandonment_proof(stuck.dispatch_id, authority), "later",
    )
    assert repo.replacement_for(stuck.dispatch_id) == replacement.dispatch_id


def test_shared_attempt_selection_rejects_broken_or_claimed_replacement() -> None:
    conn, calls = _db(), []
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, calls, crash=("SCREENING_MODEL1_M1_OHLC", 0))
    repo = StagedOptimizationRepository(conn)
    original = repo.list_dispatches(1)[0]
    replacement = repo.abandon_and_replace(
        original.dispatch_id, _abandonment_proof(original.dispatch_id), "later",
    )
    repo.claim(replacement.dispatch_id, "f" * 64, '{"owner":"replacement"}', "later")
    selection = resolve_staged_attempt(
        repo, candidate_id=1, stage=original.stage, ordinal=original.point_ordinal,
    )
    assert selection.dispatch == replacement
    assert selection.claimed_uncommitted is True
    with pytest.raises(StagedOptimizationBlocked, match="audited recovery"):
        _run(conn, calls)

    broken_conn, broken_calls = _db(), []
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(broken_conn, broken_calls, crash=("SCREENING_MODEL1_M1_OHLC", 0))
    broken_repo = StagedOptimizationRepository(broken_conn)
    first = broken_repo.list_dispatches(1)[0]
    identity = json.loads(first.identity_json)
    identity["attempt_ordinal"] = 2
    broken_repo.dispatch(
        1, first.plan_sha256, first.stage, first.point_ordinal, 2,
        json.dumps(identity, sort_keys=True, separators=(",", ":")), "later",
    )
    with pytest.raises(StagedOptimizationBlocked, match="lineage is incomplete"):
        resolve_staged_attempt(
            broken_repo, candidate_id=1, stage=first.stage,
            ordinal=first.point_ordinal,
        )

    outcome_conn, outcome_calls = _db(), []
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(outcome_conn, outcome_calls, crash=("SCREENING_MODEL1_M1_OHLC", 0))
    outcome_repo = StagedOptimizationRepository(outcome_conn)
    failed = outcome_repo.list_dispatches(1)[0]
    outcome_repo.commit_outcome(
        failed.dispatch_id, "INCONCLUSIVE", '{"reason":"no-result"}', "later",
    )
    with pytest.raises(StagedOptimizationBlocked, match="did not produce PASS"):
        resolve_staged_attempt(
            outcome_repo, candidate_id=1, stage=failed.stage,
            ordinal=failed.point_ordinal,
        )


@pytest.mark.parametrize(
    "proof",
    [
        "{}",
        '{"dispatch_id":"wrong","no_report":true,"process_tree_dead":true}',
        '{"dispatch_id":"PLACEHOLDER","no_report":1,"process_tree_dead":true}',
        '{"dispatch_id":"PLACEHOLDER","no_report":true,"process_tree_dead":false}',
        '{"dispatch_id":"PLACEHOLDER","extra":true,"no_report":true,'
        '"process_tree_dead":true}',
        '{"dispatch_id":"PLACEHOLDER","failure_authority":{},"no_report":true,'
        '"process_tree_dead":true}',
    ],
)
def test_staged_abandonment_requires_exact_canonical_proof(proof: str) -> None:
    conn, calls = _db(), []
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, calls, crash=("SCREENING_MODEL1_M1_OHLC", 0))
    stuck = StagedOptimizationRepository(conn).list_dispatches(1)[0]
    proof = proof.replace("PLACEHOLDER", stuck.dispatch_id)
    with pytest.raises(ValueError, match="death and no-report proof|failure authority"):
        StagedOptimizationRepository(conn).abandon_and_replace(stuck.dispatch_id, proof, "now")


def test_staged_abandonment_rolls_back_replacement_when_recovery_insert_fails() -> None:
    conn, calls = _db(), []
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, calls, crash=("SCREENING_MODEL1_M1_OHLC", 0))
    repo = StagedOptimizationRepository(conn)
    stuck = repo.list_dispatches(1)[0]
    conn.execute(
        "CREATE TRIGGER reject_abandonment BEFORE INSERT ON staged_attempt_recoveries "
        "BEGIN SELECT RAISE(ABORT,'injected recovery failure'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="injected recovery failure"):
        repo.abandon_and_replace(
            stuck.dispatch_id, _abandonment_proof(stuck.dispatch_id), "now",
        )
    assert repo.list_dispatches(1) == (stuck,)
    assert repo.replacement_for(stuck.dispatch_id) is None


def test_staged_abandonment_refuses_existing_outcome_or_later_attempt() -> None:
    conn, calls = _db(), []
    _run(conn, calls)
    repo = StagedOptimizationRepository(conn)
    completed = repo.list_dispatches(1)[0]
    with pytest.raises(ValueError, match="already recovered"):
        repo.abandon_and_replace(
            completed.dispatch_id, _abandonment_proof(completed.dispatch_id), "now",
        )

    outcome_conn, outcome_calls = _db(), []
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(outcome_conn, outcome_calls, crash=("SCREENING_MODEL1_M1_OHLC", 0))
    outcome_repo = StagedOptimizationRepository(outcome_conn)
    with_outcome = outcome_repo.list_dispatches(1)[0]
    outcome_repo.commit_outcome(
        with_outcome.dispatch_id, "INCONCLUSIVE", '{"reason":"no-result"}', "later",
    )
    with pytest.raises(ValueError, match="claimed-uncommitted"):
        outcome_repo.abandon_and_replace(
            with_outcome.dispatch_id, _abandonment_proof(with_outcome.dispatch_id), "now",
        )

    latest_conn, latest_calls = _db(), []
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(latest_conn, latest_calls, crash=("SCREENING_MODEL1_M1_OHLC", 0))
    latest_repo = StagedOptimizationRepository(latest_conn)
    first = latest_repo.list_dispatches(1)[0]
    identity = json.loads(first.identity_json)
    identity["attempt_ordinal"] = 2
    later = latest_repo.dispatch(
        1, first.plan_sha256, first.stage, first.point_ordinal, 2,
        json.dumps(identity, sort_keys=True, separators=(",", ":")), "later",
    )
    latest_repo.claim(later.dispatch_id, "f" * 64, '{"owner":"later"}', "later")
    with pytest.raises(ValueError, match="latest attempt"):
        latest_repo.abandon_and_replace(
            first.dispatch_id, _abandonment_proof(first.dispatch_id), "now",
        )


def test_staged_abandonment_recovery_authentication_fails_closed() -> None:
    conn, calls = _db(), []
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, calls, crash=("SCREENING_MODEL1_M1_OHLC", 0))
    repo = StagedOptimizationRepository(conn)
    stuck = repo.list_dispatches(1)[0]
    repo.abandon_and_replace(stuck.dispatch_id, _abandonment_proof(stuck.dispatch_id), "now")
    conn.execute("DROP TRIGGER staged_recoveries_no_update")
    conn.execute(
        "UPDATE staged_attempt_recoveries SET payload_json='{}' WHERE dispatch_id=?",
        (stuck.dispatch_id,),
    )
    with pytest.raises(ValueError, match="not authentic|malformed"):
        repo.replacement_for(stuck.dispatch_id)


def test_staged_abandonment_refuses_unclaimed_or_professionally_started_attempt() -> None:
    conn, calls = _db(), []
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, calls, crash=("SCREENING_MODEL1_M1_OHLC", 0))
    repo = StagedOptimizationRepository(conn)
    first = repo.list_dispatches(1)[0]
    identity = json.loads(first.identity_json)
    identity["attempt_ordinal"] = 2
    unclaimed = repo.dispatch(
        1, first.plan_sha256, first.stage, first.point_ordinal, 2,
        json.dumps(identity, sort_keys=True, separators=(",", ":")), "later",
    )
    with pytest.raises(ValueError, match="claimed-uncommitted"):
        repo.abandon_and_replace(
            unclaimed.dispatch_id, _abandonment_proof(unclaimed.dispatch_id), "now",
        )

    professional_conn, professional_calls = _db(), []
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(professional_conn, professional_calls, crash=("DECISIVE_MODEL4", 0))
    professional_repo = StagedOptimizationRepository(professional_conn)
    decisive = next(
        row for row in professional_repo.list_dispatches(1)
        if row.stage == "DECISIVE_MODEL4" and row.point_ordinal == 0
    )
    reservation = dataclasses.replace(
        _receipt().reservation_identity,
        candidate_id="cand-1", campaign_id="c-1",
        requested_parameters_json='{"p":0}',
        requested_window_from_utc="2025-01-01T00:00:00Z",
        requested_window_to_utc="2025-02-01T00:00:00Z",
    )
    attempts = ProfessionalAttemptRepository(professional_conn)
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=1,
        identity=reservation, dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    attempts.claim_execution_durable(
        attempt.attempt_id, claim_token="e" * 64, claimed_at_utc="2026-08-14T00:00:01Z",
    )
    replacement = professional_repo.abandon_and_replace(
        decisive.dispatch_id, _abandonment_proof(decisive.dispatch_id), "later",
    )
    assert json.loads(replacement.identity_json)["professional_ordinal"] == 4
    assert attempts.get(attempt.attempt_id).state == "DISPATCHED"


def test_claimed_decisive_without_exact_committed_attempt_refuses_redispatch() -> None:
    conn, calls = _db(), []
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, calls, crash=("DECISIVE_MODEL4", 0))
    before = list(calls)
    with pytest.raises(StagedOptimizationBlocked, match="absent or ambiguous"):
        _run(conn, calls)
    assert calls == before


def _claimed_decisive(conn):
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("DECISIVE_MODEL4", 0))
    return next(
        row for row in StagedOptimizationRepository(conn).list_dispatches(1)
        if row.stage == "DECISIVE_MODEL4" and row.point_ordinal == 0
    )


def _reserve_ranking_attempt(conn, dispatch, *, parameters='{"p":0}', claim=False,
                             commit=False):
    identity = json.loads(dispatch.identity_json)
    ordinal = int(identity["professional_ordinal"])
    base = _receipt()
    reservation = dataclasses.replace(
        base.reservation_identity, candidate_id="cand-1", campaign_id="c-1",
        requested_parameters_json=parameters,
        requested_window_from_utc=identity["window_from_utc"],
        requested_window_to_utc=identity["window_to_utc"],
        requested_profile_sha256=identity["profile_sha256"],
        attempt_nonce=hashlib.sha256(
            f"cand-1:optimization:{ordinal}".encode()
        ).hexdigest()[:32],
    )
    receipt = dataclasses.replace(
        base, reservation_identity=reservation,
        post_run_evidence=dataclasses.replace(
            base.post_run_evidence,
            reservation_sha256=reservation.canonical_sha256(),
            effective_parameters_json=parameters,
            actual_window_from_utc=reservation.requested_window_from_utc,
            actual_window_to_utc=reservation.requested_window_to_utc,
        ),
    )
    attempts = ProfessionalAttemptRepository(conn)
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=ordinal,
        identity=reservation, dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    if claim or commit:
        token = hashlib.sha256(f"claim:{attempt.attempt_id}".encode()).hexdigest()
        attempts.claim_execution_durable(
            attempt.attempt_id, claim_token=token,
            claimed_at_utc="2026-08-14T00:00:01Z",
        )
    if commit:
        attempts.commit(
            attempt.attempt_id,
            outcome_json='{"max_drawdown":1,"net_profit":5,"status":"completed",'
                         '"total_trades":10}',
            verdict="PASS", receipt=receipt,
            committed_at_utc="2026-08-14T00:00:03Z",
            execution_claim_token=token,
        )
    return attempt


def test_shared_admission_classifies_all_professional_attempt_states() -> None:
    absent_conn = _db()
    absent = _claimed_decisive(absent_conn)
    assert StagedOptimizationRepository(absent_conn).classify_attempt_admission(
        absent.dispatch_id
    ).kind == StagedAttemptAdmissionKind.ABSENT_OR_AMBIGUOUS

    incomplete_conn = _db()
    incomplete = _claimed_decisive(incomplete_conn)
    _reserve_ranking_attempt(incomplete_conn, incomplete, claim=True)
    admission = StagedOptimizationRepository(incomplete_conn).classify_attempt_admission(
        incomplete.dispatch_id
    )
    assert admission.kind == StagedAttemptAdmissionKind.INCOMPLETE_CLAIMED
    with pytest.raises(ValueError, match="audited recovery"):
        StagedOptimizationRepository(incomplete_conn).recover_committed_ranking(
            incomplete.dispatch_id, "now",
        )

    live_conn = _db()
    live = _claimed_decisive(live_conn)
    _reserve_ranking_attempt(live_conn, live)
    assert StagedOptimizationRepository(live_conn).classify_attempt_admission(
        live.dispatch_id
    ).kind == StagedAttemptAdmissionKind.CURRENT_LIVE

    committed_conn = _db()
    committed = _claimed_decisive(committed_conn)
    _reserve_ranking_attempt(committed_conn, committed, commit=True)
    assert StagedOptimizationRepository(committed_conn).classify_attempt_admission(
        committed.dispatch_id
    ).kind == StagedAttemptAdmissionKind.COMMITTED_PASS

    foreign_conn = _db()
    foreign = _claimed_decisive(foreign_conn)
    _reserve_ranking_attempt(foreign_conn, foreign, parameters='{"p":99}', claim=True)
    assert StagedOptimizationRepository(foreign_conn).classify_attempt_admission(
        foreign.dispatch_id
    ).kind == StagedAttemptAdmissionKind.FOREIGN_IDENTITY


def test_current_unclaimed_professional_attempt_resumes_without_recovery() -> None:
    conn, calls = _db(), []
    original = _claimed_decisive(conn)
    repo = StagedOptimizationRepository(conn)
    _reserve_ranking_attempt(conn, original, claim=True)
    replacement = repo.abandon_and_replace(
        original.dispatch_id, _abandonment_proof(original.dispatch_id), "2026-08-14T00:00:00Z",
    )
    repo.claim(replacement.dispatch_id, "f" * 64, '{"owner":"resume"}', "later")
    _reserve_ranking_attempt(conn, replacement)

    result = _run(conn, calls)

    assert result.winner_ordinal == 2
    assert repo.outcome(replacement.dispatch_id)[0] == "PASS"
    assert ProfessionalAttemptRepository(conn).ledger(
        candidate_id=1, stage="optimization",
    ).attempts[-1].state == "COMMITTED"


def test_multiple_recoveries_derive_latest_ordinal_from_authenticated_lineage() -> None:
    conn = _db()
    repo = StagedOptimizationRepository(conn)
    first = _claimed_decisive(conn)
    _reserve_ranking_attempt(conn, first, claim=True)
    second = repo.abandon_and_replace(
        first.dispatch_id, _abandonment_proof(first.dispatch_id), "later-1",
    )
    repo.claim(second.dispatch_id, "a" * 64, '{"owner":"second"}', "later-2")
    _reserve_ranking_attempt(conn, second, claim=True)
    third = repo.abandon_and_replace(
        second.dispatch_id, _abandonment_proof(second.dispatch_id), "later-3",
    )

    selection = resolve_staged_attempt(
        repo, candidate_id=1, stage=third.stage, ordinal=third.point_ordinal,
    )

    assert len(selection.recovered_predecessors) == 2
    assert third.attempt_ordinal == 3
    assert json.loads(third.identity_json)["professional_ordinal"] == 7
    assert selection.admission == StagedAttemptAdmissionKind.CURRENT_LIVE


def test_response_before_outcome_crash_recovers_seal_without_redispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn, calls = _db(), []
    original = StagedOptimizationRepository.commit_outcome
    raised = False

    def crash_before_commit(self, *args, **kwargs):
        nonlocal raised
        if not raised:
            raised = True
            raise RuntimeError("crash after response seal before outcome")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(StagedOptimizationRepository, "commit_outcome", crash_before_commit)
    with pytest.raises(RuntimeError, match="after response seal"):
        _run(conn, calls)
    monkeypatch.undo()
    before = list(calls)
    _run(conn, calls)
    assert calls[: len(before)] == before
    assert calls.count(before[-1]) == 1


@pytest.mark.parametrize("losing", [False, True])
def test_professional_commit_before_seal_recovers_without_decisive_redispatch(
    monkeypatch: pytest.MonkeyPatch,
    losing: bool,
) -> None:
    conn, calls = _db(), []
    scores = {0: -2, 1: -3, 2: 5} if losing else None
    original = StagedOptimizationRepository.append_sealed
    raised = False

    def crash_before_seal(self, dispatch_id, *args, **kwargs):
        nonlocal raised
        dispatch = self.get_dispatch(dispatch_id)
        if dispatch is not None and dispatch.stage == "DECISIVE_MODEL4" and not raised:
            raised = True
            raise RuntimeError("crash after professional commit before staged seal")
        return original(self, dispatch_id, *args, **kwargs)

    monkeypatch.setattr(StagedOptimizationRepository, "append_sealed", crash_before_seal)
    with pytest.raises(RuntimeError, match="before staged seal"):
        _run(conn, calls, decisive_scores=scores)
    assert conn.execute(
        "SELECT count(*) FROM professional_stage_attempts "
        "WHERE stage='optimization' AND state='COMMITTED' AND verdict='PASS'"
    ).fetchone() == (1,)
    monkeypatch.setattr(StagedOptimizationRepository, "append_sealed", original)
    before = list(calls)
    _run(conn, calls, decisive_scores=scores)
    assert calls[: len(before)] == before
    assert calls.count(before[-1]) == 1


@pytest.mark.parametrize("substitution", ["identity", "ordinal", "point"])
def test_typed_dispatch_read_refuses_self_consistent_authority_substitution(
    substitution: str,
) -> None:
    conn = _db()
    repo = StagedOptimizationRepository(conn)
    points = ['{"p":0}', '{"p":1}']
    plan_json = json.dumps(
        {"candidate_id": 1, "decisive_context": {}, "points": points,
         "promotion_policy": json.loads(_policy().canonical_json()), "schema_version": 2},
        sort_keys=True, separators=(",", ":"),
    )
    plan = repo.append_plan(1, plan_json, "now")
    dispatch = repo.dispatch(
        1, plan.plan_sha256, "SCREENING_MODEL1_M1_OHLC", 0, 1,
        '{"parameters":{"p":0},"stage":"SCREENING_MODEL1_M1_OHLC"}', "now",
    )
    identity = json.loads(dispatch.identity_json)
    point_ordinal = dispatch.point_ordinal
    if substitution == "identity":
        identity["candidate_id"] = 999
    elif substitution == "ordinal":
        identity["point_ordinal"] = point_ordinal = 1
    else:
        identity["parameters"] = {"p": 999}
    identity_json = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    identity_sha = hashlib.sha256(identity_json.encode()).hexdigest()
    basis = json.dumps(
        {"attempt_ordinal": 1, "candidate_id": 1, "identity_sha256": identity_sha,
         "plan_sha256": plan.plan_sha256, "point_ordinal": point_ordinal,
         "stage": "SCREENING_MODEL1_M1_OHLC"},
        sort_keys=True, separators=(",", ":"),
    )
    conn.execute("DROP TRIGGER staged_dispatches_no_update")
    conn.execute(
        "UPDATE staged_attempt_dispatches SET dispatch_id=?,identity_json=?,"
        "identity_sha256=?,point_ordinal=? WHERE dispatch_id=?",
        (hashlib.sha256(basis.encode()).hexdigest(), identity_json, identity_sha,
         point_ordinal, dispatch.dispatch_id),
    )
    with pytest.raises(ValueError, match="authority|parameters"):
        repo.list_dispatches(1)


@pytest.mark.parametrize("recovery", ["valid", "foreign", "ambiguous"])
def test_wfo_committed_attempt_recovery_is_exact_and_zero_callback(recovery: str) -> None:
    conn = _db()
    result = _run(conn, [])
    _wfo_plan(conn, result)
    repo = StagedOptimizationRepository(conn)
    dispatch = repo.dispatch(
        1, result.plan_sha256, "WFO_SELECTION_MODEL4", 0, 1,
        _wfo_identity(result), "now",
    )
    repo.claim(dispatch.dispatch_id, "c" * 64, '{"owner":"test"}', "now")
    base = _receipt()
    parameters_json = '{"p":99}' if recovery == "foreign" else '{"p":0}'
    reservation = dataclasses.replace(
        base.reservation_identity,
        candidate_id="cand-1", campaign_id="c-1",
        requested_parameters_json=parameters_json,
        requested_window_from_utc="2025-01-01T00:00:00Z",
        requested_window_to_utc="2025-02-01T00:00:00Z",
        attempt_nonce=hashlib.sha256(b"cand-1:wfo-train-0:1").hexdigest()[:32],
    )
    receipt = dataclasses.replace(
        base, reservation_identity=reservation,
        post_run_evidence=dataclasses.replace(
            base.post_run_evidence,
            reservation_sha256=reservation.canonical_sha256(),
            effective_parameters_json=parameters_json,
            actual_window_from_utc=reservation.requested_window_from_utc,
            actual_window_to_utc=reservation.requested_window_to_utc,
        ),
    )
    attempts = ProfessionalAttemptRepository(conn)
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="wfo-train-0", ordinal=1, identity=reservation,
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    claim = hashlib.sha256(f"claim:{attempt.attempt_id}".encode()).hexdigest()
    attempts.claim_execution_durable(
        attempt.attempt_id, claim_token=claim, claimed_at_utc="2026-08-14T00:00:01Z",
    )
    attempts.commit(
        attempt.attempt_id,
        outcome_json='{"max_drawdown":2,"net_profit":6,"status":"completed",'
                     '"total_trades":4}',
        verdict="PASS", receipt=receipt, committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token=claim,
    )
    if recovery == "ambiguous":
        other_reservation = dataclasses.replace(
            reservation, requested_parameters_json='{"p":99}', attempt_nonce="d" * 32,
        )
        other_receipt = dataclasses.replace(
            receipt, reservation_identity=other_reservation,
            post_run_evidence=dataclasses.replace(
                receipt.post_run_evidence,
                reservation_sha256=other_reservation.canonical_sha256(),
                effective_parameters_json='{"p":99}',
            ),
        )
        with pytest.raises(sqlite3.IntegrityError, match="write-once|UNIQUE"):
            attempts.reserve_durable(
                candidate_id=1, stage="wfo-train-0", ordinal=1,
                identity=other_reservation, dispatched_at_utc="2026-08-14T00:00:04Z",
            )
        assert other_receipt is not None
        return
    external_calls = 0
    if recovery == "foreign":
        with pytest.raises(ValueError, match="foreign"):
            repo.recover_committed_ranking(dispatch.dispatch_id, "now")
        assert external_calls == 0
        return
    recovered = repo.recover_committed_ranking(dispatch.dispatch_id, "now")
    assert recovered is not None and external_calls == 0
    repo.commit_outcome(
        dispatch.dispatch_id, "PASS", recovered[0], "now", receipt_json=recovered[1],
    )
    payload = repo.require_authenticated_ranking(
        dispatch, objective_name="net_profit", minimum_trades=0,
    )
    assert payload["objective"] == 6.0


@pytest.mark.parametrize(
    ("mutation", "point_ordinal"),
    [
        ({"frozen_point_ordinal": 1, "parameters": {"p": 1}}, 0),
        ({"promotion_sha256": "f" * 64}, 0),
        ({"fold_index": 1, "professional_stage": "wfo-train-1"}, 0),
        ({"window_from": "2025-01-02", "window_from_utc": "2025-01-02T00:00:00Z"}, 0),
        ({"profile_sha256": "e" * 64}, 0),
        ({"professional_ordinal": 2}, 0),
        ({}, 1),
    ],
    ids=["non-shortlisted", "promotion", "fold", "window", "profile",
         "professional-ordinal", "search-ordinal"],
)
def test_wfo_dispatch_requires_exact_frozen_promotion_identity(
    mutation: dict[str, object], point_ordinal: int,
) -> None:
    conn = _db()
    result = _run(conn, [])
    _wfo_plan(conn, result)
    repo = StagedOptimizationRepository(conn)
    with pytest.raises(ValueError, match="WFO|promotion|shortlist|authority"):
        repo.dispatch(
            1, result.plan_sha256, "WFO_SELECTION_MODEL4", point_ordinal, 1,
            _wfo_identity(result, **mutation), "now",
        )
    assert conn.execute(
        "SELECT count(*) FROM staged_attempt_dispatches "
        "WHERE stage='WFO_SELECTION_MODEL4'"
    ).fetchone() == (0,)


def test_wfo_dispatch_accepts_exact_frozen_promotion_identity() -> None:
    conn = _db()
    result = _run(conn, [])
    _wfo_plan(conn, result)
    dispatch = StagedOptimizationRepository(conn).dispatch(
        1, result.plan_sha256, "WFO_SELECTION_MODEL4", 0, 1,
        _wfo_identity(result), "now",
    )
    assert dispatch.point_ordinal == 0


def test_response_seal_substitution_is_refused_without_redispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn, calls = _db(), []
    original = StagedOptimizationRepository.commit_outcome

    def crash_before_commit(self, *args, **kwargs):
        raise RuntimeError("crash after response seal before outcome")

    monkeypatch.setattr(StagedOptimizationRepository, "commit_outcome", crash_before_commit)
    with pytest.raises(RuntimeError, match="after response seal"):
        _run(conn, calls)
    monkeypatch.setattr(StagedOptimizationRepository, "commit_outcome", original)
    dispatch_id, payload_json = conn.execute(
        "SELECT dispatch_id,payload_json FROM staged_attempt_recoveries"
    ).fetchone()
    payload = json.loads(payload_json)
    payload["outcome_json"] = '{"objective":999,"selectable":true}'
    tampered = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    conn.execute("DROP TRIGGER staged_recoveries_no_update")
    conn.execute(
        "UPDATE staged_attempt_recoveries SET payload_json=?,payload_sha256=? "
        "WHERE dispatch_id=?",
        (tampered, hashlib.sha256(tampered.encode()).hexdigest(), dispatch_id),
    )
    before = list(calls)
    with pytest.raises(ValueError, match="not authentic"):
        _run(conn, calls)
    assert calls == before


def test_gate_refuses_self_consistent_decisive_metric_or_receipt_substitution() -> None:
    for substitute_receipt in (False, True):
        conn = _db()
        _run(conn, [])
        dispatch = next(
            row for row in StagedOptimizationRepository(conn).list_dispatches(1)
            if row.stage == "DECISIVE_MODEL4" and row.point_ordinal == 0
        )
        status, outcome_json, receipt_json = StagedOptimizationRepository(conn).outcome(
            dispatch.dispatch_id
        )
        assert status == "PASS" and receipt_json is not None
        if substitute_receipt:
            receipt = _receipt()
            receipt = dataclasses.replace(
                receipt,
                report_sha256="f" * 64,
                post_run_evidence=dataclasses.replace(
                    receipt.post_run_evidence, report_sha256="f" * 64,
                ),
            )
            receipt_json = receipt.canonical_json()
        else:
            payload = json.loads(outcome_json)
            payload["objective"] = 999
            outcome_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        conn.execute("DROP TRIGGER staged_outcomes_no_update")
        conn.execute(
            "UPDATE staged_attempt_outcomes SET outcome_json=?,outcome_sha256=?,"
            "receipt_json=?,receipt_sha256=? WHERE dispatch_id=?",
            (outcome_json, hashlib.sha256(outcome_json.encode()).hexdigest(), receipt_json,
             hashlib.sha256(receipt_json.encode()).hexdigest(), dispatch.dispatch_id),
        )
        with pytest.raises(ValueError, match="authenticated|binding|objective"):
            _run(conn, [])


@pytest.mark.parametrize(
    "branch, expected_attempts",
    (("screening_only", 3), ("decisive_pending", 5), ("complete", 5)),
)
def test_storage_safe_lineage_keeps_the_full_spent_dispatch_projection(
    branch: str, expected_attempts: int,
) -> None:
    """Root absence or a pending decisive row cannot erase spent staged attempts."""
    conn = _db()
    if branch == "screening_only":
        _funnel_grid(conn, [], (0, 1, 2))
    elif branch == "decisive_pending":
        with pytest.raises(RuntimeError, match="injected crash"):
            _run(conn, [], crash=("DECISIVE_MODEL4", 2))
    else:
        _run(conn, [])
    repository = StagedOptimizationRepository(conn)

    storage_safe = repository.lineage_snapshot_storage_safe(1)
    full = repository.lineage_snapshot(1)

    assert storage_safe is not None
    assert storage_safe["selection_total"] == expected_attempts
    assert len(storage_safe["attempts"]) == expected_attempts
    assert full == storage_safe


def test_storage_safe_lineage_keeps_later_attempts_after_an_invalid_receipt() -> None:
    """Receipt validation is per dispatch; a corrupt row cannot truncate the ledger."""
    conn = _db()
    _run(conn, [])
    repository = StagedOptimizationRepository(conn)
    dispatches = repository.list_dispatches(1)
    conn.execute("DROP TRIGGER staged_outcomes_no_update")
    conn.execute(
        "UPDATE staged_attempt_outcomes SET receipt_json='{}' WHERE dispatch_id=?",
        (dispatches[0].dispatch_id,),
    )

    storage_safe = repository.lineage_snapshot_storage_safe(1)
    full = repository.lineage_snapshot(1)

    assert storage_safe is not None
    assert storage_safe["integrity"] == "INCONCLUSIVE"
    assert storage_safe["selection_total"] == len(dispatches)
    assert len(storage_safe["attempts"]) == len(dispatches)
    assert full == storage_safe


def test_plan_or_policy_substitution_is_refused_before_dispatch() -> None:
    conn = _db()
    _run(conn, [])
    with pytest.raises(ValueError, match="immutable"):
        run_staged_optimization(
            StagedOptimizationRepository(conn), candidate_id=1,
            points=({"p": 0}, {"p": 2}), policy=_policy(),
            execute=lambda *_: pytest.fail("must not dispatch"), now_fn=lambda: "later",
        )


@pytest.mark.parametrize("boundary", ["outcome", "promotion"])
def test_committed_crash_boundaries_resume_without_replay(monkeypatch, boundary) -> None:
    conn, calls, raised = _db(), [], False
    method = (StagedOptimizationRepository.commit_outcome if boundary == "outcome"
              else StagedOptimizationRepository.append_promotion)

    def crash_once(self, *args, **kwargs):
        nonlocal raised
        method(self, *args, **kwargs)
        if not raised:
            raised = True
            raise RuntimeError(f"crash after {boundary} commit")

    monkeypatch.setattr(StagedOptimizationRepository,
                        "commit_outcome" if boundary == "outcome" else "append_promotion",
                        crash_once)
    with pytest.raises(RuntimeError, match="after .* commit"):
        _run(conn, calls)
    monkeypatch.undo()
    before = list(calls)
    _run(conn, calls)
    if boundary == "outcome":
        assert calls[: len(before)] == before and calls.count(before[-1]) == 1
    else:
        assert calls == before + [("DECISIVE_MODEL4", 0, 1),
                                  ("DECISIVE_MODEL4", 2, 1)]


def _gate(conn, result):
    conn.execute("UPDATE candidates SET state='BACKTESTED' WHERE id=1")
    return evaluate_staged_optimization_gate(
        conn, campaign=CampaignRepository(conn).get("c-1"),
        candidate=CandidateRepository(conn).get("cand-1"), result=result,
        usage=CampaignUsage(1, 1, 0, 1, 1, 1), now_utc="now",
    )


def test_staged_gate_recomputes_model4_winner_and_counts_one_pass() -> None:
    conn = _db()
    result = _run(conn, [])
    candidate = _gate(conn, result)
    assert (candidate.state, candidate.optimization_passes, candidate.params_json) == (
        "OPTIMIZED", 1, '{"p":2}',
    )


def test_funnel_selection_commits_model1_shortlist_without_decisive_result() -> None:
    conn = _db()

    def execute(stage, point, dispatch):
        assert stage == "SCREENING_MODEL1_M1_OHLC"
        reservation = ExploratoryReservation(
            "cand-1", dispatch.dispatch_id, dispatch.plan_sha256, "generation-1",
            "a" * 64, "b" * 64,
            json.dumps(point, sort_keys=True, separators=(",", ":")),
            "EURUSD", "M1", "2025-01-01T00:00:00Z", "2025-02-01T00:00:00Z",
            "c" * 64,
        )
        receipt = ExploratoryExecutionReceipt(
            1, reservation, 1, "M1_OHLC", "c" * 64, "c" * 64, "c" * 64,
            "d" * 64, "e" * 64, "f" * 64, "2026-08-27T00:00:00Z",
        )
        return (
            {"objective": {0: 9, 1: 8, 2: 7}[point["p"]], "selectable": True},
            json.loads(receipt.canonical_json()),
        )

    result = run_funnel_selection(
        StagedOptimizationRepository(conn), candidate_id=1,
        points=({"p": 0}, {"p": 1}, {"p": 2}), policy=_policy(),
        execute=execute, now_fn=lambda: "2026-08-27T00:00:00Z",
    )
    conn.execute("UPDATE candidates SET state='BACKTESTED' WHERE id=1")
    candidate = evaluate_funnel_selection_gate(
        conn, campaign=CampaignRepository(conn).get("c-1"),
        candidate=CandidateRepository(conn).get("cand-1"), result=result,
        usage=CampaignUsage(1, 1, 0, 1, 1, 1), now_utc="2026-08-27T00:00:01Z",
    )

    assert candidate.state == "OPTIMIZED"
    assert candidate.params_json == '{"p":0}'
    assert conn.execute("SELECT COUNT(*) FROM staged_selection_results").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM staged_decisive_results").fetchone()[0] == 0
    assert all(
        row.stage == "SCREENING_MODEL1_M1_OHLC"
        for row in StagedOptimizationRepository(conn).list_dispatches(1)
    )


def _funnel_grid(conn, calls, selectable=(1,), *, minimum_k=1, loss_validator=None):
    def execute(stage, point, dispatch):
        assert stage == "SCREENING_MODEL1_M1_OHLC"
        calls.append(point["p"])
        reservation = ExploratoryReservation(
            "cand-1", dispatch.dispatch_id, dispatch.plan_sha256, "generation-1",
            "a" * 64, "b" * 64,
            json.dumps(point, sort_keys=True, separators=(",", ":")),
            "EURUSD", "M1", "2025-01-01T00:00:00Z", "2025-02-01T00:00:00Z",
            "c" * 64,
        )
        receipt = ExploratoryExecutionReceipt(
            1, reservation, 1, "M1_OHLC", "c" * 64, "c" * 64, "c" * 64,
            "d" * 64, "e" * 64, "f" * 64, "2026-08-27T00:00:00Z",
        )
        return (
            {"objective": 9 - point["p"], "selectable": point["p"] in selectable},
            json.loads(receipt.canonical_json()),
        )

    return run_funnel_selection(
        StagedOptimizationRepository(conn), candidate_id=1,
        points=({"p": 0}, {"p": 1}, {"p": 2}),
        policy=dataclasses.replace(_policy(), minimum_k=minimum_k),
        execute=execute, now_fn=lambda: "2026-08-27T00:00:00Z",
        screening_loss_validator=loss_validator,
    )


def test_funnel_fixed_plan_measures_and_freezes_exactly_one_member() -> None:
    conn = _db()
    calls = []
    point = {"fixed_stop": 6, "target_r": 3}

    def execute(stage, parameters, dispatch):
        assert stage == "SCREENING_MODEL1_M1_OHLC"
        calls.append(parameters)
        reservation = ExploratoryReservation(
            "cand-1", dispatch.dispatch_id, dispatch.plan_sha256, "generation-1",
            "a" * 64, "b" * 64,
            json.dumps(parameters, sort_keys=True, separators=(",", ":")),
            "EURUSD", "M1", "2025-01-01T00:00:00Z", "2025-02-01T00:00:00Z",
            "c" * 64,
        )
        receipt = ExploratoryExecutionReceipt(
            1, reservation, 1, "M1_OHLC", "c" * 64, "c" * 64, "c" * 64,
            "d" * 64, "e" * 64, "f" * 64, "2026-08-27T00:00:00Z",
        )
        return (
            {"objective": 9, "selectable": True},
            json.loads(receipt.canonical_json()),
        )

    policy = PromotionPolicyV1(
        quantum="0.01", normalization_bounds={}, plateau_radius="1",
        plateau_epsilon="100", minimum_neighbours=0, shortlist_k=2, minimum_k=1,
        objective_name="mar-v1",
    )
    result = run_funnel_selection(
        StagedOptimizationRepository(conn), candidate_id=1, points=(point,), policy=policy,
        execute=execute, now_fn=lambda: "2026-08-27T00:00:00Z",
    )

    assert calls == [point]
    assert result.winner_ordinal == 0
    promotion = json.loads(conn.execute(
        "SELECT shortlist_json FROM staged_promotions WHERE candidate_id=1"
    ).fetchone()[0])
    assert [member["ordinal"] for member in promotion["shortlist"]] == [0]


@pytest.mark.parametrize("selectable", [(1,), (0, 2)])
def test_funnel_shortlist_within_declared_bounds_advances_and_reuses(selectable) -> None:
    conn = _db()
    calls = []
    result = _funnel_grid(conn, calls, selectable)
    promotion = json.loads(conn.execute(
        "SELECT shortlist_json FROM staged_promotions WHERE candidate_id=1"
    ).fetchone()[0])
    assert [point["ordinal"] for point in promotion["shortlist"]] == list(selectable)
    assert result.winner_ordinal == selectable[0]
    assert calls == [0, 1, 2]
    dispatches = StagedOptimizationRepository(conn).list_dispatches(1)
    assert _funnel_grid(conn, calls, selectable) == result
    assert calls == [0, 1, 2]
    assert StagedOptimizationRepository(conn).list_dispatches(1) == dispatches
    conn.execute("UPDATE candidates SET state='BACKTESTED' WHERE id=1")
    candidate = evaluate_funnel_selection_gate(
        conn, campaign=CampaignRepository(conn).get("c-1"),
        candidate=CandidateRepository(conn).get("cand-1"), result=result,
        usage=CampaignUsage(1, 1, 0, 1, 1, 1), now_utc="2026-08-27T00:00:01Z",
    )
    assert candidate.state == "OPTIMIZED"
    assert candidate.params_json == json.dumps({"p": selectable[0]}, separators=(",", ":"))
    assert candidate.optimization_passes == 1
    assert conn.execute("SELECT COUNT(*) FROM staged_promotions").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM staged_selection_results").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM staged_decisive_results").fetchone()[0] == 0


def test_funnel_zero_selectable_preserves_authenticated_loss_error() -> None:
    from rtb.optimization.errors import AllPointsUnprofitableError

    conn = _db()
    calls = []
    validated = []

    def validate_loss():
        validated.append(True)
        return ()

    with pytest.raises(AllPointsUnprofitableError, match="authenticated complete Model1 grid"):
        _funnel_grid(conn, calls, (), loss_validator=validate_loss)
    assert calls == [0, 1, 2]
    assert validated == [True]
    assert conn.execute("SELECT COUNT(*) FROM staged_promotions").fetchone()[0] == 0


def test_staged_gate_refuses_incomplete_inflated_or_model1_decisive_evidence() -> None:
    conn = _db()
    result = _run(conn, [])
    with pytest.raises(ValueError, match="recomputed staged result"):
        _gate(conn, dataclasses.replace(result, winner_ordinal=0))

    incomplete = _db()
    with pytest.raises(RuntimeError):
        _run(incomplete, [], crash=("DECISIVE_MODEL4", 0))
    with pytest.raises(ValueError, match="complete Model4 shortlist"):
        _gate(incomplete, result)

    model1 = _db()
    with pytest.raises(ValueError, match="effective tester model mismatch"):
        _run(model1, [], receipt_model=1)


def test_authenticated_losing_point_does_not_hide_selectable_shortlist_peer():
    from rtb.campaign.staged_optimization_gate import reconstruct_staged_optimization
    conn = _db()
    calls = []
    result = _run(conn, calls, decisive_scores={0: -2, 1: -3, 2: 5})
    assert result.winner_ordinal == 2
    assert len([call for call in calls if call[0] == "DECISIVE_MODEL4"]) == 2
    document, rows, best = reconstruct_staged_optimization(conn, 1, result)
    assert len(rows) == 2 and rows[0]["objective"] is None and best == 1
    assert _run(conn, [], decisive_scores={0: -2, 1: -3, 2: 5}) == result
    assert _gate(conn, result).state == "OPTIMIZED"


def test_authenticated_shortlist_loss_without_full_grid_remains_inconclusive():
    from rtb.optimization.errors import AllPointsUnprofitableError, NoSelectablePointError
    conn = _db()
    calls = []
    with pytest.raises(NoSelectablePointError) as failure:
        _run(conn, calls, decisive_scores={0: -2, 1: -5, 2: -3})
    assert not isinstance(failure.value, AllPointsUnprofitableError)
    assert len([call for call in calls if call[0] == "DECISIVE_MODEL4"]) == 2


def test_authenticated_full_grid_loss_can_prove_native_metric_rejection():
    from rtb.campaign.staged_optimization_gate import require_staged_unprofitable_grid
    from rtb.optimization.errors import AllPointsUnprofitableError
    conn = _db()
    calls = []
    with pytest.raises(AllPointsUnprofitableError) as failure:
        _run(conn, calls, decisive_scores={0: -2, 1: -5, 2: -3}, full_grid=True)
    assert len([call for call in calls if call[0] == "DECISIVE_MODEL4"]) == 3
    result = require_staged_unprofitable_grid(conn, 1, ({"p": 0}, {"p": 1}, {"p": 2}), 1)
    assert result == failure.value.point_results
    with pytest.raises(ValueError):
        require_staged_unprofitable_grid(conn, 1, ({"p": 0}, {"p": 1}), 1)
    with pytest.raises(ValueError):
        require_staged_unprofitable_grid(conn, 1, ({"p": 0}, {"p": 1}, {"p": 2}), 10)


def test_native_optimization_rejection_is_accepted_only_with_authenticated_grid():
    from types import SimpleNamespace

    from rtb.campaign.pipeline import record_optimization_rejection
    from rtb.optimization.config import OptimizationAxis, OptimizationConfig
    from rtb.optimization.errors import AllPointsUnprofitableError
    from tests.operational_metrics import require_metric_rejection
    conn = _db()
    with pytest.raises(AllPointsUnprofitableError) as failure:
        _run(conn, [], decisive_scores={0: -2, 1: -5, 2: -3}, full_grid=True)
    conn.execute("UPDATE candidates SET state='BACKTESTED',params_json=? WHERE id=1",
                 (json.dumps({"p": 1}),))
    config = OptimizationConfig(axes=(OptimizationAxis("p", 1, 1, 0, 2),),
                                max_grid_points=3, min_trades_per_point=1)
    record_optimization_rejection(
        conn, campaign=CampaignRepository(conn).get("c-1"),
        candidate=CandidateRepository(conn).get("cand-1"),
        usage=CampaignUsage(1, 1, 0, 1, 1, 1),
        point_results=failure.value.point_results, min_trades_per_point=1, now_utc="now",
    )
    require_metric_rejection(conn, "cand-1", "c-1", SimpleNamespace(optimization=config))
    conn.execute("DROP TRIGGER staged_outcomes_no_update")
    conn.execute(
        "UPDATE staged_attempt_outcomes SET receipt_sha256=? WHERE dispatch_id="
        "(SELECT dispatch_id FROM staged_attempt_dispatches WHERE stage='DECISIVE_MODEL4' LIMIT 1)",
        ("0" * 64,),
    )
    with pytest.raises(ValueError):
        require_metric_rejection(conn, "cand-1", "c-1", SimpleNamespace(optimization=config))


@pytest.mark.parametrize("trades,drawdown", [(0, 1), (10, 0)])
def test_complete_but_degraded_loss_is_not_a_metric_rejection(trades, drawdown):
    from rtb.optimization.errors import AllPointsUnprofitableError, NoSelectablePointError
    conn = _db()
    with pytest.raises(NoSelectablePointError) as failure:
        _run(conn, [], decisive_scores={0: -2, 1: -5, 2: -3}, full_grid=True,
             decisive_trades=trades, decisive_drawdown=drawdown)
    assert not isinstance(failure.value, AllPointsUnprofitableError)


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_nonfinite_decisive_metric_never_becomes_metric_rejection(value):
    conn = _db()
    with pytest.raises(ValueError):
        _run(conn, [], decisive_scores={0: value, 1: -5, 2: -3}, full_grid=True)


def _automatic_fixture_plan():
    from rtb.optimization.config import OptimizationAxis
    from rtb.optimization.profile_config import AutomaticProfileConfig, EligibleParameter
    from rtb.optimization.profile_plan import build_profile_plan

    return build_profile_plan({"p": 1}, AutomaticProfileConfig(
        axes=(OptimizationAxis("p", 1, 1),),
        eligible_parameters=(EligibleParameter("p", "int", 1, 0, 2),),
        strategy_id="fixture-strategy", strategy_revision="revision-1", max_grid_points=3,
        min_trades_per_point=1, promotion_shortlist_k=2, promotion_minimum_k=2,
        promotion_quantum="0.01", promotion_plateau_epsilon="100",
    ))


@pytest.mark.parametrize("schema", [2, 3])
@pytest.mark.parametrize("checkpoint", ["saved", "sealed", "complete"])
def test_automatic_profile_saved_sealed_and_complete_resume_keeps_native_points(
    monkeypatch, schema, checkpoint,
):
    import socket
    import subprocess
    import sys
    import types

    from rtb.optimization.profile_plan import validate_profile_document

    external_calls = []

    def forbidden(*args, **kwargs):
        external_calls.append((args, kwargs))
        raise AssertionError("no external operation admitted by this synthetic fixture")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    for name in ("openai", "anthropic", "MetaTrader5"):
        module = types.ModuleType(name)
        module.__getattr__ = forbidden
        monkeypatch.setitem(sys.modules, name, module)
    conn, calls = _db(), []
    assert all(row[2] == "" for row in conn.execute("PRAGMA database_list"))
    plan = _automatic_fixture_plan()
    points = tuple(dict(point.params) for point in plan.grid())
    repo = StagedOptimizationRepository(conn)

    def run():
        if schema == 2:
            return _run(conn, calls, points=points, profile_plan=plan.envelope())

        def execute(stage, point, dispatch):
            calls.append((stage, point["p"], dispatch.attempt_ordinal))
            reservation = ExploratoryReservation(
                "cand-1", dispatch.dispatch_id, dispatch.plan_sha256, "1" * 64,
                "a" * 64, "b" * 64, json.dumps(point, sort_keys=True, separators=(",", ":")),
                "EURUSD", "M1", "2025-01-01T00:00:00Z", "2025-02-01T00:00:00Z", "c" * 64,
            )
            receipt = ExploratoryExecutionReceipt(
                1, reservation, 1, "M1_OHLC", "c" * 64, "c" * 64, "c" * 64,
                "d" * 64, "e" * 64, "f" * 64, "2026-08-27T00:00:00Z",
            )
            return ({"objective": point["p"] + 1, "selectable": True,
                     "net_profit": 5, "drawdown": 1, "trade_count": 10,
                     "receipt_sha256": receipt.canonical_sha256(),
                     "reservation_sha256": "a" * 64},
                    json.loads(receipt.canonical_json()))

        return run_funnel_selection(
            repo, candidate_id=1, points=points, policy=_policy(),
            execute=execute, now_fn=lambda: "2026-08-19T00:00:00.000000Z",
            profile_plan=plan.envelope(),
        )

    method = {"saved": "dispatch", "sealed": "commit_outcome"}.get(checkpoint)
    if method is not None:
        original = getattr(StagedOptimizationRepository, method)
        crashed = False

        def interrupt(self, *args, **kwargs):
            nonlocal crashed
            if not crashed:
                crashed = True
                raise RuntimeError("fixture interruption")
            return original(self, *args, **kwargs)

        monkeypatch.setattr(StagedOptimizationRepository, method, interrupt)
        with pytest.raises(RuntimeError, match="fixture interruption"):
            run()
        monkeypatch.setattr(StagedOptimizationRepository, method, original)
    else:
        run()
    before = list(calls)
    result = run()
    assert calls[:len(before)] == before
    assert len(calls) == (5 if schema == 2 else 3)
    assert run() == result
    assert len(calls) == (5 if schema == 2 else 3)
    stored = repo.get_plan(1)
    document = json.loads(stored.plan_json)
    assert document["schema_version"] == schema
    assert document["profile_plan"] == plan.envelope()
    assert validate_profile_document(document).envelope() == plan.envelope()
    # Direct storage typed reads execute the SAME reconstruction used by campaign.
    if schema == 3:
        assert reconstruct_funnel_selection(conn, 1, result)[0] == document
    else:
        assert reconstruct_staged_optimization(conn, 1, result)[0] == document
        _gate(conn, result)
        import rtb.optimization.staged_reconstruction as shared

        original_validator = shared.validate_profile_document
        validations = []

        def validate(raw):
            validations.append(raw)
            return original_validator(raw)

        monkeypatch.setattr(shared, "validate_profile_document", validate)
        assert repo.storage_safe_lineage_snapshot(1)["integrity"] == "PASS"
        assert len(validations) == 1

        def refuse(raw):
            validations.append(raw)
            raise ValueError("tampered profile fixture")

        monkeypatch.setattr(shared, "validate_profile_document", refuse)
        assert repo.storage_safe_lineage_snapshot(1)["integrity"] == "INCONCLUSIVE"
        assert len(validations) == 2
    assert external_calls == []
    conn.close()


@pytest.mark.parametrize("schema", [2, 3])
def test_shared_storage_and_campaign_reconstruction_refuse_tampered_profile(schema):
    from rtb.optimization.profile_plan import canonical
    from rtb.optimization.staged_reconstruction import (
        reconstruct_funnel_promotion,
        reconstruct_staged_result,
    )

    plan = _automatic_fixture_plan()
    envelope = plan.envelope()
    envelope["method"] = "unsupported"
    document = {"schema_version": schema, "candidate_id": 1,
                "points": [canonical(dict(point.params)) for point in plan.grid()],
                "promotion_policy": json.loads(_policy().canonical_json()),
                "profile_plan": envelope}
    raw = canonical(document)
    record = type("Plan", (), {"plan_json": raw,
                               "plan_sha256": hashlib.sha256(raw.encode()).hexdigest()})()
    conn = _db()
    repo = StagedOptimizationRepository(conn)
    repo.append_plan(1, raw, "now")
    reconstruct = reconstruct_staged_result if schema == 2 else reconstruct_funnel_promotion
    with pytest.raises(ValueError, match="profile"):
        reconstruct(
            plan_json=record.plan_json, plan_sha256=record.plan_sha256,
            promotion_row=(), resolve=lambda *_: {},
            **({"supplied": None} if schema == 2 else {}),
        )
    campaign = reconstruct_staged_optimization if schema == 2 else reconstruct_funnel_selection
    with pytest.raises(ValueError, match="profile"):
        campaign(conn, 1, record)
    # Storage-safe projection reports absent terminal evidence as incomplete.
    assert repo.storage_safe_lineage_snapshot(1)["integrity"] == "INCONCLUSIVE"
    conn.close()


@pytest.mark.parametrize("schema", [2, 3])
@pytest.mark.parametrize("checkpoint", ["saved", "sealed", "complete"])
def test_percentage_profile_schema2_3_saved_sealed_complete_resume(monkeypatch, schema, checkpoint):
    import sys
    from dataclasses import replace

    from rtb.optimization.profile_config import PercentAxis, parse_optimization_config
    from rtb.optimization.profile_plan import build_profile_plan

    original = _automatic_fixture_plan().envelope()
    config = parse_optimization_config(original["config"])
    plan = build_profile_plan({"p": 1}, replace(
        config, axes=(PercentAxis("p", percent=100, requested_levels=3),),
    ))
    monkeypatch.setattr(sys.modules[__name__], "_automatic_fixture_plan", lambda: plan)
    # Reuse the complete native-shaped checkpoint/receipt/zero-external proof.
    test_automatic_profile_saved_sealed_and_complete_resume_keeps_native_points(
        monkeypatch, schema, checkpoint,
    )
