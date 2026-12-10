from __future__ import annotations

import dataclasses
import json
import sqlite3
from pathlib import Path

import pytest

from rtb.optimization.config import OptimizationAxis
from rtb.optimization.profile_config import AutomaticProfileConfig, EligibleParameter
from rtb.optimization.profile_plan import build_profile_plan
from rtb.storage.evidence import StagedOptimizationRepository
from rtb.storage.final_results_report import get_report_detail, list_report_catalogue
from tests.test_api_final_results import _seed_catalog
from tests.test_funnel_approval_freeze import _freeze, funnel  # noqa: F401


def test_legacy_optimization_has_no_screening(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    with sqlite3.connect(database) as conn:
        report = get_report_detail(conn, "cand_approved")
    optimization = next(stage for stage in report["journey"] if stage["key"] == "optimization")
    assert "screening" not in optimization
    assert optimization["passes"]


def test_funnel_report_projects_persisted_grid(request) -> None:
    state = request.getfixturevalue("funnel")
    _freeze(state)
    class WithoutLegacyPasses:
        def __init__(self, conn):
            self.conn = conn

        def execute(self, sql, parameters=()):
            if "FROM optimization_results WHERE candidate_id=?" in sql:
                return self.conn.execute("SELECT 1 WHERE 0")
            return self.conn.execute(sql, parameters)

        def __getattr__(self, name):
            return getattr(self.conn, name)

    report = get_report_detail(WithoutLegacyPasses(state.conn), "cand-1")
    assert report is not None
    optimization = next(stage for stage in report["journey"] if stage["key"] == "optimization")
    screening = optimization["screening"]
    assert optimization["passes"] == []
    assert optimization["available"] is True
    assert screening["selection"] == {
        "recorded": True, "diversity_version": "normalized-farthest-v1",
        "plateau_version": "plateau-v1",
    }
    assert screening["plan"]["baseline_ordinal"] is None
    assert screening["plan"]["axes_source"] == "policy_bounds"
    assert screening["plan"]["axes"] == [{"name": "period", "values": [20, 21, 22]}]
    assert len(screening["points"]) == 3
    assert screening["points"][0]["parameters"] == {"period": 20}
    assert screening["points"][0]["objective"] == 20
    assert screening["finalists"][0] == {
        "shortlist_position": 1, "ordinal": 0, "parameters": {"period": 20},
    }
    assert screening["revalidation"] == [{
        "shortlist_position": 1, "model1_objective": 20.0,
        "model4_objective": 10.0, "verdict": "PASS",
    }]


def test_missing_promotion_is_not_an_empty_shortlist(request) -> None:
    state = request.getfixturevalue("funnel")
    _freeze(state)

    class WithoutPromotion:
        def __init__(self, conn):
            self.conn = conn

        def execute(self, sql, parameters=()):
            if "FROM staged_promotions WHERE candidate_id=?" in sql:
                return self.conn.execute("SELECT 1 WHERE 0")
            return self.conn.execute(sql, parameters)

        def __getattr__(self, name):
            return getattr(self.conn, name)

    report = get_report_detail(WithoutPromotion(state.conn), "cand-1")
    screening = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]
    assert screening["selection"] == {"recorded": False}
    assert screening["finalists"] is None
    assert screening["revalidation"] is None


def test_observed_axes_when_policy_has_no_bounds(request, monkeypatch) -> None:
    import rtb.storage.final_results_screening as module

    state = request.getfixturevalue("funnel")
    _freeze(state)
    original = module._profile_envelope

    def without_bounds(document):
        profile = original(document)
        document["promotion_policy"].pop("normalization_bounds", None)
        return profile

    monkeypatch.setattr(module, "_profile_envelope", without_bounds)
    report = get_report_detail(state.conn, "cand-1")
    plan = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]["plan"]
    assert plan["axes_source"] == "observed"
    assert plan["axes"] == [{"name": "period", "values": [20, 21, 22]}]


def test_detail_reads_plan_once_and_catalogue_skips_screening(request, monkeypatch) -> None:
    import rtb.storage.final_results_report as module

    state = request.getfixturevalue("funnel")
    _freeze(state)
    statements = []
    state.conn.set_trace_callback(statements.append)
    report = get_report_detail(state.conn, "cand-1")
    state.conn.set_trace_callback(None)
    assert report is not None
    plan_reads = [sql for sql in statements
                  if "FROM staged_optimization_plans WHERE candidate_id=" in sql]
    filters = dict(verdict=None, symbol=None, timeframe=None, campaign_id=None,
                   search=None, limit=20, offset=0)
    before = list_report_catalogue(state.conn, **filters)
    calls = []
    original = module.screening_projection

    def counted(*args):
        calls.append(True)
        return original(*args)

    monkeypatch.setattr(module, "screening_projection", counted)
    after = list_report_catalogue(state.conn, **filters)
    assert after == before
    assert after["items"]
    assert calls == []
    # The canonical funnel-cost projection independently authenticates its lineage.
    from rtb.storage.evidence import StagedOptimizationRepository

    cost_statements = []
    state.conn.set_trace_callback(cost_statements.append)
    StagedOptimizationRepository(state.conn).funnel_search_cost(1)
    state.conn.set_trace_callback(None)
    cost_plan_reads = [sql for sql in cost_statements
                       if "FROM staged_optimization_plans WHERE candidate_id=" in sql]
    assert len(plan_reads) == 1 + len(cost_plan_reads)


def test_extra_metrics_and_unselectable_points(request, monkeypatch) -> None:
    state = request.getfixturevalue("funnel")
    _freeze(state)
    original = StagedOptimizationRepository.outcome
    dispatches = StagedOptimizationRepository(state.conn).list_dispatches(1)

    def modified(repo, dispatch_id):
        saved = original(repo, dispatch_id)
        if dispatch_id == dispatches[0].dispatch_id:
            outcome = json.loads(saved[1])
            outcome.update(net_profit=90, max_drawdown=20, total_trades=12, profit_factor=1.7)
            return saved[0], json.dumps(outcome), saved[2]
        if dispatch_id == dispatches[1].dispatch_id:
            outcome = json.loads(saved[1])
            outcome.update(selectable=False, net_profit=-2, max_drawdown=4,
                           total_trades=3, profit_factor=0.5)
            return saved[0], json.dumps(outcome), saved[2]
        return saved

    monkeypatch.setattr(StagedOptimizationRepository, "outcome", modified)
    report = get_report_detail(state.conn, "cand-1")
    points = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]["points"]
    assert points[0]["metrics"] == {"profit_factor": 1.7}
    assert points[0]["net_profit"] == 90
    assert points[1]["selectable"] is False
    assert points[1]["net_profit"] == -2
    assert points[1]["max_drawdown"] == 4 and points[1]["total_trades"] == 3
    assert points[1]["objective"] is None
    assert points[1]["metrics"] == {"profit_factor": 0.5}


def test_corrupt_plan_reader_is_refused(request, monkeypatch) -> None:
    state = request.getfixturevalue("funnel")
    _freeze(state)
    with pytest.raises(sqlite3.IntegrityError):
        state.conn.execute(
            "UPDATE staged_optimization_plans SET plan_json='{}' WHERE candidate_id=1"
        )

    def corrupt(*_args):
        raise ValueError("staged plan digest is inconsistent")

    monkeypatch.setattr(StagedOptimizationRepository, "get_plan", corrupt)
    report = get_report_detail(state.conn, "cand-1")
    screening = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]
    assert screening == {
        "available": False, "unavailable_reason": "staged screening evidence is corrupt",
    }


@pytest.mark.parametrize(
    "error", [sqlite3.OperationalError("read failed"), AttributeError("bad policy")],
)
def test_projection_errors_leave_report_intact(request, monkeypatch, error) -> None:
    import rtb.storage.final_results_report as module

    state = request.getfixturevalue("funnel")
    _freeze(state)
    before = get_report_detail(state.conn, "cand-1")

    def fail(*_args):
        raise error

    monkeypatch.setattr(module, "screening_projection", fail)
    report = get_report_detail(state.conn, "cand-1")
    stage = next(s for s in report["journey"] if s["key"] == "optimization")
    assert stage["screening"] == {
        "available": False, "unavailable_reason": "staged screening evidence is corrupt",
    }
    assert report["identity"] == before["identity"]
    assert report["final_oos"] == before["final_oos"]


def test_retry_without_authority_is_unverifiable(request, monkeypatch) -> None:
    state = request.getfixturevalue("funnel")
    _freeze(state)
    original_init = StagedOptimizationRepository.__init__

    def without_authority(repo, *args, **kwargs):
        original_init(repo, *args, **kwargs)
        repo._authority = None

    def unauthenticated(*_args):
        raise ValueError("staged abandonment recovery is not authentic")

    monkeypatch.setattr(StagedOptimizationRepository, "__init__", without_authority)
    monkeypatch.setattr(StagedOptimizationRepository, "replacement_for", unauthenticated)
    report = get_report_detail(state.conn, "cand-1")
    screening = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]
    assert screening == {
        "available": False, "unavailable_reason": "staged screening evidence is unverifiable",
    }


def test_promotion_digest_mismatch_is_a_corrupt_stage(request, monkeypatch) -> None:
    import rtb.storage.final_results_screening as module

    state = request.getfixturevalue("funnel")
    _freeze(state)
    shortlist = state.conn.execute("SELECT shortlist_json FROM staged_promotions").fetchone()[0]
    sha256 = module.hashlib.sha256

    def digest(data=b""):
        return sha256(b"invalid") if data == shortlist.encode() else sha256(data)

    monkeypatch.setattr(module.hashlib, "sha256", digest)
    report = get_report_detail(state.conn, "cand-1")
    screening = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]
    assert screening == {
        "available": False, "unavailable_reason": "staged screening evidence is corrupt",
    }


def test_real_profile_plan_envelope(request, monkeypatch) -> None:
    import tests.test_funnel_approval_freeze as fixture_module

    plan = build_profile_plan({"period": 21}, AutomaticProfileConfig(
        axes=(OptimizationAxis("period", 1, 1),),
        eligible_parameters=(EligibleParameter("period", "int", 21, 20, 22),),
        strategy_id="fixture-strategy", strategy_revision="revision-1", max_grid_points=3,
        min_trades_per_point=1, promotion_shortlist_k=2, promotion_minimum_k=2,
        promotion_quantum="0.01", promotion_plateau_epsilon="100",
    ))
    original = fixture_module.run_funnel_selection

    def selection(*args, **kwargs):
        kwargs["points"] = tuple(dict(point.params) for point in plan.grid())
        kwargs["profile_plan"] = plan.envelope()
        return original(*args, **kwargs)

    monkeypatch.setattr(fixture_module, "run_funnel_selection", selection)
    state = request.getfixturevalue("funnel")
    _freeze(state)
    report = get_report_detail(state.conn, "cand-1")
    actual = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]["plan"]
    assert actual["possible_combinations"] == 3
    assert actual["planned_points"] == 3
    assert actual["selection"] == "full"
    assert actual["budget"] == 3
    assert actual["axes"] == [{"name": "period", "values": [20, 21, 22]}]
    assert actual["axes_source"] == "profile_plan"
    assert actual["baseline_ordinal"] == 0

    import rtb.storage.final_results_screening as module

    validate = module._profile_envelope
    monkeypatch.setattr(
        module, "_profile_envelope",
        lambda document: {**validate(document), "baseline": {"period": 22}},
    )
    report = get_report_detail(state.conn, "cand-1")
    screening = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]
    expected = next(p["ordinal"] for p in screening["points"] if p["parameters"] == {"period": 22})
    assert expected != 0
    assert screening["plan"]["baseline_ordinal"] == expected


def test_writer_persists_unselectable_point(request, monkeypatch) -> None:
    import tests.test_funnel_approval_freeze as fixture_module

    original = fixture_module.run_funnel_selection

    def selection(*args, **kwargs):
        execute = kwargs["execute"]

        def modified(stage, point, dispatch):
            outcome, receipt = execute(stage, point, dispatch)
            if point["period"] == 22:
                outcome.update(selectable=False, net_profit=-5)
            return outcome, receipt

        kwargs["execute"] = modified
        return original(*args, **kwargs)

    monkeypatch.setattr(fixture_module, "run_funnel_selection", selection)
    state = request.getfixturevalue("funnel")
    _freeze(state)
    report = get_report_detail(state.conn, "cand-1")
    points = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]["points"]
    point = next(point for point in points if point["parameters"] == {"period": 22})
    assert point["status"] == "PASS"
    assert point["selectable"] is False
    assert point["objective"] is None and point["net_profit"] == -5


@pytest.mark.parametrize("index", [1, 2])
def test_promotion_root_or_policy_conflict_is_unavailable(request, monkeypatch, index) -> None:
    import rtb.storage.final_results_screening as module

    state = request.getfixturevalue("funnel")
    _freeze(state)
    original = module.bind_promotion

    def modified(document, promotion, points, outcomes):
        row = list(promotion)
        row[index] = '"conflicting evidence"' if index == 2 else "conflicting evidence"
        return original(document, row, points, outcomes)

    monkeypatch.setattr(module, "bind_promotion", modified)
    report = get_report_detail(state.conn, "cand-1")
    screening = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]
    assert screening["points"]
    assert screening["finalists"] is None and screening["revalidation"] is None


@pytest.mark.parametrize(
    "field,value", [("model1_ordinal", 2), ("parameters_json", '{"period":22}')],
)
def test_conflicting_revalidation_is_unavailable(request, monkeypatch, field, value) -> None:
    from rtb.storage.funnel import FunnelCalibrationRepository

    state = request.getfixturevalue("funnel")
    _freeze(state)
    original = FunnelCalibrationRepository.get_attempt

    def modified(repo, candidate_id, position):
        attempt = original(repo, candidate_id, position)
        return dataclasses.replace(attempt, **{field: value}) if attempt else None

    monkeypatch.setattr(FunnelCalibrationRepository, "get_attempt", modified)
    report = get_report_detail(state.conn, "cand-1")
    screening = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]
    assert screening["finalists"]
    assert screening["revalidation"] == [{
        "shortlist_position": 1, "available": False,
        "reason": "finalist_identity_conflict",
    }]


@pytest.mark.parametrize("field,value", [
    ("model1_objective", 999.0),
    ("professional_attempt_id", "f" * 64),
    ("receipt_sha256", "f" * 64),
])
def test_revalidation_evidence_conflict_is_unavailable(request, monkeypatch, field, value):
    from rtb.storage.funnel import FunnelCalibrationRepository

    state = request.getfixturevalue("funnel")
    _freeze(state)
    original = FunnelCalibrationRepository.get_attempt

    def modified(repo, candidate_id, position):
        attempt = original(repo, candidate_id, position)
        return dataclasses.replace(attempt, **{field: value}) if attempt else None

    monkeypatch.setattr(FunnelCalibrationRepository, "get_attempt", modified)
    report = get_report_detail(state.conn, "cand-1")
    screening = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]
    assert screening["revalidation"] == [{
        "shortlist_position": 1, "available": False, "reason": "revalidation_evidence_conflict",
    }]


def test_selection_promotion_conflict_is_unavailable(request):
    state = request.getfixturevalue("funnel")
    _freeze(state)

    class ConflictingSelection:
        def execute(self, sql, parameters=()):
            if "SELECT promotion_sha256 FROM staged_selection_results" in sql:
                return self.conn.execute("SELECT ?", ("f" * 64,))
            return self.conn.execute(sql, parameters)

        def __init__(self, conn):
            self.conn = conn

        def __getattr__(self, name):
            return getattr(self.conn, name)

    report = get_report_detail(ConflictingSelection(state.conn), "cand-1")
    screening = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]
    assert screening["finalists"] is None and screening["revalidation"] is None


def test_failed_point_has_no_fabricated_values(request, monkeypatch) -> None:
    state = request.getfixturevalue("funnel")
    _freeze(state)
    repo = StagedOptimizationRepository(state.conn)
    target = repo.list_dispatches(1)[0].dispatch_id
    original = StagedOptimizationRepository.outcome

    def failed(repo, dispatch_id):
        if dispatch_id == target:
            return "FAIL", '{"error":"failed"}', None
        return original(repo, dispatch_id)

    monkeypatch.setattr(StagedOptimizationRepository, "outcome", failed)
    report = get_report_detail(state.conn, "cand-1")
    screening = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]
    point = screening["points"][0]
    assert screening["finalists"] is None and screening["revalidation"] is None
    assert point["status"] == "FAIL"
    assert point["selectable"] is None and point["objective"] is None
    assert point["net_profit"] is None and point["metrics"] == {}


def test_pending_retry_uses_latest_and_checks_lineage(request, monkeypatch) -> None:
    state = request.getfixturevalue("funnel")
    _freeze(state)
    original_list = StagedOptimizationRepository.list_dispatches
    original_outcome = StagedOptimizationRepository.outcome
    original_replacement = StagedOptimizationRepository.replacement_for
    rows = original_list(StagedOptimizationRepository(state.conn), 1)
    first = rows[0]
    retry = dataclasses.replace(first, dispatch_id="f" * 64, attempt_ordinal=2)

    def list_rows(repo, candidate_id):
        return (first, retry, *rows[1:])

    def outcome(repo, dispatch_id):
        if dispatch_id in (first.dispatch_id, retry.dispatch_id):
            return None
        return original_outcome(repo, dispatch_id)

    def replacement(repo, dispatch_id):
        if dispatch_id == first.dispatch_id:
            return retry.dispatch_id
        if dispatch_id == retry.dispatch_id:
            return None
        return original_replacement(repo, dispatch_id)

    monkeypatch.setattr(StagedOptimizationRepository, "list_dispatches", list_rows)
    monkeypatch.setattr(StagedOptimizationRepository, "outcome", outcome)
    monkeypatch.setattr(StagedOptimizationRepository, "replacement_for", replacement)
    report = get_report_detail(state.conn, "cand-1")
    screening = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]
    assert len(screening["points"]) == 3
    assert screening["points"][0] == {
        "ordinal": 0, "parameters": {"period": 20}, "status": None, "selectable": None,
        "objective": None, "net_profit": None, "max_drawdown": None, "total_trades": None,
        "metrics": {},
    }
    monkeypatch.setattr(StagedOptimizationRepository, "replacement_for", lambda *_: None)
    report = get_report_detail(state.conn, "cand-1")
    screening = next(s for s in report["journey"] if s["key"] == "optimization")["screening"]
    assert screening["available"] is False


@pytest.mark.parametrize("v2", [False, True])
def test_funnel_promotion_binding_parity(monkeypatch, v2):
    from dataclasses import replace

    from rtb.storage.screening_promotion_binding import bind_promotion, screening_root
    from tests import test_staged_optimization_resume as support

    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    if v2:
        policy = replace(support._policy(), plateau_radius="0.5", plateau_version="zone-median-v2",
                         diversity_version="normalized-farthest-floor-v2",
                         second_floor_fraction="0.5", plateau_epsilon="0",
                         minimum_neighbours=0)
        monkeypatch.setattr(support, "_policy", lambda: policy)
    conn = support._db()
    support._funnel_grid(conn, [], (0, 1, 2))
    repo = StagedOptimizationRepository(conn)
    document = json.loads(repo.get_plan(1).plan_json)
    promotion = conn.execute(
        "SELECT plan_sha256, screening_root_sha256, policy_json, shortlist_json, "
        "promotion_sha256 FROM staged_promotions WHERE candidate_id=1"
    ).fetchone()
    outcomes = {}
    points = {}
    for row in repo.list_dispatches(1):
        if row.stage != "SCREENING_MODEL1_M1_OHLC":
            continue
        saved = repo.outcome(row.dispatch_id)
        outcomes[row.point_ordinal] = json.loads(saved[1])
        points[row.point_ordinal] = {"parameters": json.loads(row.identity_json)["parameters"],
                                     "status": saved[0],
                                     "selectable": outcomes[row.point_ordinal]["selectable"]}
    assert screening_root(document, outcomes) == promotion[1]
    finalists = bind_promotion(document, promotion, points, outcomes)
    assert finalists
    altered = dict(points)
    ordinal = finalists[0]["ordinal"]
    altered[ordinal] = {**points[ordinal], "selectable": False}
    with pytest.raises(ValueError):
        bind_promotion(document, promotion, altered, outcomes)
    conn.close()
