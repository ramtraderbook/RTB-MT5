from __future__ import annotations

import dataclasses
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
from rtb.storage.evidence import StagedOptimizationRepository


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
        return ({"objective": score, "selectable": True},
                json.loads(receipt.canonical_json()))

    return run_staged_optimization(
        StagedOptimizationRepository(conn), candidate_id=1,
        points=({"p": 0}, {"p": 1}, {"p": 2}), policy=_policy(),
        execute=execute, now_fn=lambda: "2026-08-19T00:00:00.000000Z",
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
        "'a','b','c','d','e','f','ACTIVE','now') "
        "RETURNING id"
    ).fetchone()[0]
    profile = conn.execute(
        "INSERT INTO tester_execution_profiles "
        "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
        "VALUES (2,4,'{}',?,'now') RETURNING id", ("4" * 64,),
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


def test_claimed_uncommitted_refuses_until_explicit_abandonment() -> None:
    conn, calls = _db(), []
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, calls, crash=("SCREENING_MODEL1_M1_OHLC", 1))
    with pytest.raises(StagedOptimizationBlocked, match="claimed-uncommitted"):
        _run(conn, calls)
    assert calls == [("SCREENING_MODEL1_M1_OHLC", 0, 1),
                     ("SCREENING_MODEL1_M1_OHLC", 1, 1)]
    repo = StagedOptimizationRepository(conn)
    stuck = repo.list_dispatches(1)[1]
    repo.abandon(stuck.dispatch_id, '{"process_tree_dead":true}', "now")
    result = _run(conn, calls)
    assert result.winner_ordinal == 2
    assert calls[-1] == ("DECISIVE_MODEL4", 2, 1)
    replacement = [row for row in repo.list_dispatches(1) if row.point_ordinal == 1
                   and row.stage.startswith("SCREENING")]
    assert [row.attempt_ordinal for row in replacement] == [1, 2]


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
    model1_result = _run(model1, [], receipt_model=1)
    with pytest.raises(ValueError, match="decisive"):
        _gate(model1, model1_result)
