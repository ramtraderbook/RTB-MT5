from __future__ import annotations

import dataclasses
import hashlib
import json

import pytest
from backend.tests.test_professional_evidence import _receipt

from rtb.campaign.limits import CampaignUsage
from rtb.campaign.staged_optimization_gate import evaluate_staged_optimization_gate
from rtb.optimization.config import PromotionPolicyV1
from rtb.orchestrator.staged_optimization import (
    StagedOptimizationBlocked,
    run_staged_optimization,
)
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.db import connect
from rtb.storage.evidence import ProfessionalAttemptRepository, StagedOptimizationRepository


def _policy() -> PromotionPolicyV1:
    return PromotionPolicyV1(
        quantum="0.01", normalization_bounds={"p": ("0", "2")},
        plateau_radius="1", plateau_epsilon="100", minimum_neighbours=0,
        shortlist_k=2, minimum_k=2, objective_name="mar-v1",
    )


def _run(conn, calls, *, crash=None, receipt_model=4):
    def execute(stage, point, dispatch):
        calls.append((stage, point["p"], dispatch.attempt_ordinal))
        if crash == (stage, point["p"]):
            raise RuntimeError("injected crash after durable claim")
        score = ({0: 9, 1: 8, 2: 7} if stage.startswith("SCREENING")
                 else {0: 1, 1: 5, 2: 3})[point["p"]]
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
            return ({"objective": score, "selectable": True},
                    json.loads(receipt.canonical_json()))
        parameters_json = json.dumps(point, sort_keys=True, separators=(",", ":"))
        reservation = dataclasses.replace(
            receipt.reservation_identity,
            candidate_id="cand-1", campaign_id="c-1",
            requested_parameters_json=parameters_json,
            requested_window_from_utc="2025-01-01T00:00:00Z",
            requested_window_to_utc="2025-02-01T00:00:00Z",
            attempt_nonce=dispatch.dispatch_id[:32],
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
            candidate_id=1, stage="optimization", ordinal=point["p"] + 1,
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
                {"max_drawdown": 1, "net_profit": score, "status": "completed",
                 "total_trades": 10}, sort_keys=True, separators=(",", ":"),
            ), verdict="PASS", receipt=receipt,
            committed_at_utc="2026-08-14T00:00:03Z", execution_claim_token=claim,
        )
        return ({"attempt_id": attempt.attempt_id,
                 "attempt_outcome_sha256": hashlib.sha256(
                     (attempt.outcome_json or "").encode()
                 ).hexdigest(),
                 "metrics": {"max_drawdown": 1, "net_profit": score,
                             "total_trades": 10},
                 "objective": score,
                 "receipt_sha256": receipt.canonical_sha256(),
                 "reservation_sha256": reservation.canonical_sha256(),
                 "selectable": True}, json.loads(receipt.canonical_json()))

    return run_staged_optimization(
        StagedOptimizationRepository(conn), candidate_id=1,
        points=({"p": 0}, {"p": 1}, {"p": 2}), policy=_policy(),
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


def test_claimed_uncommitted_refuses_arbitrary_abandonment_and_redispatch() -> None:
    conn, calls = _db(), []
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, calls, crash=("SCREENING_MODEL1_M1_OHLC", 1))
    with pytest.raises(StagedOptimizationBlocked, match="claimed-uncommitted"):
        _run(conn, calls)
    assert calls == [("SCREENING_MODEL1_M1_OHLC", 0, 1),
                     ("SCREENING_MODEL1_M1_OHLC", 1, 1)]
    repo = StagedOptimizationRepository(conn)
    stuck = repo.list_dispatches(1)[1]
    with pytest.raises(ValueError, match="authenticated sealed recovery"):
        repo.abandon(stuck.dispatch_id, '{"process_tree_dead":true}', "now")
    with pytest.raises(StagedOptimizationBlocked, match="claimed-uncommitted"):
        _run(conn, calls)
    assert len(repo.list_dispatches(1)) == 2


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
