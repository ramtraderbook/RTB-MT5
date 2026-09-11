"""Persisted singleton authority at each funnel boundary, with the real ceiling of two."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
from types import SimpleNamespace

import pytest

from rtb.campaign.staged_optimization_gate import reconstruct_funnel_selection
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.optimization.models import FunnelSelectionResult, ScreeningPointV1
from rtb.optimization.promotion import promote_stable_diverse
from rtb.orchestrator.producers import build_revalidation_producer
from rtb.storage.evidence import ProfessionalAttemptRepository, StagedOptimizationRepository
from rtb.storage.funnel import ExecutionFidelityRepository, FunnelCalibrationRepository
from tests.test_professional_evidence import _receipt
from tests.test_staged_optimization_resume import _db, _funnel_grid, _policy

NOW = "2026-08-27T00:00:00Z"


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


@pytest.fixture(autouse=True)
def evidence_key(monkeypatch):
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)


def _selection(selectable=(1,), minimum_k=1):
    """Seed real committed screening evidence, isolating later guards from guard one."""
    conn = _db()
    fidelity = ExecutionFidelityPolicy()
    ExecutionFidelityRepository(conn).pin(campaign_id=1, policy=fidelity, recorded_at_utc=NOW)
    try:
        result = _funnel_grid(conn, [], selectable, minimum_k=minimum_k)
    except ValueError as exc:
        # Before the fix, the first guard rejects after all three receipts commit.
        assert str(exc) == "funnel selection did not produce the required shortlist of two"
        repository = StagedOptimizationRepository(conn)
        plan = repository.get_plan(1)
        policy = dataclasses.replace(_policy(), minimum_k=minimum_k)
        promotion = promote_stable_diverse(tuple(
            ScreeningPointV1(i, _json({"p": i}), str(9 - i), i in selectable)
            for i in range(3)
        ), policy)
        repository.append_promotion(
            1, plan.plan_sha256, promotion.screening_root_sha256,
            policy.canonical_json(), promotion.canonical_json(),
            promotion.canonical_sha256(), NOW,
        )
        result = FunnelSelectionResult(
            plan.plan_sha256, promotion.canonical_sha256(), promotion.shortlist[0].ordinal,
            promotion.shortlist[0].parameters_json,
            hashlib.sha256(promotion.canonical_json().encode()).hexdigest(),
        )
    return conn, result, fidelity


def _attempts(conn, verdicts):
    """Persist synthetic decisive receipts through the native append-only repositories."""
    promotion = json.loads(conn.execute(
        "SELECT shortlist_json FROM staged_promotions WHERE candidate_id=1"
    ).fetchone()[0])["shortlist"]
    repository = ProfessionalAttemptRepository(conn)
    for position, verdict in enumerate(verdicts, start=1):
        point = promotion[position - 1]
        receipt = _receipt()
        identity = dataclasses.replace(
            receipt.reservation_identity, attempt_nonce=f"{position:032x}",
            requested_parameters_json=point["parameters_json"],
        )
        receipt = dataclasses.replace(
            receipt, reservation_identity=identity,
            post_run_evidence=dataclasses.replace(
                receipt.post_run_evidence, reservation_sha256=identity.canonical_sha256(),
                effective_parameters_json=point["parameters_json"],
            ),
        )
        attempt = repository.reserve_durable(
            candidate_id=1, stage="winner-revalidation", ordinal=position,
            shortlist_position=position, retry_ordinal=1, identity=identity,
            dispatched_at_utc="2026-08-14T00:00:00Z",
        )
        token = f"{position:064x}"
        repository.claim_execution_durable(
            attempt.attempt_id, claim_token=token, claimed_at_utc="2026-08-14T00:00:01Z",
        )
        repository.commit(
            attempt.attempt_id, outcome_json=_json({
                "status": "completed", "max_drawdown": 1,
                "net_profit": -1 if verdict == "FAIL" else 1,
                "total_trades": 30,
            }), verdict="PASS", receipt=receipt, committed_at_utc="2026-08-14T00:00:03Z",
            execution_claim_token=token,
        )
        FunnelCalibrationRepository(conn).append_attempt(
            candidate_id=1, shortlist_position=position, model1_ordinal=point["ordinal"],
            parameters_json=point["parameters_json"], model1_objective=1,
            professional_attempt_id=attempt.attempt_id, model4_objective=-1,
            verdict=verdict, receipt=receipt, recorded_at_utc=NOW,
        )


def _sql_finalize(conn, fidelity, outcome="NONE_PASS"):
    position = 1 if outcome == "FIRST_PASS" else 2 if outcome == "SECOND_PASS" else None
    parameters = None if position is None else conn.execute(
        "SELECT parameters_json FROM decisive_revalidation_attempts "
        "WHERE candidate_id=1 AND shortlist_position=?", (position,),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO funnel_calibration_results "
        "(candidate_id,campaign_id,outcome,selected_shortlist_position,"
        "selected_parameters_json,policy_sha256,recorded_at_utc) VALUES (1,1,?,?,?,?,?)",
        (outcome, position, parameters, fidelity.canonical_sha256(), NOW),
    )


def test_reconstruction_accepts_singleton_with_real_frozen_ceiling():
    conn, selection, _ = _selection()
    document, promotion = reconstruct_funnel_selection(conn, 1, selection)
    assert document["promotion_policy"]["minimum_k"] == 1
    assert document["promotion_policy"]["shortlist_k"] == 2
    assert len(promotion.shortlist) == 1


@pytest.mark.parametrize("width", [1, 2])
def test_calibration_none_pass_requires_actual_failed_shortlist(width):
    conn, _, fidelity = _selection((1,) if width == 1 else (0, 2))
    _attempts(conn, ["FAIL"] * width)
    FunnelCalibrationRepository(conn).finalize(
        campaign_id=1, candidate_id=1, outcome="NONE_PASS", policy=fidelity,
        recorded_at_utc=NOW,
    )
    assert FunnelCalibrationRepository(conn).outcome(1).verdict == "FAIL"
    assert conn.execute(
        "SELECT COUNT(*) FROM decisive_revalidation_attempts"
    ).fetchone()[0] == width


@pytest.mark.parametrize("width", [1, 2])
def test_sql_none_pass_requires_actual_failed_shortlist(width):
    conn, _, fidelity = _selection((1,) if width == 1 else (0, 2))
    _attempts(conn, ["FAIL"] * width)
    _sql_finalize(conn, fidelity)
    assert conn.execute(
        "SELECT outcome FROM funnel_calibration_results"
    ).fetchone() == ("NONE_PASS",)


def test_revalidation_singleton_failure_never_attempts_a_second_member(monkeypatch):
    conn, selection, fidelity = _selection()
    _attempts(conn, ["FAIL"])
    calls = []
    # Isolate this producer's width guard from reconstruction and calibration guards.
    monkeypatch.setattr(
        "rtb.orchestrator.producers.require_funnel_selection_authority", lambda *_: selection,
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.FunnelCalibrationRepository",
        lambda _conn: SimpleNamespace(
            outcome=lambda _id: None,
            get_attempt=lambda _id, _position: SimpleNamespace(verdict="FAIL"),
            finalize=lambda **kw: calls.append(kw["outcome"]),
        ),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.CandidateCausalAuthorityRepository",
        lambda _: SimpleNamespace(require=lambda _: object()),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.ExecutionProfileRepository",
        lambda _: SimpleNamespace(
            project_for_campaign=lambda _: SimpleNamespace(profile_id=1),
            runtime_projection=lambda _: SimpleNamespace(runtime_profile=SimpleNamespace(
                require_professional_decisive=lambda: None,
            )),
        ),
    )
    # The committed business FAIL is what skips the sole predeclared member.
    monkeypatch.setattr(
        "rtb.orchestrator.producers.ProfessionalAttemptRepository",
        lambda _: SimpleNamespace(ledger=lambda **_: SimpleNamespace(attempts=(SimpleNamespace(
            shortlist_position=1, verdict="FAIL", receipt_json="receipt",
        ),))),
    )
    monkeypatch.setattr("rtb.orchestrator.producers.objective_from_config", lambda _: object())
    before = conn.execute("SELECT COUNT(*) FROM professional_stage_attempts").fetchone()[0]
    result = build_revalidation_producer(lambda **_: pytest.fail("unexpected second attempt"))(
        conn=conn, approved=None, campaign=SimpleNamespace(id=1),
        candidate=SimpleNamespace(id=1), artifacts=None, optimization_config=None,
        execution_fidelity=fidelity, now_fn=lambda: NOW,
    )
    assert result.verdict == "FAIL"
    assert calls == ["NONE_PASS"]
    assert conn.execute("SELECT COUNT(*) FROM professional_stage_attempts").fetchone()[0] == before


def _replace_promotion_for_attack(conn, *, width=None, minimum_k=None):
    """Tamper only a disposable test database to exercise each boundary's own guard."""
    policy_json, shortlist_json = conn.execute(
        "SELECT policy_json,shortlist_json FROM staged_promotions WHERE candidate_id=1"
    ).fetchone()
    policy, document = json.loads(policy_json), json.loads(shortlist_json)
    if width is not None:
        document["shortlist"] = (document["shortlist"] * 3)[:width]
    if minimum_k is not None:
        policy["minimum_k"] = minimum_k
    conn.execute("DROP TRIGGER staged_promotions_no_update")
    conn.execute(
        "UPDATE staged_promotions SET policy_json=?,shortlist_json=? WHERE candidate_id=1",
        (_json(policy), _json(document)),
    )


@pytest.mark.parametrize("width", [0, 3])
def test_selection_rejects_returned_shortlist_outside_bounds(monkeypatch, width):
    import rtb.orchestrator.staged_optimization as staged

    original = staged.promote_stable_diverse

    def invalid(points, policy):
        result = original(points, policy)
        return dataclasses.replace(result, shortlist=(result.shortlist * 3)[:width])

    monkeypatch.setattr(staged, "promote_stable_diverse", invalid)
    conn = _db()
    with pytest.raises(ValueError, match="outside frozen promotion bounds"):
        _funnel_grid(conn, [])
    assert conn.execute("SELECT COUNT(*) FROM staged_promotions").fetchone()[0] == 0


@pytest.mark.parametrize(
    ("width", "diagnostic"),
    [(0, "funnel selection policy is not shortlist-two"),
     (3, "supplied funnel selection differs from recomputed evidence")],
)
def test_reconstruction_rejects_returned_shortlist_outside_bounds(monkeypatch, width, diagnostic):
    import rtb.optimization.staged_reconstruction as reconstruction

    conn, selection, _ = _selection()
    original = reconstruction.promote_stable_diverse
    document, promotion = reconstruct_funnel_selection(conn, 1, selection)
    invalid = dataclasses.replace(promotion, shortlist=(promotion.shortlist * 3)[:width])
    # Keep stored/recomputed bytes equal so the cardinality check itself must reject.
    conn.execute("DROP TRIGGER staged_promotions_no_update")
    conn.execute(
        "UPDATE staged_promotions SET shortlist_json=?,promotion_sha256=? WHERE candidate_id=1",
        (invalid.canonical_json(), invalid.canonical_sha256()),
    )
    monkeypatch.setattr(reconstruction, "promote_stable_diverse", lambda points, policy: (
        invalid if original(points, policy) == promotion else pytest.fail("unexpected promotion")
    ))
    with pytest.raises(ValueError, match=diagnostic):
        reconstruct_funnel_selection(conn, 1, selection)
    assert document["promotion_policy"]["shortlist_k"] == 2


@pytest.mark.parametrize("width", [0, 3])
def test_revalidation_rejects_persisted_shortlist_outside_ceiling(monkeypatch, width):
    conn, selection, fidelity = _selection()
    _replace_promotion_for_attack(conn, width=width)
    monkeypatch.setattr(
        "rtb.orchestrator.producers.require_funnel_selection_authority", lambda *_: selection,
    )
    with pytest.raises(ValueError, match="width differs from frozen policy"):
        build_revalidation_producer(lambda **_: pytest.fail("unexpected execution"))(
            conn=conn, approved=None, campaign=SimpleNamespace(id=1),
            candidate=SimpleNamespace(id=1), artifacts=None, optimization_config=None,
            execution_fidelity=fidelity, now_fn=lambda: NOW,
        )


@pytest.mark.parametrize("width,minimum_k", [(0, 1), (3, 1), (1, 2)])
@pytest.mark.parametrize("boundary", ["repository", "sql"])
def test_calibration_boundaries_reject_outside_persisted_bounds(boundary, width, minimum_k):
    conn, _, fidelity = _selection()
    _attempts(conn, ["FAIL"])
    _replace_promotion_for_attack(conn, width=width, minimum_k=minimum_k)
    if boundary == "repository":
        with pytest.raises(ValueError, match="outside frozen promotion bounds"):
            FunnelCalibrationRepository(conn).finalize(
                campaign_id=1, candidate_id=1, outcome="NONE_PASS", policy=fidelity,
                recorded_at_utc=NOW,
            )
    else:
        with pytest.raises(sqlite3.IntegrityError, match="lacks required revalidation attempts"):
            _sql_finalize(conn, fidelity)
    assert conn.execute("SELECT COUNT(*) FROM funnel_calibration_results").fetchone()[0] == 0


@pytest.mark.parametrize("verdicts,outcome", [
    (["PASS"], "NONE_PASS"), (["FAIL"], "NONE_PASS"),
    (["FAIL", "PASS"], "NONE_PASS"), (["FAIL"], "SECOND_PASS"),
])
@pytest.mark.parametrize("boundary", ["repository", "sql"])
def test_calibration_requires_all_positions_with_matching_verdicts(boundary, verdicts, outcome):
    conn, _, fidelity = _selection((0, 2))
    _attempts(conn, verdicts)
    if boundary == "repository":
        with pytest.raises(ValueError, match="attempted shortlist|every shortlisted"):
            FunnelCalibrationRepository(conn).finalize(
                campaign_id=1, candidate_id=1, outcome=outcome, policy=fidelity,
                recorded_at_utc=NOW,
            )
    else:
        # Supply a valid JSON value even when the required second row is absent.
        with pytest.raises(sqlite3.IntegrityError, match="lacks required revalidation attempts"):
            conn.execute(
                "INSERT INTO funnel_calibration_results "
                "(candidate_id,campaign_id,outcome,selected_shortlist_position,"
                "selected_parameters_json,policy_sha256,recorded_at_utc) VALUES (1,1,?,?,?,?,?)",
                (outcome, 2 if outcome == "SECOND_PASS" else None,
                 '{}' if outcome == "SECOND_PASS" else None, fidelity.canonical_sha256(), NOW),
            )


def test_revalidation_authenticates_declared_minimum_before_execution():
    from rtb.optimization.promotion import PromotionError

    conn = _db()
    fidelity = ExecutionFidelityPolicy()
    ExecutionFidelityRepository(conn).pin(campaign_id=1, policy=fidelity, recorded_at_utc=NOW)
    with pytest.raises(PromotionError, match="below minimum_k=2"):
        _funnel_grid(conn, [], minimum_k=2)
    repository = StagedOptimizationRepository(conn)
    plan = repository.get_plan(1)
    # An attacker supplies a singleton despite the authentic plan requiring two.
    policy = dataclasses.replace(_policy(), minimum_k=1)
    promotion = promote_stable_diverse(tuple(
        ScreeningPointV1(i, _json({"p": i}), str(9 - i), i == 1) for i in range(3)
    ), policy)
    repository.append_promotion(
        1, plan.plan_sha256, promotion.screening_root_sha256, policy.canonical_json(),
        promotion.canonical_json(), promotion.canonical_sha256(), NOW,
    )
    result = FunnelSelectionResult(
        plan.plan_sha256, promotion.canonical_sha256(), 1, '{"p":1}',
        hashlib.sha256(promotion.canonical_json().encode()).hexdigest(),
    )
    payload = result.canonical_json()
    conn.execute("INSERT INTO staged_selection_results VALUES (?,?,?,?,?,?)", (
        1, result.promotion_sha256, result.selection_root_sha256, payload,
        hashlib.sha256(payload.encode()).hexdigest(), NOW,
    ))
    with pytest.raises(PromotionError, match="below minimum_k=2"):
        build_revalidation_producer(lambda **_: pytest.fail("unexpected execution"))(
            conn=conn, approved=None, campaign=SimpleNamespace(id=1),
            candidate=SimpleNamespace(id=1), artifacts=None, optimization_config=None,
            execution_fidelity=fidelity, now_fn=lambda: NOW,
        )
