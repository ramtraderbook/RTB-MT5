"""Funnel selection cost is separate from the OOS promotion decision."""

import dataclasses
import hashlib
import json

import pytest

from rtb.api import models
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.orchestrator.staged_optimization import run_funnel_selection
from rtb.storage.evidence import StagedOptimizationRepository
from rtb.storage.funnel import ExecutionFidelityRepository
from rtb.tester.exploratory import ExploratoryExecutionReceipt, ExploratoryReservation
from tests.test_api_projections import _client
from tests.test_funnel_shortlist_bounds import _attempts, _sql_finalize
from tests.test_report_search_cost_index import CLOCK, _report, _sidecar
from tests.test_staged_optimization_resume import (
    _abandonment_proof,
    _db,
    _policy,
    _wfo_identity,
    _wfo_plan,
)


def _complete_funnel(*, wfo_context=False):
    conn, result, fidelity = _selection(wfo_context=wfo_context)
    raw = result.canonical_json()
    conn.execute(
        "INSERT INTO staged_selection_results VALUES (?,?,?,?,?,?)",
        (1, result.promotion_sha256, result.selection_root_sha256, raw,
         hashlib.sha256(raw.encode()).hexdigest(), "2026-08-27T00:00:00Z"),
    )
    _attempts(conn, ["FAIL"])
    _sql_finalize(conn, fidelity)
    return conn


def _selection(*, retry=False, wfo_context=False):
    conn = _db()
    fidelity = ExecutionFidelityPolicy()
    ExecutionFidelityRepository(conn).pin(
        campaign_id=1, policy=fidelity, recorded_at_utc="2026-08-27T00:00:00Z"
    )

    def execute(stage, point, dispatch):
        if retry and point["p"] == 1 and dispatch.attempt_ordinal == 1:
            raise RuntimeError("injected interruption")
        reservation = ExploratoryReservation(
            "cand-1", dispatch.dispatch_id, dispatch.plan_sha256, "1" * 64,
            "a" * 64, "b" * 64, json.dumps(point, sort_keys=True, separators=(",", ":")),
            "EURUSD", "M1", "2025-01-01T00:00:00Z", "2025-02-01T00:00:00Z", "c" * 64,
        )
        receipt = ExploratoryExecutionReceipt(
            1, reservation, 1, "M1_OHLC", "c" * 64, "c" * 64, "c" * 64,
            "d" * 64, "e" * 64, "f" * 64, "2026-08-27T00:00:00Z",
        )
        return ({"objective": 9 - point["p"], "selectable": point["p"] == 1},
                json.loads(receipt.canonical_json()))

    repo = StagedOptimizationRepository(conn)
    if wfo_context:
        from tests.test_professional_evidence import _receipt

        append_plan = repo.append_plan

        def append_with_profile(candidate_id, plan_json, recorded_at_utc):
            plan = json.loads(plan_json)
            plan["decisive_context"]["profile_sha256"] = _receipt().requested_profile_sha256
            return append_plan(
                candidate_id, json.dumps(plan, sort_keys=True, separators=(",", ":")),
                recorded_at_utc,
            )

        repo.append_plan = append_with_profile

    def run():
        return run_funnel_selection(
            repo, candidate_id=1, points=({"p": 0}, {"p": 1}, {"p": 2}),
            policy=dataclasses.replace(_policy(), minimum_k=1), execute=execute,
            now_fn=lambda: "2026-08-27T00:00:00Z",
        )

    if retry:
        with pytest.raises(RuntimeError, match="injected interruption"):
            run()
        failed = next(row for row in repo.list_dispatches(1) if row.point_ordinal == 1)
        repo.abandon_and_replace(failed.dispatch_id, _abandonment_proof(failed.dispatch_id),
                                 "2026-08-27T00:00:01Z")
    result = run()
    return conn, result, fidelity


@pytest.fixture(autouse=True)
def evidence_key(monkeypatch):
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)


def test_funnel_search_cost_projection_exposes_complete_and_unavailable_evidence():
    complete = models.FunnelSearchCostProjection(
        source="funnel-grid", status="complete", reason=None, trial_count=5,
        selection_counts={"screening_model1_m1_ohlc": 4, "winner_revalidation_model4": 1},
        validation_counts={"final_oos_model4": 1},
    )
    assert complete.model_dump() == {
        "source": "funnel-grid", "status": "complete", "reason": None,
        "trial_count": 5,
        "selection_counts": {"screening_model1_m1_ohlc": 4, "winner_revalidation_model4": 1},
        "validation_counts": {"final_oos_model4": 1},
    }
    unavailable = models.FunnelSearchCostProjection(
        source="funnel-grid", status="unavailable", reason="missing evidence",
        trial_count=None, selection_counts={}, validation_counts={},
    )
    assert unavailable.trial_count is None
    assert unavailable.reason == "missing evidence"


def test_persisted_funnel_cost_counts_screening_and_shortlist_selection():
    conn, result, fidelity = _selection()
    raw = result.canonical_json()
    conn.execute(
        "INSERT INTO staged_selection_results VALUES (?,?,?,?,?,?)",
        (1, result.promotion_sha256, result.selection_root_sha256, raw,
         hashlib.sha256(raw.encode()).hexdigest(), "2026-08-27T00:00:00Z"),
    )
    _attempts(conn, ["FAIL"])
    _sql_finalize(conn, fidelity)
    evidence = StagedOptimizationRepository(conn).funnel_search_cost(1)
    assert evidence["status"] == "complete", evidence
    assert evidence["source"] == "funnel-grid"
    assert evidence["trial_count"] == 4
    assert evidence["selection_counts"] == {
        "screening_model1_m1_ohlc": 3, "winner_revalidation_model4": 1,
    }
    assert evidence["validation_counts"]["final_oos_model4"] == 0


def test_final_results_journey_projects_persisted_funnel_cost():
    from rtb.storage.final_results_report import _journey

    conn = _complete_funnel()
    expected = StagedOptimizationRepository(conn).funnel_search_cost(1)
    assert expected == {
        "source": "funnel-grid", "status": "complete", "reason": None,
        "trial_count": 4,
        "selection_counts": {"screening_model1_m1_ohlc": 3, "winner_revalidation_model4": 1},
        "validation_counts": {"wfo_validation_model4": 0, "final_oos_model4": 0},
    }
    row = next(row for row in _journey(conn, 1) if row["key"] == "optimization")
    assert row["funnel_search_cost"] == expected


def test_final_results_journey_reads_funnel_from_readonly_source(tmp_path):
    import sqlite3

    from rtb.storage.final_results_report import _journey

    conn = _complete_funnel()
    conn.commit()
    path = tmp_path / "source.db"
    with sqlite3.connect(path) as target:
        conn.backup(target)
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as source:
        expected = StagedOptimizationRepository(source).funnel_search_cost(1)
        row = next(row for row in _journey(source, 1) if row["key"] == "optimization")
        assert row["funnel_search_cost"] == expected
        assert expected["trial_count"] == 4


def test_final_results_journey_funnel_cost_absent_and_older_schema():
    from rtb.storage.final_results_report import _journey
    from tests.test_staged_optimization_resume import _db

    conn = _db()
    row = next(row for row in _journey(conn, 1) if row["key"] == "optimization")
    assert row["funnel_search_cost"] is None
    conn.execute("DROP TABLE staged_optimization_plans")
    row = next(row for row in _journey(conn, 1) if row["key"] == "optimization")
    assert row["funnel_search_cost"] is None


def test_report_adds_funnel_significance_without_changing_family_figure(tmp_path):
    from rtb.reporting import ReportWriter, RunIdentity

    funnel = {"source": "funnel-grid", "status": "complete", "reason": None,
              "trial_count": 4, "selection_counts": {"screening_model1_m1_ohlc": 3,
                  "winner_revalidation_model4": 1}, "validation_counts": {}}
    outcome = ReportWriter(root=tmp_path, clock=lambda: CLOCK).emit_backtest(
        _report(), RunIdentity(symbol="EURUSD", period="D1", candidate_id="cand-001",
                               stage="out-of-sample"),
        trial_count=1, funnel_search_cost=funnel,
    )
    sidecar = _sidecar(outcome.page_path)
    assert sidecar["search_cost"]["trial_count"] == 1
    assert sidecar["funnel_search_cost"]["trial_count"] == 4
    assert sidecar["funnel_search_cost"]["source"] == "funnel-grid"
    assert sidecar["funnel_search_cost"]["undeflated_confidence"] is not None
    assert sidecar["funnel_search_cost"]["deflated_confidence"] is not None
    page = outcome.page_path.read_text(encoding="utf-8")
    assert "funnel-grid" in page
    assert "funnel-search-cost" in page


def test_true_wfo_identity_uses_accepted_funnel_attempt_profile():
    from rtb.storage.evidence import ProfessionalAttemptSnapshotRepository

    conn, result, fidelity = _selection()
    raw = result.canonical_json()
    conn.execute(
        "INSERT INTO staged_selection_results VALUES (?,?,?,?,?,?)",
        (1, result.promotion_sha256, result.selection_root_sha256, raw,
         hashlib.sha256(raw.encode()).hexdigest(), "2026-08-27T00:00:00Z"),
    )
    _attempts(conn, ["PASS"])
    _sql_finalize(conn, fidelity, outcome="FIRST_PASS")
    _wfo_plan(conn, result)
    selected = conn.execute(
        "SELECT professional_attempt_id FROM decisive_revalidation_attempts "
        "WHERE candidate_id=1 AND shortlist_position=1"
    ).fetchone()[0]
    attempt = ProfessionalAttemptSnapshotRepository(conn).require_passing_attempt_snapshot(
        attempt_id=selected, candidate_id=1, stage="winner-revalidation"
    )
    ordinal, identity = StagedOptimizationRepository(conn).expected_wfo_dispatch_identity(
        candidate_id=1, plan_sha256=result.plan_sha256, fold_index=0, professional_ordinal=1
    )
    assert ordinal == 0
    assert json.loads(identity)["profile_sha256"] == json.loads(attempt.identity_json)[
        "requested_profile_sha256"
    ]


def test_true_wfo_training_dispatch_adds_to_selection_cost():
    from rtb.storage.evidence import ProfessionalAttemptRepository
    from tests.test_professional_evidence import _receipt

    conn = _complete_funnel(wfo_context=True)
    row = conn.execute("SELECT result_json FROM staged_selection_results").fetchone()
    from rtb.optimization.models import FunnelSelectionResult
    result = FunnelSelectionResult(**json.loads(row[0]))
    _wfo_plan(conn, result)
    repo = StagedOptimizationRepository(conn)
    dispatch = repo.dispatch(
        1, result.plan_sha256, "WFO_SELECTION_MODEL4", 0, 1,
        _wfo_identity(result, frozen_point_ordinal=1, parameters={"p": 1}), "now",
    )
    repo.claim(dispatch.dispatch_id, "c" * 64, '{"owner":"test"}', "now")
    base = _receipt()
    reservation = dataclasses.replace(
        base.reservation_identity, candidate_id="cand-1", campaign_id="c-1",
        requested_parameters_json='{"p":1}',
        requested_window_from_utc="2025-01-01T00:00:00Z",
        requested_window_to_utc="2025-02-01T00:00:00Z",
        attempt_nonce=hashlib.sha256(b"cand-1:wfo-train-0:1").hexdigest()[:32],
    )
    receipt = dataclasses.replace(
        base, reservation_identity=reservation,
        post_run_evidence=dataclasses.replace(
            base.post_run_evidence, reservation_sha256=reservation.canonical_sha256(),
            effective_parameters_json='{"p":1}',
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
    attempts.claim_execution_durable(attempt.attempt_id, claim_token=claim,
                                     claimed_at_utc="2026-08-14T00:00:01Z")
    attempts.commit(
        attempt.attempt_id,
        outcome_json='{"max_drawdown":2,"net_profit":6,"status":"completed",'
                     '"total_trades":4}',
        verdict="PASS", receipt=receipt, committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token=claim,
    )
    recovered = repo.recover_committed_ranking(dispatch.dispatch_id, "now")
    repo.commit_outcome(dispatch.dispatch_id, "PASS", recovered[0], "now",
                        receipt_json=recovered[1])
    evidence = repo.funnel_search_cost(1)
    assert evidence["status"] == "complete", evidence
    assert evidence["trial_count"] == 5
    assert evidence["selection_counts"]["wfo_selection_model4"] == 1


def test_multiple_true_wfo_folds_count_global_selection_ordinals():
    from rtb.storage.evidence import ProfessionalAttemptRepository
    from rtb.walkforward.professional import TrueWalkForwardCheckpointRepository
    from tests.test_professional_evidence import _receipt

    conn = _complete_funnel(wfo_context=True)
    plan_sha, promotion_json, promotion_sha = conn.execute(
        "SELECT plan_sha256,shortlist_json,promotion_sha256 FROM staged_promotions"
    ).fetchone()
    shortlist = [json.loads(p["parameters_json"]) for p in json.loads(promotion_json)["shortlist"]]
    folds = [{"trials": shortlist, "window": {
        "index": index, "train_from": "2025-01-01", "train_to": "2025-02-01",
        "validation_from": "2025-02-02", "validation_to": "2025-02-03",
    }} for index in range(2)]
    TrueWalkForwardCheckpointRepository(conn).append(
        candidate_id=1, kind="PLAN", fold_index=-1, ordinal=0,
        payload={"campaign_id": 1, "folds": folds, "staged_shortlist_binding": {
            "promotion_sha256": promotion_sha, "shortlist": shortlist,
            "staged_plan_sha256": plan_sha,
        }}, recorded_at_utc="now",
    )
    repo = StagedOptimizationRepository(conn)
    attempts = ProfessionalAttemptRepository(conn)
    for index in range(2):
        ordinal, identity = repo.expected_wfo_dispatch_identity(
            candidate_id=1, plan_sha256=plan_sha, fold_index=index, professional_ordinal=1,
        )
        dispatch = repo.dispatch(1, plan_sha, "WFO_SELECTION_MODEL4", ordinal, 1, identity, "now")
        repo.claim(dispatch.dispatch_id, hashlib.sha256(f"claim-{index}".encode()).hexdigest(),
                   '{"owner":"test"}', "now")
        base = _receipt()
        reservation = dataclasses.replace(
            base.reservation_identity, candidate_id="cand-1", campaign_id="c-1",
            requested_parameters_json=json.dumps(
                shortlist[0], sort_keys=True, separators=(",", ":")
            ),
            requested_window_from_utc="2025-01-01T00:00:00Z",
            requested_window_to_utc="2025-02-01T00:00:00Z",
            attempt_nonce=hashlib.sha256(f"cand-1:wfo-train-{index}:1".encode()).hexdigest()[:32],
        )
        receipt = dataclasses.replace(
            base, reservation_identity=reservation,
            post_run_evidence=dataclasses.replace(
                base.post_run_evidence, reservation_sha256=reservation.canonical_sha256(),
                effective_parameters_json=reservation.requested_parameters_json,
                actual_window_from_utc=reservation.requested_window_from_utc,
                actual_window_to_utc=reservation.requested_window_to_utc,
            ),
        )
        attempt = attempts.reserve_durable(
            candidate_id=1, stage=f"wfo-train-{index}", ordinal=1, identity=reservation,
            dispatched_at_utc="2026-08-14T00:00:00Z",
        )
        claim = hashlib.sha256(f"claim:{attempt.attempt_id}".encode()).hexdigest()
        attempts.claim_execution_durable(attempt.attempt_id, claim_token=claim,
                                         claimed_at_utc="2026-08-14T00:00:01Z")
        attempts.commit(
            attempt.attempt_id, outcome_json='{"max_drawdown":2,"net_profit":6,'
            '"status":"completed","total_trades":4}', verdict="PASS", receipt=receipt,
            committed_at_utc="2026-08-14T00:00:03Z", execution_claim_token=claim,
        )
        recovered = repo.recover_committed_ranking(dispatch.dispatch_id, "now")
        repo.commit_outcome(dispatch.dispatch_id, "PASS", recovered[0], "now",
                            receipt_json=recovered[1])
    evidence = repo.funnel_search_cost(1)
    assert evidence["status"] == "complete", evidence
    assert evidence["trial_count"] == 6
    assert evidence["selection_counts"]["wfo_selection_model4"] == 2


def test_recovered_screening_retry_counts_both_claimed_dispatches():
    conn, result, fidelity = _selection(retry=True)
    raw = result.canonical_json()
    conn.execute(
        "INSERT INTO staged_selection_results VALUES (?,?,?,?,?,?)",
        (1, result.promotion_sha256, result.selection_root_sha256, raw,
         hashlib.sha256(raw.encode()).hexdigest(), "2026-08-27T00:00:00Z"),
    )
    _attempts(conn, ["FAIL"])
    _sql_finalize(conn, fidelity)
    evidence = StagedOptimizationRepository(conn).funnel_search_cost(1)
    assert evidence["status"] == "complete", evidence
    assert evidence["trial_count"] == 5
    assert evidence["selection_counts"]["screening_model1_m1_ohlc"] == 4


def test_authenticated_oos_validation_is_separate_from_selection():
    from rtb.storage.evidence import ProfessionalAttemptRepository
    from tests.test_professional_evidence import _receipt

    conn = _complete_funnel()
    receipt = _receipt()
    repo = ProfessionalAttemptRepository(conn)
    attempt = repo.reserve_durable(
        candidate_id=1, stage="final-oos", ordinal=1, identity=receipt.reservation_identity,
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    token = "d" * 64
    repo.claim_execution_durable(attempt.attempt_id, claim_token=token,
                                 claimed_at_utc="2026-08-14T00:00:01Z")
    repo.commit(attempt.attempt_id, outcome_json='{"status":"completed"}', verdict="PASS",
                receipt=receipt, committed_at_utc="2026-08-14T00:00:03Z",
                execution_claim_token=token)
    evidence = StagedOptimizationRepository(conn).funnel_search_cost(1)
    assert evidence["status"] == "complete", evidence
    assert evidence["trial_count"] == 4
    assert evidence["validation_counts"]["final_oos_model4"] == 1


def test_foreign_revalidation_retry_is_not_charged_as_complete():
    from rtb.storage.evidence import ProfessionalAttemptRepository
    from tests.test_professional_evidence import _receipt

    conn = _complete_funnel()
    base = _receipt()
    identity = dataclasses.replace(
        base.reservation_identity, requested_parameters_json='{"p":99}', attempt_nonce="e" * 32,
    )
    receipt = dataclasses.replace(
        base, reservation_identity=identity,
        post_run_evidence=dataclasses.replace(
            base.post_run_evidence, reservation_sha256=identity.canonical_sha256(),
            effective_parameters_json='{"p":99}',
        ),
    )
    repo = ProfessionalAttemptRepository(conn)
    attempt = repo.reserve_durable(
        candidate_id=1, stage="winner-revalidation", ordinal=2, shortlist_position=1,
        retry_ordinal=2, identity=identity, dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    token = "e" * 64
    repo.claim_execution_durable(attempt.attempt_id, claim_token=token,
                                 claimed_at_utc="2026-08-14T00:00:01Z")
    repo.commit(attempt.attempt_id, outcome_json='{"status":"completed"}', verdict="PASS",
                receipt=receipt, committed_at_utc="2026-08-14T00:00:03Z",
                execution_claim_token=token)
    evidence = StagedOptimizationRepository(conn).funnel_search_cost(1)
    assert evidence["status"] == "unavailable"
    assert evidence["trial_count"] is None
    assert "revalidation" in evidence["reason"]


def test_declared_wfo_plan_without_dispatches_makes_count_unavailable():
    from rtb.optimization.models import FunnelSelectionResult

    conn = _complete_funnel(wfo_context=True)
    row = conn.execute("SELECT result_json FROM staged_selection_results").fetchone()
    _wfo_plan(conn, FunnelSelectionResult(**json.loads(row[0])))
    evidence = StagedOptimizationRepository(conn).funnel_search_cost(1)
    assert evidence["status"] == "unavailable"
    assert evidence["trial_count"] is None
    assert "WFO" in evidence["reason"]


def test_unbound_wfo_selection_attempt_makes_count_unavailable():
    from rtb.storage.evidence import ProfessionalAttemptRepository
    from tests.test_professional_evidence import _receipt

    conn = _complete_funnel()
    ProfessionalAttemptRepository(conn).reserve_durable(
        candidate_id=1, stage="wfo-train-0", ordinal=1, identity=_receipt().reservation_identity,
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    evidence = StagedOptimizationRepository(conn).funnel_search_cost(1)
    assert evidence["status"] == "unavailable"
    assert evidence["trial_count"] is None
    assert "WFO" in evidence["reason"]


def test_uncommitted_validation_makes_count_unavailable():
    from rtb.storage.evidence import ProfessionalAttemptRepository
    from tests.test_professional_evidence import _receipt

    conn = _complete_funnel()
    ProfessionalAttemptRepository(conn).reserve_durable(
        candidate_id=1, stage="final-oos", ordinal=1, identity=_receipt().reservation_identity,
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    evidence = StagedOptimizationRepository(conn).funnel_search_cost(1)
    assert evidence["status"] == "unavailable"
    assert evidence["trial_count"] is None
    assert "validation" in evidence["reason"]


def test_funnel_report_evidence_does_not_change_oos_promotion():
    from rtb.campaign.professional_gates import evaluate_oos_promotion
    from tests.test_oos_policy_versions import V4
    from tests.test_oos_positive_inconclusive import METRICS, SIGNIFICANCE

    before = evaluate_oos_promotion(METRICS, policy=V4, search_cost=1, significance=SIGNIFICANCE)
    after = evaluate_oos_promotion(
        {**METRICS, "funnel_search_cost": {"status": "complete", "trial_count": 4}},
        policy=V4, search_cost=1, significance=SIGNIFICANCE,
    )
    assert after == before


def test_completed_search_is_visible_in_subsequent_report(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from rtb.orchestrator import driver
    from rtb.reporting import ReportWriter, RunIdentity

    conn = _complete_funnel()
    monkeypatch.setattr(driver, "_report_identity", lambda **kw: RunIdentity(
        symbol="EURUSD", period="D1", candidate_id="cand-001", stage="out-of-sample"
    ))
    monkeypatch.setattr(driver, "_search_trial_count", lambda *_: 1)
    driver._emit_backtest_report(
        SimpleNamespace(report_sink=ReportWriter(root=tmp_path, clock=lambda: CLOCK)),
        _report(), conn=conn, campaign=SimpleNamespace(id=1), candidate=SimpleNamespace(id=1),
        artifacts=SimpleNamespace(), stage="out-of-sample",
    )
    paths = list(tmp_path.glob("**/*.metrics.json"))
    assert len(paths) == 1
    sidecar = json.loads(paths[0].read_text(encoding="utf-8"))
    assert sidecar["funnel_search_cost"]["trial_count"] == 4
    assert sidecar["search_cost"]["trial_count"] == 1


def test_driver_still_writes_report_when_funnel_authority_is_unavailable(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from rtb.orchestrator import driver
    from rtb.reporting import ReportWriter, RunIdentity

    conn, _, _ = _selection()
    monkeypatch.setattr(driver, "_report_identity", lambda **kw: RunIdentity(
        symbol="EURUSD", period="D1", candidate_id="cand-001", stage="out-of-sample"
    ))
    monkeypatch.setattr(driver, "_search_trial_count", lambda *_: 1)

    def fail(_conn):
        raise ValueError("unavailable signing authority")

    monkeypatch.setattr(driver, "StagedOptimizationRepository", fail)
    driver._emit_backtest_report(
        SimpleNamespace(report_sink=ReportWriter(root=tmp_path, clock=lambda: CLOCK)),
        _report(), conn=conn, campaign=SimpleNamespace(id=1), candidate=SimpleNamespace(id=1),
        artifacts=SimpleNamespace(), stage="out-of-sample",
    )
    paths = list(tmp_path.glob("**/*.metrics.json"))
    assert len(paths) == 1
    evidence = json.loads(paths[0].read_text(encoding="utf-8"))["funnel_search_cost"]
    assert evidence["status"] == "unavailable"
    assert evidence["trial_count"] is None
    assert evidence["reason"]


def test_driver_passes_separate_funnel_evidence_to_report_without_changing_family_count(
    tmp_path, monkeypatch,
):
    from types import SimpleNamespace

    from rtb.orchestrator import driver
    from rtb.reporting import ReportWriter, RunIdentity

    conn, result, fidelity = _selection()
    raw = result.canonical_json()
    conn.execute(
        "INSERT INTO staged_selection_results VALUES (?,?,?,?,?,?)",
        (1, result.promotion_sha256, result.selection_root_sha256, raw,
         hashlib.sha256(raw.encode()).hexdigest(), "2026-08-27T00:00:00Z"),
    )
    _attempts(conn, ["FAIL"])
    _sql_finalize(conn, fidelity)
    monkeypatch.setattr(driver, "_report_identity", lambda **kw: RunIdentity(
        symbol="EURUSD", period="D1", candidate_id="cand-001", stage="out-of-sample"
    ))
    monkeypatch.setattr(driver, "_search_trial_count", lambda *_: 1)
    writer = ReportWriter(root=tmp_path, clock=lambda: CLOCK)
    driver._emit_backtest_report(
        SimpleNamespace(report_sink=writer), _report(), conn=conn,
        campaign=SimpleNamespace(id=1), candidate=SimpleNamespace(id=1),
        artifacts=SimpleNamespace(), stage="out-of-sample",
    )
    pages = list(tmp_path.glob("**/*.metrics.json"))
    assert len(pages) == 1
    sidecar = json.loads(pages[0].read_text(encoding="utf-8"))
    assert sidecar["search_cost"]["trial_count"] == 1
    assert sidecar["funnel_search_cost"]["trial_count"] == 4


def test_non_funnel_dossier_has_no_funnel_search_cost(tmp_path):
    from rtb.storage import db

    client, path = _client(tmp_path)
    conn = db.connect(path)
    campaign_id = conn.execute(
        "INSERT INTO campaigns (campaign_id,spec_json,limits_json,train_start_utc,train_end_utc,"
        "validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,state,created_at_utc) "
        "SELECT 'camp-legacy',spec_json,limits_json,train_start_utc,train_end_utc,"
        "validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,state,created_at_utc "
        "FROM campaigns WHERE campaign_id='camp-one' RETURNING id"
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO candidates (campaign_id,candidate_id,state,params_json,generation,"
        "optimization_passes,parameter_count,complexity_score,created_at_utc) "
        "SELECT ?,'cand-legacy','IDEA',params_json,generation,0,"
        "parameter_count,complexity_score,created_at_utc FROM candidates "
        "WHERE candidate_id='cand-one'", (campaign_id,),
    )
    conn.close()
    response = client.get("/candidates/cand-legacy/dossier")
    assert response.status_code == 200
    assert response.json()["professional_evidence"]["funnel_search_cost"] is None


def test_dossier_funnel_without_search_evidence_reports_unavailable(tmp_path):
    from rtb.storage import db

    client, path = _client(tmp_path)
    conn = db.connect(path)
    ExecutionFidelityRepository(conn).pin(
        campaign_id=1, policy=ExecutionFidelityPolicy(), recorded_at_utc="2026-08-27T00:00:00Z"
    )
    conn.close()
    response = client.get("/candidates/cand-one/dossier")
    assert response.status_code == 200
    evidence = response.json()["professional_evidence"]["funnel_search_cost"]
    assert evidence["status"] == "unavailable"
    assert evidence["source"] == "funnel-grid"
    assert evidence["trial_count"] is None
    assert evidence["reason"]


def test_incomplete_funnel_search_has_no_partial_count():
    conn, _, _ = _selection()
    evidence = StagedOptimizationRepository(conn).funnel_search_cost(1)
    assert evidence["status"] == "unavailable"
    assert evidence["trial_count"] is None
    assert evidence["reason"]
